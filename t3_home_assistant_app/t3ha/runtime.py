"""Gets the official T3 Code release and keeps its server running.

The version is the newest one that passed this project's own test, or else comes
from the channel tags of the official ``t3`` package. The program itself comes
from the official GitHub release, and is checked against the release's
SHA256SUMS before it is used.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import platform
import pwd
import re
import shutil
import signal
import tarfile
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

TAGS_URL = "https://registry.npmjs.org/-/package/t3/dist-tags"
RELEASE_URL = "https://github.com/pingdotgg/t3code/releases/download"
TESTED_URL = "https://raw.githubusercontent.com/Metal-Eagle/t3-home-assistant-app/t3code-versions/versions.json"
"""The newest version of each channel whose page works in this app. Written by .github/workflows/t3code.yaml."""
TESTED_FOR = 3 * 24 * 3600
"""Seconds until that list is too old to wait for: then the test itself no longer runs."""
CHANNELS = {"stable": "latest", "nightly": "nightly"}
VERSION = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?")
ARCHS = {"x86_64": "linux-x64", "amd64": "linux-x64", "aarch64": "linux-arm64", "arm64": "linux-arm64"}

START_TIMEOUT = 120
STOP_TIMEOUT = 15
PAUSE_AT_MOST = 600
"""Seconds. After that a backup is over, or nobody will say that it is."""
USER = "t3"
"""Made in the Dockerfile. T3 Code and its agents run as this user, so they can't reach what is only for the app: its
sign-ins, and Home Assistant's token and configuration."""
LOG_LINES = 200
SECRET = re.compile(r"(token|code|secret|authorization)([=: ]+)(bearer )?[^\s&\"']+", re.I)


class RuntimeProblem(Exception):
    """T3 Code could not be downloaded or started. The text is for the user."""


def scrub(line: str) -> str:
    """Pairing links and tokens never go to the log."""
    return SECRET.sub(r"\1\2***", line)


class Runtime:
    """One T3 Code server, on this machine only."""

    def __init__(self, data: Path, session: aiohttp.ClientSession, port: int = 3773, user: str = USER) -> None:
        self.user = find_user(user)
        self.versions = data / "runtime"
        self.base = data / "t3"
        self.home = data / "home"
        self.keep = data / "t3-before-update"
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self.version: str | None = None
        self.log: deque[str] = deque(maxlen=LOG_LINES)
        self._session = session
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._resume_later: asyncio.TimerHandle | None = None
        for folder in (self.versions, self.base, self.home):
            folder.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- versions

    async def newest(self, channel: str) -> str:
        """The newest tested version of a channel, or the version itself when one is pinned."""
        if channel not in CHANNELS:
            if not VERSION.fullmatch(channel):
                raise RuntimeProblem(f"{channel!r} is not a channel or a version.")
            return channel
        if tested := await self._tested(channel):
            return tested
        try:
            async with self._session.get(TAGS_URL, timeout=aiohttp.ClientTimeout(total=30)) as answer:
                answer.raise_for_status()
                version = (await answer.json(content_type=None)).get(CHANNELS[channel], "")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise RuntimeProblem(f"Could not look up the newest T3 Code: {err}") from err
        if not VERSION.fullmatch(version):
            raise RuntimeProblem(f"T3 Code has no {channel} release right now.")
        return version

    async def _tested(self, channel: str) -> str | None:
        """The newest version that passed the test. None when there is no list, or an old one."""
        try:
            async with self._session.get(TESTED_URL, timeout=aiohttp.ClientTimeout(total=15)) as answer:
                answer.raise_for_status()
                found = await answer.json(content_type=None)
            version, age = found[channel], time.time() - found["checked"]
            if age < TESTED_FOR and VERSION.fullmatch(version):
                return version
        except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as err:
            _LOGGER.info("No list of tested T3 Code versions: %s", err)
        return None

    def installed(self) -> str | None:
        """The version used last, when it is still on disk."""
        try:
            version = (self.versions / "current").read_text().strip()
        except OSError:
            return None
        return version if self.program(version).is_file() else None

    def updated(self) -> float:
        """When it changed to this version. 0: never."""
        try:
            return (self.versions / "current").stat().st_mtime
        except OSError:
            return 0.0

    def program(self, version: str) -> Path:
        return self.versions / version / "t3"

    async def install(self, version: str) -> None:
        """Download and check a version. Does nothing when it is there."""
        if self.program(version).is_file():
            return
        key = ARCHS.get(platform.machine().lower())
        if key is None:
            raise RuntimeProblem(f"T3 Code has no release for {platform.machine()}.")
        name = f"t3-{version}-{key}.tar.gz"
        base = f"{RELEASE_URL}/v{version}"
        _LOGGER.info("Downloading T3 Code %s", version)
        work = Path(tempfile.mkdtemp(prefix=".new-", dir=self.versions))
        try:
            async with self._session.get(f"{base}/SHA256SUMS") as answer:
                answer.raise_for_status()
                expected = checksum(await answer.text(), name)
            archive = work / name
            found = hashlib.sha256()
            timeout = aiohttp.ClientTimeout(total=1800, sock_read=60)
            async with self._session.get(f"{base}/{name}", timeout=timeout) as answer:
                answer.raise_for_status()
                with archive.open("wb") as file:
                    async for chunk in answer.content.iter_chunked(1 << 20):
                        found.update(chunk)
                        file.write(chunk)
            if found.hexdigest() != expected:
                raise RuntimeProblem(f"The download of T3 Code {version} is damaged (wrong checksum).")
            await asyncio.to_thread(unpack, archive, work / "out")
            archive.unlink()
            (work / "out").rename(self.versions / version)
        except (aiohttp.ClientError, TimeoutError, OSError, tarfile.TarError) as err:
            raise RuntimeProblem(f"Could not download T3 Code {version}: {err}") from err
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # --------------------------------------------------------------- server

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.returncode is None

    def env(self) -> dict[str, str]:
        return {
            "PATH": f"{self.home}/.local/bin:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "HOME": str(self.home),
            "SHELL": "/bin/bash",
            "LANG": "C.UTF-8",
            "T3CODE_TELEMETRY_ENABLED": "false",
        }

    def as_user(self) -> dict[str, Any]:
        """How to start a program for T3 Code's user."""
        if self.user is None:
            return {"env": self.env()}
        who = {"user": self.user.pw_uid, "group": self.user.pw_gid, "extra_groups": []}
        return {"env": {**self.env(), "USER": self.user.pw_name, "LOGNAME": self.user.pw_name}, **who}

    async def own_files(self) -> None:
        """Before 0.11 T3 Code ran as root, and so do the copies made here."""
        if self.user is not None:
            await asyncio.to_thread(give, (self.base, self.home), self.user.pw_uid, self.user.pw_gid)

    async def start(self, version: str) -> None:
        """Start the server and wait until it answers."""
        await self.stop()
        await self.own_files()
        self.log.clear()
        _LOGGER.info("Starting T3 Code %s", version)
        self._process = await asyncio.create_subprocess_exec(
            str(self.program(version)),
            "serve", "--host", "127.0.0.1", "--port", str(self.port), "--base-dir", str(self.base),
            cwd=self.home,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
            **self.as_user(),
            limit=1 << 20,
        )  # fmt: skip
        self._reader = asyncio.create_task(self._read(self._process))
        loop = asyncio.get_running_loop()
        end = loop.time() + START_TIMEOUT
        while loop.time() < end:
            if not self.running:
                raise RuntimeProblem(f"T3 Code {version} stopped while starting: {self.last_words()}")
            if await self.answers():
                self.version = version
                _LOGGER.info("T3 Code %s is running", version)
                return
            await asyncio.sleep(0.1)
        await self.stop()
        raise RuntimeProblem(f"T3 Code {version} did not start within {START_TIMEOUT} seconds.")

    async def answers(self) -> bool:
        try:
            url = f"{self.url}/.well-known/oauth-protected-resource/mcp"
            async with self._session.get(url, timeout=aiohttp.ClientTimeout(total=3)) as answer:
                return answer.status == 200
        except (aiohttp.ClientError, TimeoutError):
            return False

    @property
    def paused(self) -> bool:
        return self._resume_later is not None

    async def pause(self) -> None:
        """Let it stand still, so its database can be copied. What is asked of it meanwhile waits."""
        self.resume()
        process = self._process
        if process is None or process.returncode is not None:
            return
        self._resume_later = asyncio.get_running_loop().call_later(PAUSE_AT_MOST, self.resume)
        signal_group(process.pid, signal.SIGSTOP)
        for _ in range(100):
            if stands_still(process.pid):
                return
            await asyncio.sleep(0.01)
        _LOGGER.warning("T3 Code did not stand still for the backup")

    def resume(self) -> None:
        if self._resume_later is None:
            return
        self._resume_later.cancel()
        self._resume_later = None
        if self._process is not None and self._process.returncode is None:
            signal_group(self._process.pid, signal.SIGCONT)

    async def stop(self) -> None:
        self.resume()  # Or it would not hear that it has to stop.
        process, self._process, self.version = self._process, None, None
        if process is not None and process.returncode is None:
            signal_group(process.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(process.wait(), STOP_TIMEOUT)
            except TimeoutError:
                signal_group(process.pid, signal.SIGKILL)
                await process.wait()
        if self._reader is not None:
            self._reader.cancel()
            self._reader = None

    async def switch(self, version: str) -> None:
        """Run ``version``. When it does not start, the old one comes back with its data."""
        old = self.installed()
        await self.install(version)
        await self.stop()
        if old is not None and old != version:
            await asyncio.to_thread(copy_data, self.base, self.keep)
        try:
            await self.start(version)
        except RuntimeProblem as err:
            await self.stop()
            if old is None or old == version:
                raise
            _LOGGER.warning("%s Going back to %s", err, old)
            await asyncio.to_thread(copy_data, self.keep, self.base)
            await self.start(old)
            raise RuntimeProblem(
                f"T3 Code {version} did not start, so {old} is running again. The app's log says why."
            ) from err
        (self.versions / "current").write_text(version)
        for folder in self.versions.iterdir():
            if folder.is_dir() and folder.name not in (version, old):
                shutil.rmtree(folder, ignore_errors=True)

    async def command(self, *args: str, timeout: float = 60) -> str:
        """Run a ``t3`` command against this server. Its output is never logged."""
        version = self.version or self.installed()
        if version is None:
            raise RuntimeProblem("T3 Code is not installed yet.")
        process = await asyncio.create_subprocess_exec(
            str(self.program(version)), *args, "--base-dir", str(self.base),
            cwd=self.home,
            **self.as_user(),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )  # fmt: skip
        try:
            out, _ = await asyncio.wait_for(process.communicate(), timeout)
        except TimeoutError as err:
            process.kill()
            await process.wait()
            raise RuntimeProblem("T3 Code took too long to answer.") from err
        text = re.sub(r"\x1b\[[0-9;]*m", "", out.decode(errors="replace")).strip()
        if process.returncode != 0:
            raise RuntimeProblem(scrub(plain_error(text)))
        return text

    async def pairing_code(self) -> str:
        """A one-time code to sign in to this server with."""
        code = re.search(r"token=([\w-]+)", await self.command("pair"))
        if code is None:
            raise RuntimeProblem("T3 Code gave no sign-in code.")
        return code[1]

    async def _read(self, process: asyncio.subprocess.Process) -> None:
        assert process.stdout is not None
        async for raw in process.stdout:
            line = scrub(raw.decode(errors="replace").rstrip())
            if line:
                self.log.append(line)
                _LOGGER.debug("t3: %s", line)

    def last_words(self) -> str:
        return " / ".join(list(self.log)[-3:]) or "it said nothing"


def older(version: str, than: str) -> bool:
    """Whether a version came before another. 0.1.18-nightly.1 is before 0.1.18."""
    return order(version) < order(than)


def order(version: str) -> tuple[list[int], bool, list[tuple[bool, int, str]]]:
    number, _, early = version.partition("-")
    parts = [(not part.isdigit(), int(part) if part.isdigit() else 0, part) for part in early.split(".") if early]
    return [int(part) for part in number.split(".")], not early, parts


def checksum(sums: str, name: str) -> str:
    for line in sums.splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line.strip())
        if match and match[2] == name:
            return match[1].lower()
    raise RuntimeProblem(f"{name} is not in the release's list of checksums.")


def unpack(archive: Path, to: Path) -> None:
    """Unpack without the archive's top folder. ``filter="data"`` refuses paths outside ``to``."""
    raw = to.with_name("raw")
    with tarfile.open(archive) as tar:
        tar.extractall(raw, filter="data")
    top = list(raw.iterdir())
    (top[0] if len(top) == 1 and top[0].is_dir() else raw).rename(to)
    if not (to / "t3").is_file():
        raise RuntimeProblem("The T3 Code release looks different than expected.")
    (to / "t3").chmod(0o755)


def copy_data(source: Path, to: Path) -> None:
    shutil.rmtree(to, ignore_errors=True)
    shutil.copytree(source, to, symlinks=True, ignore_dangling_symlinks=True)


def find_user(name: str) -> pwd.struct_passwd | None:
    """None: go on as who the app runs as, as during development."""
    try:
        return pwd.getpwnam(name) if os.geteuid() == 0 else None
    except KeyError:
        return None


def give(folders: tuple[Path, ...], uid: int, gid: int) -> None:
    """Make these someone's own. The top goes last, so it tells whether all was done."""
    for top in folders:
        if top.stat().st_uid == uid:
            continue
        for folder, subfolders, files in os.walk(top, topdown=False):
            for name in (*subfolders, *files):
                os.lchown(os.path.join(folder, name), uid, gid)
        os.lchown(top, uid, gid)


def plain_error(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip() and line.strip() != "ERROR"]
    return " ".join(lines[-3:])[:400] or "T3 Code gave no reason."


def stands_still(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] in ("T", "Z")
    except OSError:
        return True  # It is gone.


def signal_group(pid: int, number: signal.Signals) -> None:
    try:
        os.killpg(pid, number)
    except ProcessLookupError:
        pass
