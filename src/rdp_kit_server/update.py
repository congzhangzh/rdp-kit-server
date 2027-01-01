"""rdp-kit-server update: is there a newer server, and (only when it is typed) put it here.

Nobody is asked anything until somebody types `update --check` or turns the looking on with
`update --auto on` (off as it comes). Then `status`, at a terminal and once a day, looks too; it
says a newer version in one line, never in a script or a service, and never with another exit code.
What was found is kept in updates.json beside the user's record, so `status` can say it again
without asking anybody.

`update` fetches the new version into a folder of its own and checks it (updates.get; nothing has
changed until then), then lets that version run its own `install`, the way every update went before:
it keeps the settings, and the version before for `rollback`. With --go-back, that install watches
over itself (guarded): a person who works on this computer from elsewhere can't type `rollback` when
the new server doesn't answer, so the old one comes back alone. It runs with the rights the install
has already, so no password is asked at the moment nobody can type one.
"""

from __future__ import annotations

import json
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from rdp_kit_server import TOOL, __version__, updates
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.listen import joined
from rdp_kit_server.util import run as run_program
from rdp_kit_server.util import say

DAY, HOUR = 86400, 3600
PATIENCE = 2.0  # seconds status waits for a look that runs beside it
WITHIN = 60.0  # seconds in which a new server has to accept a connection, else the old one comes back
STEADY = 2.0  # and once more after this: a server that dies at once and is started again doesn't count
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
    return check() if args.check else update()


# --- update -----------------------------------------------------------------------------------

DROPS = ("Your connection drops for a few seconds while the server starts again. Your programs keep running, and "
         "every setting stays as it is.")
COMES_BACK = ("If the new server doesn't accept a connection within 60 seconds, the one you have now comes back by "
              "itself.")


def update() -> int:
    """The press, at a terminal: nothing else ever starts an update."""
    records = rec.find()
    if not records:
        say(f"rdp-kit-server hasn't installed a server here: uvx {updates.NAME}@latest install")
        return 2
    record, have = records[0], records[0].tool_version
    kind, _ = updates.way()
    untouched = " Nothing was changed."
    folder = None
    try:
        newer = updates.look(have)
        _remember(newer)
        if not newer:
            say(f"You have the newest version for this system ({have}).")
            return 0
        say(updates.said(newer, have))
        if not sys.platform.startswith("linux"):
            say(f"On {'a Mac' if sys.platform == 'darwin' else 'Windows'} a new server can't give way to the old one "
                "by itself yet, so update doesn't replace it here.")
            say(updates.how(command()))
            return 1
        if kind == updates.OTHER or not updates.uv():
            say(updates.how(command()))
            return 1
        say("Getting it and checking it…" + ("" if updates.signature_checked_here() else f" {updates.UNSIGNED}"))
        folder = updates.new_folder(rec.user_dir())
        updates.get(newer, folder)
        say(f"{DROPS} {COMES_BACK}")
        from rdp_kit_server import hub

        if hub.breaks():
            say(hub.breaks())
        say()
        worked = answering(record)
        with outlast():
            code = subprocess.call([updates.uv(), *updates.new_version(newer, folder, "install", "--go-back")])
            now = next((r for r in rec.find() if r.mode == record.mode), None)
            if code or not now or now.tool_version != newer.version:
                # cut off (kill -9, say): the guard outside of it is bringing the old server back
                if worked and not accepted(record, worked, 5):
                    say("The update was cut off. The server you had comes back by itself…")
                    say("It accepts connections again." if accepted(record, worked, 2 * WITHIN) else
                        f"It doesn't answer yet. What is wrong: {TOOL} doctor")
                return code or 1
        untouched = f" The server is version {newer.version} now; only this command is still {__version__}."
        if kind == updates.UVX:  # the next plain `uvx rdp-kit-server` is the new version too
            updates.fetched(newer, folder)
        else:
            with outlast("SIGHUP", "SIGTERM"):  # for a moment there is no program here, only the old one aside
                updates.put(newer, folder, Path(sys.prefix), __version__)
                updates.settled(Path(sys.prefix))
        return 0
    except (updates.Failed, OSError) as e:
        say(f"Not updated: {e}.{untouched}" if untouched.startswith(" Nothing") else f"{e}.{untouched}")
        return 1
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


# --- the new server has to answer ---------------------------------------------------------------

# X.224 Connection Request with RDP's negotiation request (TLS or CredSSP), see [MS-RDPBCGR]
ASK = bytes.fromhex("0300 0013 0e e0 0000 0000 00 0100 0800 03000000".replace(" ", ""))
CONFIRM = 0xD0
USERS = "a user's shadow server"


def speaks_rdp(address: str, port: int, manager: bool, timeout: float = 3.0) -> bool:
    """A connection to address (a path: the session manager's socket) is taken, RDP's connection request is
    read and answered. A port that only takes the connection is no server. The answer is RDP's connection
    confirm; the session manager passes on only a request that names a user, and turns this one away: it
    closes the connection. (Naming one here could start a desktop for them.)"""
    try:
        with socket.socket(socket.AF_UNIX if address.startswith("/") else
                           socket.AF_INET6 if ":" in address else socket.AF_INET) as s:
            s.settimeout(timeout)
            s.connect(address if address.startswith("/") else (address, port))
            s.sendall(ASK)
            got = b""
            while len(got) < 6 and (more := s.recv(64)):
                got += more
        return manager and not got or len(got) >= 6 and got[0] == 3 and got[5] & 0xF0 == CONFIRM
    except OSError:
        return False


def answering(record: rec.Record) -> set[str]:
    """The addresses of this server where somebody could connect now; behind the session manager also
    whether the program it starts for each user runs at all."""
    from rdp_kit_server import linux

    where, manager = linux.listens_at(lis.of(record), record.mode), record.mode == "sesman"
    found = {a for a in ([where.socket] if where.socket else where.probe_host().split(","))
             if speaks_rdp(a, where.port, manager)}
    if found and manager:
        text = run_program([str(linux.OPT / "bin" / "freerdp-shadow-cli"), "/help"], check=False, quiet=True,
                           timeout=20)
        if "bind-address" in text.stdout + text.stderr:
            found.add(USERS)
    return found


def accepted(record: rec.Record, wanted: set[str], seconds: float) -> bool:
    """Within seconds every one of the wanted addresses answers, and still does a moment later."""
    end = time.monotonic() + seconds
    while True:
        if wanted <= answering(record):
            time.sleep(STEADY)
            if wanted <= answering(record):
                return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.5)


class _Said:
    """What is said, to a terminal that may be gone (it was inside the connection that dropped)."""

    def __init__(self, stream):
        self.stream = stream

    def write(self, text: str) -> int:
        try:
            self.stream.write(text)
        except (OSError, ValueError):
            pass
        return len(text)

    def flush(self) -> None:
        try:
            self.stream.flush()
        except (OSError, ValueError):
            pass

    def __getattr__(self, name):
        return getattr(self.stream, name)


@contextmanager
def outlast(*more: str):
    """The keys of a terminal reach every process in it: the one that waits for the install must not end
    (and take the install's own folder away) while that one works. Handlers, not SIG_IGN: what is started
    here gets the default again, and decides for itself. more: what else must not end this program."""
    keys = [k for name in ("SIGINT", "SIGQUIT", *more) if (k := getattr(signal, name, None))]
    kept = {k: signal.signal(k, lambda *_: None) for k in keys}
    try:
        yield
    finally:
        for k, was in kept.items():
            signal.signal(k, was if was is not None else signal.SIG_DFL)


def guarded(p, mode: str, install) -> int:
    """install --go-back: the install, and when the server doesn't answer within 60 s, the version before it
    back, with nobody asked. The install's own exit code, 2 after going back. That is the way back while
    this program lives; goback.py's guard, armed right before the stop, is the one for when it doesn't."""
    folder = p.record_dir(mode)
    before = rec.load(folder)
    if not before or not sys.platform.startswith("linux"):  # a first install: nothing to go back to
        return install()
    from rdp_kit_server import goback, hub

    worked = answering(before)
    streams = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = _Said(sys.stdout), _Said(sys.stderr)
    try:
        with goback.wanted():
            try:
                code = install()
            except KeyboardInterrupt:  # before the stop: after it, Ctrl-C is ignored
                code = 130
            except Exception as e:  # noqa: BLE001 (whatever it was, the server must answer again)
                say(f"rdp-kit-server: {e}")
                code = 2
            guard = goback.guard
            if not guard:  # the server was never stopped
                if code:
                    say("Not updated: the server you had runs on as before.")
                else:
                    hub.service_follows(mode)
                return code
            over = False
            try:
                code, over = _judged(p, guard, before, worked, code)
            finally:
                if over:
                    guard.disarm()
                else:
                    guard.let_go()
            if code == 0:  # the server stays: now an installed hub too, which has no part in that answer
                hub.service_follows(mode)
            return code
    finally:
        sys.stdout, sys.stderr = streams


def _gateway_as_before(before: rec.Record) -> None:
    """The script that brought the old server back knows nothing of the web gateway: its units go with the version
    that put them there."""
    if not sys.platform.startswith("linux"):
        return
    from rdp_kit_server import webgateway

    try:
        webgateway.follow(rec.load(before.path.parent) or before)
    except Exception as e:  # noqa: BLE001 (the server is back; doctor says what is left)
        say(f"rdp-kit-server: the web gateway: {e}")


def _judged(p, guard, before: rec.Record, worked: set[str], code: int) -> tuple[int, bool]:
    """The new server answers: 0. It doesn't, or never got as far as its start: the old one back. And whether
    that is over: a server has answered, or the script that brings the old one back has ended well."""
    if guard.started:
        if code == 0 and not worked:  # an address that isn't there now, say: silence then proves nothing
            say(f"The server took no connection before the update, so it is not watched now: {TOOL} doctor")
            return 0, True
        now = rec.load(before.path.parent) or before
        left = guard.since + WITHIN - time.monotonic()
        if worked and not accepted(now, worked, 0):
            say(f"Waiting up to {max(left, 0):.0f} seconds for the new server's answer… (Ctrl-C doesn't stop this)")
        if worked and accepted(now, worked, left):
            if code:  # slow to start: install had given up on it
                say("It accepts connections now.")
            return 0, True
    say()
    over = answers = False
    try:
        if guard.started:
            missing = sorted(worked - answering(before))
            say(f"The new server doesn't answer{f' ({joined(missing)})' if missing else ''}: the old one comes back.")
            p.rollback(replace(p.back_plan(before.mode), clients=0))  # clients: nobody is there to be asked
            from rdp_kit_server import hub

            hub.follow(before.mode)
            over = answers = accepted(before, worked, WITHIN / 2)
        else:
            say("The update did not go through: the server you had comes back.")
    except Exception as e:  # noqa: BLE001 (a full disk, say)
        say(f"rdp-kit-server: {e}")
    if not over:  # the way that needs no room on the disk and nothing of the new version
        over = guard.restore()
        if over:
            _gateway_as_before(before)
        answers = over and accepted(before, worked, WITHIN / 2)
    if not over:  # what answers now may be the server that is just being stopped
        say(f"The server you had is not back yet. That goes on by itself, also without this command: {TOOL} doctor")
    elif answers and worked:
        say(f"Not updated: the server is version {before.tool_version} again, as it was, and accepts connections.")
    elif answers:
        say(f"Not updated: the server is version {before.tool_version} again, as it was: {TOOL} doctor")
    else:
        say(f"The server you had is back and doesn't answer either. What is wrong: {TOOL} doctor")
    return 2, over
