"""rdp-kit-server update: is there a newer server, and (only when it is typed) put it here.

Nobody is asked anything until somebody types `update --check` or turns the looking on with
`update --auto on` (off as it comes). Then `status`, at a terminal and once a day, looks too; it
says a newer version in one line, never in a script or a service, and never with another exit code.
What was found is kept in updates.json beside the user's record, so `status` can say it again
without asking anybody.
"""

from __future__ import annotations

import json
import sys
import threading
import time

from rdp_kit_server import TOOL, __version__, updates
from rdp_kit_server import record as rec
from rdp_kit_server.util import say

DAY, HOUR = 86400, 3600
PATIENCE = 2.0  # seconds status waits for a look that runs beside it
ON = ("status looks for a newer version now, once a day and only at a terminal: one question to GitHub for the "
      "list of our releases. Nothing about you or this computer is sent; GitHub sees your internet address, as "
      f"with any web page. {TOOL} update --auto off turns it off.")
OFF = f"Nobody is asked about newer versions any more, unless you type {TOOL} update --check."


def _file():
    return rec.user_dir() / "updates.json"


def _load() -> dict:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(**changed) -> None:
    """What cannot be kept is asked again: never a reason to fail."""
    try:
        _file().parent.mkdir(parents=True, exist_ok=True)
        _file().write_text(json.dumps(_load() | changed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        pass


def forget() -> None:
    """Uninstall: nothing of this is left."""
    _file().unlink(missing_ok=True)
    try:
        _file().parent.rmdir()
    except OSError:  # not there, or something else is in it
        pass


def _remember(newer: updates.Newer | None) -> None:
    _save(newest={"version": newer.version, "what": newer.what, "security": newer.security} if newer else None,
          next=time.time() + DAY)


def remembered(have: str) -> updates.Newer | None:
    """The newer version the last look found, unless it is here by now."""
    kept = _load().get("newest")
    if not isinstance(kept, dict):
        return None
    number = updates.key(str(kept.get("version")))
    if not number or number <= updates.at_least(have):
        return None
    return updates.Newer(kept["version"], updates.plain(str(kept.get("what") or "")), kept.get("security") is True)


def installed() -> str:
    """The version of the server that is installed here, else this command's own."""
    records = rec.find()
    return records[0].tool_version if records else __version__


def command() -> str:
    """The command that brings the newest server the way this one was installed."""
    kind, line = updates.way()
    if kind in (updates.TOOL, updates.UVX):
        return f"uvx {updates.NAME}@latest install"
    return f"{line}, then: {updates.NAME} install" if line else ""


def check() -> int:
    have = installed()
    try:
        newer = updates.look(have)
    except updates.Failed as e:
        say(f"Can't tell if there is a newer version: {e}.")
        return 1
    _remember(newer)
    if newer:
        say(updates.said(newer, have))
        say(updates.how(command()))
    elif updates.key(have):
        say(f"You have the newest version for this system ({have}).")
    else:
        say(f"This server ({have}) is no release of ours, and there is no newer one for this system.")
    return 0


def auto(on: bool) -> int:
    _save(look=on)
    if _load().get("look") is not on:
        say(f"Can't keep that choice in {_file()}.")
        return 1
    say(ON if on else OFF)
    return 0


class Beside:
    """The look beside a status: started before it, so it costs no time of its own."""

    def __init__(self):
        self.thread = None
        self.terminal = _terminal()
        kept = _load()
        due = kept.get("next")
        waits = isinstance(due, (int, float)) and time.time() < due <= time.time() + DAY
        if self.terminal and kept.get("look") is True and not waits:
            self.thread = threading.Thread(target=self._look, args=(installed(),), daemon=True)
            _save(next=time.time() + HOUR)  # no answer: not again at each status
            self.thread.start()

    @staticmethod
    def _look(have: str) -> None:
        try:
            _remember(updates.look(have))
        except Exception:  # noqa: BLE001
            pass  # silent: nobody asked just now

    def say(self) -> None:
        if not self.terminal:
            return
        if self.thread:
            self.thread.join(PATIENCE)
        newer = remembered(installed())
        if newer:
            say(f"Version {newer.version} is here{', with a security repair' if newer.security else ''}: "
                f"{TOOL} update --check says what is new")


def _terminal() -> bool:
    try:
        return sys.stdout.isatty()
    except (AttributeError, ValueError):
        return False


def run(args) -> int:
    if args.auto:
        return auto(args.auto == "on")
    return check()
