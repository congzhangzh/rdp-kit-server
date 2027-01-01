"""The hub's helper on macOS, and the hub itself when it is installed: each a LaunchDaemon with an account of its
own (hub.py and hub_service.py have the commands). A function here takes the daemon's label; without one it is the
helper's.

| What                     | Where                                                                       |
|--------------------------|-----------------------------------------------------------------------------|
| the program              | in the server's app, /Applications/FreeRDP-Shadow.app, which is root's       |
| the helper's key         | /Library/Application Support/rdp-kit-server/hub/data/, for its account only  |
| its log                  | log.txt beside data/, where only root makes files: no link can be put there  |
| what join made           | made.json beside data/: the account and the addresses; only those go again   |
| the daemons              | /Library/LaunchDaemons/io.github.congzhangzh.rdp-kit-hub*.plist              |
| the hub itself           | /Library/Application Support/rdp-kit-session-hub/: the same, and the program |

The helper calls the desktop server from an address made of the calling device's key, never from 127.0.0.1.
macOS has only that one, so a second daemon, root's, adds 127.77.0.1 to .8 to this Mac's own lo0 at each start
of the computer and ends. Until then, and without them, the helper lets nobody in.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import shlex
import shutil
import stat
import time
from pathlib import Path

from rdp_kit_server import bundle
from rdp_kit_server import record as rec
from rdp_kit_server.util import Stop, run

PROGRAM = "freerdp-session-hub"
LABEL = "io.github.congzhangzh.rdp-kit-hub"
ADDRESSES_LABEL = f"{LABEL}.addresses"
HUB = "io.github.congzhangzh.rdp-kit-session-hub"
DAEMONS = Path("/Library/LaunchDaemons")
ACCOUNT = "_rdpkithub"
HUB_ACCOUNT = "_rdpkitsessionhub"
NAME = f"the LaunchDaemon {LABEL}"
# the first where it was taken out of launchd, the second where it is in it and hangs
RESTART = (f"sudo launchctl bootstrap system /Library/LaunchDaemons/{LABEL}.plist; "
           f"sudo launchctl kickstart -k system/{LABEL}")
ADDRESSES = [f"127.77.0.{n}" for n in range(1, 9)]  # freerdp-session-hub.c, own_address()
NUMBERS = range(450, 500)  # macOS: for role accounts (sysadminctl -roleAccount)
KEY = ("line.key", "line.crt")  # the key and its certificate: one without the other is no key


def bundled() -> Path:
    return bundle.SERVER / "FreeRDP-Shadow.app" / "Contents" / "MacOS" / PROGRAM


def installed() -> Path:
    from rdp_kit_server import macos

    return macos.APP / "Contents" / "MacOS" / PROGRAM


def top() -> Path:
    return rec.system_dir() / "hub"


def folder() -> Path:
    return top() / "data"


def _root(*label: str) -> Path:
    from rdp_kit_server import hub_service

    return hub_service.OPT if label else top()


def _account(*label: str) -> str:
    return HUB_ACCOUNT if label else ACCOUNT


def _log(*label: str) -> Path:
    return _root(*label) / "log.txt"


def _plist(label: str) -> Path:
    return DAEMONS / f"{label}.plist"


# --- what join made here -----------------------------------------------------------------------


def _made(*label: str) -> dict:
    try:
        return json.loads((_root(*label) / "made.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_made(made: dict, *label: str) -> None:
    (_root(*label) / "made.json").write_text(json.dumps(made, indent=1) + "\n", encoding="utf-8")


def _dscl(*args: str, check: bool = True) -> str:
    done = run(["dscl", ".", *args], check=check, quiet=True)
    return done.stdout if done.returncode == 0 else ""


def _identity(*label: str) -> str:
    """The account's own number for life; "": there is no such account."""
    return _dscl("-read", f"/Users/{_account(*label)}", "GeneratedUID", check=False).partition(":")[2].strip()


def _ours(*label: str) -> bool:
    """Is the account there, and the one that we made?"""
    return bool(_identity(*label)) and _made(*label).get("identity") == _identity(*label)


def _addresses() -> list[str]:
    said = run(["ifconfig", "lo0"], check=False, quiet=True).stdout.split()
    return [b for a, b in zip(said, said[1:]) if a == "inet"]


def check(*label: str) -> None:
    """Before a join or an install: is a name of ours taken by somebody else?"""
    account = _account(*label)
    if _identity(*label) and not _ours(*label):
        raise Stop(f"there is an account {account} on this Mac already, and rdp-kit-server didn't make it. "
                   "Nothing was changed.")
    group = _dscl("-read", f"/Groups/{account}", "PrimaryGroupID", check=False)
    if group and not _ours(*label):
        raise Stop(f"there is a group {account} on this Mac already, and rdp-kit-server didn't make it. "
                   "Nothing was changed.")


def _free_number() -> int:
    used = {int(line.split()[-1]) for what, key in (("/Users", "UniqueID"), ("/Groups", "PrimaryGroupID"))
            for line in _dscl("-list", what, key).splitlines() if line.split()[-1].lstrip("-").isdigit()}
    for number in NUMBERS:
        if number not in used:
            return number
    raise Stop(f"this Mac has no free number for an account from {NUMBERS[0]} to {NUMBERS[-1]}. Nothing was changed.")


def _make_account(*label: str) -> int:
    """Its number. Hidden, no password, no shell, no home."""
    check(*label)
    if _ours(*label):
        return _made(*label)["number"]
    account = _account(*label)
    number = _free_number()
    # the user first, and written down at once: whatever stops us after it, leave finds and removes it
    _dscl("-create", f"/Users/{account}")
    if not _identity(*label):
        raise Stop(f"macOS did not make the account {account}")
    _write_made({**_made(*label), "identity": _identity(*label), "number": number}, *label)
    for key, value in (("UniqueID", number), ("PrimaryGroupID", number), ("IsHidden", 1), ("Password", "*"),
                       ("RealName", "RDP Kit session hub" + ("" if label else " helper")),
                       ("UserShell", "/usr/bin/false"), ("NFSHomeDirectory", "/var/empty")):
        _dscl("-create", f"/Users/{account}", key, str(value))
    _dscl("-create", f"/Groups/{account}")
    _dscl("-create", f"/Groups/{account}", "PrimaryGroupID", str(number))
    _dscl("-create", f"/Groups/{account}", "Password", "*")
    return number


def _drop_account(*label: str) -> None:
    if _ours(*label):
        for kind in ("Users", "Groups"):
            _dscl("-delete", f"/{kind}/{_account(*label)}", check=False)


def _give(number: int) -> None:
    """The folder and the key are the account's. Only these: nothing else is there before the helper's first
    start (remove() leaves nothing but the key), so no file the helper could have put there is given away."""
    for path in (folder(), *(folder() / name for name in KEY)):
        if os.path.lexists(path):
            os.chown(path, number, number, follow_symlinks=False)


def make_folder() -> None:
    top().mkdir(parents=True, exist_ok=True)
    top().chmod(0o755)
    folder().mkdir(mode=0o700, exist_ok=True)
    try:
        _give(_make_account())
    except Stop:
        remove()
        raise


def caller(*label: str) -> dict:
    """For subprocess: the program's own commands run as its account too, so root writes nothing in its folder."""
    number = _made(*label)["number"]
    return {"user": number, "group": number, "extra_groups": [], "cwd": "/"}


# --- launchd ---------------------------------------------------------------------------------------


def _loaded(label: str) -> bool:
    return run(["launchctl", "print", f"system/{label}"], check=False, quiet=True).returncode == 0


def _unload(label: str) -> None:
    run(["launchctl", "bootout", f"system/{label}"], check=False, quiet=True)
    end = time.monotonic() + 15
    while _loaded(label) and time.monotonic() < end:  # bootout returns before the program has ended
        time.sleep(0.2)


def _plist_bytes(label: str, what: dict) -> bytes:
    return plistlib.dumps({"Label": label, **what})


def _load(label: str, what: dict) -> None:
    path = _plist(label)
    path.write_bytes(_plist_bytes(label, what))
    path.chmod(0o644)
    run(["launchctl", "bootstrap", "system", str(path)], quiet=True)


def _pid(*label: str) -> str:
    """The daemon's process, "": it doesn't run. Everybody may ask this, launchctl answers only root."""
    from rdp_kit_server import hub_service

    program, its = (_root(*label) / PROGRAM, f" hub {hub_service.STATE} ") if label else \
        (installed(), f" computer {folder()} ")
    for line in run(["ps", "-axww", "-o", "pid=,command="], check=False, quiet=True).stdout.splitlines():
        pid, _, command = line.strip().partition(" ")
        if command.strip().startswith(str(program)) and its in command:
            return pid
    return ""


def active(*label: str) -> bool:
    return bool(_pid(*label))


def name(*label: str) -> str:
    """For people."""
    return f"the LaunchDaemon {label[0]}" if label else NAME


def restart(*label: str) -> str:
    """What starts it again, for people."""
    return RESTART.replace(LABEL, label[0]) if label else RESTART


def _daemon(program: Path, words: list[str], *label: str) -> dict:
    account, log = _account(*label), str(_log(*label))
    return {"ProgramArguments": [str(program), *words], "UserName": account, "GroupName": account, "RunAtLoad": True,
            "KeepAlive": True, "ThrottleInterval": 5, "Umask": 0o077, "WorkingDirectory": "/",
            "StandardOutPath": log, "StandardErrorPath": log}


def _fresh_log(number: int, *label: str) -> None:
    log = _log(*label)
    if log.exists() and log.stat().st_size > 1_000_000:
        os.replace(log, log.with_suffix(".old"))
    # made here and given to the account: launchd opens it again at each start, as whom doesn't matter then
    os.close(os.open(log, os.O_WRONLY | os.O_CREAT, 0o600))
    os.chown(log, number, number, follow_symlinks=False)


def start(words: list[str], *label: str) -> None:
    """words: the program's own, without the program."""
    if label:
        return _start_hub(words)
    for label in (LABEL, ADDRESSES_LABEL):
        _unload(label)
    made = _made()
    # one that was there before join is somebody else's: used, never removed
    here = _addresses()
    made.setdefault("addresses", [a for a in ADDRESSES if a not in here])
    _write_made(made)
    add = "; ".join(f"/sbin/ifconfig lo0 alias {a} netmask 255.255.255.255" for a in made["addresses"]) or ":"
    _load(ADDRESSES_LABEL, {"ProgramArguments": ["/bin/sh", "-c", add], "RunAtLoad": True})
    _fresh_log(made["number"])
    _load(LABEL, _daemon(installed(), words))
    _wait(lambda: active() and set(ADDRESSES) <= set(_addresses()))


def _wait(ready, *label: str) -> None:
    end = time.monotonic() + 15
    while not ready():
        if time.monotonic() > end:
            raise Stop(f"{name(*label)} does not start: see {_log(*label)} (sudo)")
        time.sleep(0.2)


def pause() -> None:
    """It doesn't run: the server here has no hub. start() makes it again."""
    _unload(LABEL)
    _plist(LABEL).unlink(missing_ok=True)


# --- the hub itself: hub_service.py puts its program and its folder there ------------------------------


def close(path: Path) -> None:
    """Only root gets into this folder."""
    path.chmod(0o700)


def written(words: list[str], *label: str) -> bytes:
    """How launchd is told to start it."""
    return _plist_bytes(label[0], _daemon(_root(*label) / PROGRAM, words, *label))


def now(*label: str) -> bytes:
    try:
        return _plist(label[0]).read_bytes()
    except OSError:
        return b""


def stop(*label: str) -> None:
    _unload(label[0])


def _start_hub(words: list[str]) -> None:
    from rdp_kit_server import hub_service

    _unload(HUB)
    number = _make_account(HUB)
    state = hub_service.STATE
    if state.stat().st_uid != number:  # root's, made by hub_service.py: no link is in it
        for path in (*state.rglob("*"), state):
            os.chown(path, number, number, follow_symlinks=False)
    _fresh_log(number, HUB)
    _load(HUB, _daemon(_root(HUB) / PROGRAM, words, HUB))
    _wait(lambda: active(HUB), HUB)


def _remove_hub() -> None:
    from rdp_kit_server import hub_service

    _unload(HUB)
    _plist(HUB).unlink(missing_ok=True)
    if _ours(HUB) and hub_service.STATE.is_dir():
        hub_service.take_back()  # the account goes, and its number may be somebody else's later
    _drop_account(HUB)
    for path in (_root(HUB) / "made.json", _log(HUB), _log(HUB).with_suffix(".old")):
        path.unlink(missing_ok=True)


OPEN = "uvx rdp-kit-server hub install --open-firewall"


def firewall(port: int) -> list[list[str]]:
    """The Mac's own firewall blocks programs, not ports. Never run without the person's yes."""
    from rdp_kit_server import macos

    program = str(_root(HUB) / PROGRAM)
    return [[macos.SOCKETFILTERFW, "--add", program], [macos.SOCKETFILTERFW, "--unblockapp", program]]


def firewall_open(port: int) -> None:
    for command in firewall(port):
        run(command, check=False, quiet=True)


def firewall_close() -> None:
    from rdp_kit_server import macos

    run([macos.SOCKETFILTERFW, "--remove", str(_root(HUB) / PROGRAM)], check=False, quiet=True)


def _firewall_on() -> bool:
    from rdp_kit_server import macos

    return "enabled" in run([macos.SOCKETFILTERFW, "--getglobalstate"], check=False, quiet=True).stdout.lower()


def _let_in() -> bool:
    """Is the hub's program in the firewall's list, and allowed? --getappblocked says "permitted" of every program
    that isn't in it, and the firewall keeps the others out all the same."""
    from rdp_kit_server import hub_service, macos

    said = run([macos.SOCKETFILTERFW, "--listapps"], check=False, quiet=True)
    if said.returncode == 0 and "apps" in said.stdout.lower():
        after = said.stdout.partition(str(_root(HUB) / PROGRAM))[2]
        return bool(re.match(r"\s*\(\s*allow", after, re.IGNORECASE))
    return bool((hub_service.info() or {}).get("firewall"))  # macOS doesn't say: what install wrote down


def firewall_shut(port: int) -> list[tuple[str, str]]:
    """Why nobody reaches the hub from outside, each with what to do; the words are the product owner's."""
    if not _firewall_on() or _let_in():
        return []
    return [("The Mac's firewall is on, and nothing was opened in it.", OPEN)]


def firewall_words(port: int) -> list[str]:
    """What install says at its end."""
    if not _firewall_on():
        return ["The Mac's firewall is off, so there is nothing to open in it."]
    shut = firewall_shut(port)
    if not shut:
        return ["The Mac's firewall now lets other devices in to the hub's program."]
    return [f"{shut[0][0]} To let the other devices in:", f"    {OPEN}", "Or by hand:",
            *("    sudo " + " ".join(shlex.quote(word) for word in command) for command in firewall(port))]


# --- and what goes again -----------------------------------------------------------------------------


def _read_plain(path: Path) -> bytes:
    """A file of the key, and only if it is a plain file of its own: root reads it where the helper could write."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return b""
    with os.fdopen(fd, "rb") as f:
        what = os.fstat(fd)
        return f.read() if stat.S_ISREG(what.st_mode) and what.st_nlink == 1 and what.st_size < 65536 else b""


def remove(*label: str) -> None:
    """Everything but the key, which is root's from now on."""
    if label:
        return _remove_hub()
    for label in (LABEL, ADDRESSES_LABEL):
        _unload(label)
        _plist(label).unlink(missing_ok=True)
    made = _made()
    for address in made.get("addresses", []):
        run(["ifconfig", "lo0", "-alias", address], check=False, quiet=True)
    _drop_account()
    if folder().is_dir():
        key = {name: _read_plain(folder() / name) for name in KEY}
        shutil.rmtree(folder())
        folder().mkdir(mode=0o700)
        for name in KEY if all(key.values()) else ():
            fd = os.open(folder() / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(key[name])
    for path in (top() / "made.json", _log(), _log().with_suffix(".old")):
        path.unlink(missing_ok=True)


def clear() -> None:
    """After remove(): the key too."""
    if top().exists():
        remove()
        shutil.rmtree(top())


def log(*label: str, lines: int = 50) -> str:
    """What it said last; "" for somebody who may not look into its folder."""
    try:
        return "\n".join(_log(*label).read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""
