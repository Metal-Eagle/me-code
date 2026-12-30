"""Installs coding agents in this app, for threads that run here and not on the user's own machine.

T3 Code brings no agents itself: it finds their programs in ``~/.local/bin``. Each comes from its maker's own installer,
runs as T3 Code's user (see ``Runtime.user``), and stays when the app is updated. Signing in is done in T3 Code.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from dataclasses import dataclass
from typing import Any

from .background import Jobs
from .runtime import Runtime, plain_error, scrub, signal_group

_LOGGER = logging.getLogger(__name__)
AT_MOST = 15 * 60
"""Seconds an installer may take."""


@dataclass(frozen=True)
class Agent:
    name: str
    program: str
    install: str
    """For bash."""
    rest: tuple[str, ...] = ()
    """What else to remove, from the home folder. Can have a ``*``. Never the sign-in."""


def script(url: str, options: str = "") -> str:
    return f"curl -fsSL {url} | {options or 'bash'}"


AGENTS = {
    "claude": Agent("Claude Code", "claude", script("https://claude.ai/install.sh"), (".local/share/claude",)),
    "codex": Agent(
        "Codex",
        "codex",
        script("https://chatgpt.com/codex/install.sh", "CODEX_NON_INTERACTIVE=1 sh"),
        (".codex/packages",),
    ),
    "antigravity": Agent("Antigravity", "agy", script("https://antigravity.google/cli/install.sh")),
    "copilot": Agent(
        "GitHub Copilot", "copilot", script("https://gh.io/copilot-install", 'PREFIX="$HOME/.local" bash')
    ),
    "opencode": Agent(
        "OpenCode",
        "opencode",
        script("https://opencode.ai/install", "bash -s -- --no-modify-path")
        + ' && mkdir -p ~/.local/bin && ln -sf "$HOME/.opencode/bin/opencode" ~/.local/bin/opencode',
        (".opencode/bin",),
    ),
    "kiro": Agent(
        "Kiro",
        "kiro-cli",
        script("https://cli.kiro.dev/install", "bash -s -- --no-modify-path"),
        (".local/bin/kiro-cli-chat", ".local/bin/kiro-cli-term"),
    ),
    "muse": Agent(
        "Muse Code", "muse", script("https://dev.meta.ai/install.sh"), (".local/bin/muse-bin-*", ".local/bin/.muse-*")
    ),
    "pi": Agent(
        "Pi",
        "pi",
        'npm install -g --prefix "$HOME/.local" --ignore-scripts @earendil-works/pi-coding-agent',
        (".local/lib/node_modules/@earendil-works/pi-coding-agent",),
    ),
    "fx": Agent("fx", "fx", script("https://fx.sh/setup.sh")),
}
"""In the order of the page. Grok Build is not here: T3 Code has that inside."""


class Agents:
    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self._busy: dict[str, str] = {}
        """The agent -> what is being done with it."""
        self._problems: dict[str, str] = {}
        self._jobs = Jobs()
        self._one_by_one = asyncio.Lock()
        """Some installers need much memory, and this is the machine that runs the home."""

    async def close(self) -> None:
        await self._jobs.cancel()

    def installed(self, key: str) -> bool:
        return (self.runtime.home / ".local/bin" / AGENTS[key].program).exists()

    def shown(self) -> list[dict[str, Any]]:
        """For the page."""
        return [
            {
                "id": key,
                "name": agent.name,
                "installed": self.installed(key),
                "busy": self._busy.get(key, ""),
                "problem": self._problems.get(key, ""),
            }
            for key, agent in AGENTS.items()
        ]

    def begin(self, key: str, what: str) -> None:
        """Install or remove one, in the background. Installing again gets its newest version."""
        if key not in AGENTS or what not in ("install", "remove"):
            raise ValueError("That is not something to install.")
        if key in self._busy:
            raise ValueError(f"{AGENTS[key].name} is being worked on already.")
        self._busy[key] = what
        self._problems.pop(key, None)
        self._jobs.start(self._do(key, what))

    async def _do(self, key: str, what: str) -> None:
        agent = AGENTS[key]
        try:
            async with self._one_by_one:
                if what == "install":
                    _LOGGER.info("Installing %s", agent.name)
                    await self._install(key)
                else:
                    await self._remove(agent)
            _LOGGER.info("%s: %s is done", agent.name, what)
        except (OSError, ValueError) as err:
            self._problems[key] = scrub(str(err))
            _LOGGER.warning("%s: %s did not work: %s", agent.name, what, self._problems[key])
        except Exception:
            self._problems[key] = "Something went wrong. The app's log says what."
            _LOGGER.exception("%s: %s did not work", agent.name, what)
        finally:
            del self._busy[key]

    async def _install(self, key: str) -> None:
        await self.runtime.own_files()
        process = await asyncio.create_subprocess_exec(
            "bash", "-o", "pipefail", "-c", AGENTS[key].install,
            cwd=self.runtime.home,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
            **self.runtime.as_user(),
        )  # fmt: skip
        try:
            async with asyncio.timeout(AT_MOST):
                out, _ = await process.communicate()
        except TimeoutError as err:
            raise ValueError("The installer took too long.") from err
        finally:
            if process.returncode is None:
                signal_group(process.pid, signal.SIGKILL)
                await process.wait()
        if process.returncode != 0:
            raise ValueError(f"The installer failed: {plain_error(out.decode(errors='replace'))}")
        if not self.installed(key):
            raise ValueError("The installer finished, but the program is not there.")

    async def _remove(self, agent: Agent) -> None:
        """As T3 Code's user: the folder is theirs, so a link in it must not lead to files of the app."""
        names = (f".local/bin/{agent.program}", *agent.rest)
        paths = [str(path) for name in names for path in self.runtime.home.glob(name)]
        process = await asyncio.create_subprocess_exec(
            "rm", "-rf", "--", *paths,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            **self.runtime.as_user(),
        )  # fmt: skip
        out, _ = await process.communicate()
        if process.returncode != 0:
            raise ValueError(f"Could not remove it: {plain_error(out.decode(errors='replace'))}")
