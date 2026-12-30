"""Run by Home Assistant before and after a backup, see config.yaml: ``python -m mecode.backup pause`` or ``resume``.

It asks the running app, which lets T3 Code stand still meanwhile (``Runtime.pause``). A failure here would make the
whole backup fail, so it is only told.
"""

import sys
import urllib.request

PORT = 8099

if __name__ == "__main__":
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/backup/{sys.argv[1]}", data=b"", timeout=10)
    except OSError as err:
        print(f"The app did not {sys.argv[1]}: {err}")
