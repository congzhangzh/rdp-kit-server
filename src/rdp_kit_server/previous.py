"""The way back: every update keeps the version before it, and `rollback` swaps the two (both ways).

The release manager and the product owner, 2026-12-02 (the owner's worry: "I can't install the
latest server, I worry you will break it"). One generation is kept:
- the server's folder, renamed beside itself to <folder>.previous by the update (a rename, no copy;
  Linux /opt/freerdp-host.previous or ~/.local/opt/freerdp-host.previous, Windows
  %ProgramFiles%\\rdp-kit-server\\server.previous);
- in the record's folder, previous/: the record as it was, byte for byte (install.json), the
  service's own definition as it was (Linux: the unit file, byte for byte; Windows: the service's
  command line), and kept.json: which version is kept, which one it was replaced by, since when.
`rollback` puts the kept one back and keeps the newer one in its place, so `rollback` again goes
forward again. Uninstall removes both. macOS: not yet (the kit's install-daemon.sh replaces the
app itself; the A1 question about the Mac's permissions is still open).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass
from dataclasses import replace as replace_fields
from pathlib import Path

from rdp_kit_server import TOOL, __version__
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import manifest_version
from rdp_kit_server.util import NEW, Stop, remove_tree, replace

# the first rdp-kit-server that keeps the previous version at an update (the product owner's
# "from version <V> on"); set to that release's tag in its notes commit
FIRST = "20261202.1"
KEPT = "kept.json"
RECORD = "install.json"
SUFFIX = ".previous"
SWAP = ".rdp-kit-server-swap"

# the product owner's words (drafts/safe-update-words.v1)
NOTHING = "Nothing was changed."
SAID_NO = "Not going back."
DRY_FIRST = "Dry run: nothing has been changed. This is what `install` would do:"
DRY_LAST = "To do it, run the same command without --dry-run."
DRY_NOW = "(Clients and idle servers are counted now; they may change before you run it.)"
DRY_REFUSED = "This update would be refused: "
UNTOUCHED = "Your desktop choice and your sessions are not touched."
# A0 with rollback in place of install (asked of the product owner, 2026-12-02)
BACK_FIRST = "Dry run: nothing has been changed. This is what `rollback` would do:"


def folder_of(record_folder: Path) -> Path:
    return record_folder / "previous"


def server_of(server_folder: Path) -> Path:
    return server_folder.with_name(server_folder.name + SUFFIX)


HISTORY = ("Can't reach PyPI to find the earlier version: its versions are listed at "
           "https://pypi.org/project/rdp-kit-server/#history")


def older_install(version: str | None, lead: str = "To install an older version") -> str:
    """The product owner's line with a command that can be pasted as it is (never a placeholder:
    The owner's rule since 20261130.19); the history link when the version can't be known."""
    return f"{lead}: `uvx rdp-kit-server=={version} install`" if version else HISTORY


def pypi_versions(timeout: float = 5.0) -> list[str] | None:
    """rdp-kit-server's releases on PyPI (its JSON API), None when it can't be reached."""
    import urllib.request

    try:
        with urllib.request.urlopen("https://pypi.org/pypi/rdp-kit-server/json", timeout=timeout) as reply:
            return list(json.loads(reply.read().decode("utf-8")).get("releases", {}))
    except (OSError, ValueError):
        return None


def earlier_version(record: rec.Record) -> str | None:
    """The rdp-kit-server release just before the one that installed what runs now: the record's
    updated_from when it has one, else the newest PyPI release older than its tool_version (asked
    then); None when neither can tell."""
    from rdp_kit_server.notes import version_key

    if version_key(record.updated_from):
        return record.updated_from
    mine = version_key(record.tool_version)
    if not mine:
        return None
    found = [v for v in pypi_versions() or []
             if re.fullmatch(r"\d{8}\.\d+", v) and (k := version_key(v)) and k < mine]
    return max(found, key=version_key) if found else None


@dataclass
class Kept:
    """What previous/ holds, read back: the kept record (and its bytes), the service definition
    (bytes), and kept.json's facts."""
    record: rec.Record
    record_bytes: bytes
    service: bytes
    live_server: str
    live_kit: str
    since: str
    folder: Path
    server: Path


def kept_record(data: bytes) -> rec.Record:
    fields = json.loads(data.decode("utf-8"))
    return rec.Record(**{k: fields[k] for k in rec.Record.__dataclass_fields__ if k in fields and k != "path"})


def keep(record_folder: Path, server_folder: Path, old_bytes: bytes, service: bytes, service_name: str,
         old: rec.Record, new_server: str, new_kit: str, owner_only: bool = False) -> bool:
    """An update, before it changes anything: the old server folder renamed to <folder>.previous
    (an older one there removed first), and previous/ written. False, and nothing kept, when the
    old folder isn't install's own (no marker: then there is nothing whole to go back to)."""
    if not (server_folder / rec.MARKER).exists():
        return False
    kept_server = server_of(server_folder)
    with contextlib.suppress(OSError):
        kept_server.rmdir()  # only an empty one goes: the very end of a removal that was cut off
    if kept_server.exists() and not remove_tree(kept_server):
        raise Stop(f"{kept_server} is there, and rdp-kit-server did not put it there: move it away, then "
                   f"run {TOOL} install again")
    folder = folder_of(record_folder)
    fresh = folder.with_name(folder.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    _write(fresh / RECORD, old_bytes)
    _write(fresh / service_name, service)
    facts = {"kept_server": old.server_version, "kept_kit": old.kit_release, "kept_tool": old.tool_version,
             "live_server": new_server, "live_kit": new_kit, "since": time.strftime("%Y-%m-%d %H:%M:%S %z"),
             "by": __version__, "service": service_name}
    _write(fresh / KEPT, (json.dumps(facts, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    # the server first: notes that name a kept version are written only once it is there (an update
    # that stops here leaves the earlier notes, and the live version, as they were)
    try:
        replace(server_folder, kept_server)
    except OSError:
        shutil.rmtree(fresh, ignore_errors=True)
        raise
    if folder.exists():
        shutil.rmtree(folder)
    os.replace(fresh, folder)
    return True


def _write(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    if sys.platform != "win32":
        os.chmod(path, 0o644)


def load(record_folder: Path, server_folder: Path) -> tuple[Kept | None, str]:
    """(what is kept, ""), or (None, why not): "none" when nothing is kept at all."""
    folder = folder_of(record_folder)
    try:
        facts = json.loads((folder / KEPT).read_text(encoding="utf-8"))
        record_bytes = (folder / RECORD).read_bytes()
        service = (folder / facts["service"]).read_bytes()
        record = kept_record(record_bytes)
    except FileNotFoundError:
        return None, "none"
    except (OSError, ValueError, KeyError, TypeError) as e:
        return None, f"its notes in {folder} can't be read: {e}"
    return Kept(record, record_bytes, service, facts["live_server"], facts["live_kit"], facts.get("since", ""),
                folder, server_of(server_folder)), ""


def check(kept: Kept | None, why: str, live: rec.Record) -> Kept:
    """The refusals of `rollback` (the product owner's words), each before anything changes."""
    if kept is None and why == "none":
        raise Stop(f"There's no previous version to go back to: rdp-kit-server keeps one at each update from "
                   f"version {FIRST} on. {older_install(earlier_version(live))}\n{NOTHING}")
    if kept is None:
        raise Stop(f"The kept version is incomplete ({why}), so going back could break the server. "
                   f"{older_install(earlier_version(live), 'To install it fresh')}\n{NOTHING}")
    if (kept.live_server, kept.live_kit) != (live.server_version, live.kit_release) or kept.record.mode != live.mode:
        raise Stop(f"The kept version no longer matches this server (it was installed again since). "
                   f"{older_install(kept.record.tool_version)}\n{NOTHING}")
    what = whole(kept)
    if what:
        raise Stop(f"The kept version is incomplete ({what}), so going back could break the server. "
                   f"{older_install(kept.record.tool_version, 'To install it fresh')}\n{NOTHING}")
    return kept


def whole(kept: Kept) -> str:
    """"" when the kept server folder is the one the kept record names; else what is wrong."""
    if not kept.server.is_dir():
        return f"{kept.server} is not there"
    if not (kept.server / rec.MARKER).exists():
        return f"{kept.server} has no {rec.MARKER}"
    have = manifest_version(kept.server)
    if have != kept.record.server_version:
        return f"{kept.server}'s MANIFEST says {have or 'nothing'}, its record {kept.record.server_version}"
    return ""


def swap(live: Path, kept: Path) -> None:
    """The live server folder and the kept one change places (renames only)."""
    middle = live.with_name(live.name + SWAP)
    if middle.exists():
        remove_tree(middle)
    if live.exists():
        replace(live, middle)
    replace(kept, live)
    if middle.exists():
        replace(middle, kept)


def prepare_back(kept: Kept, live_bytes: bytes, live_service: bytes, live: rec.Record) -> Path:
    """What write_back puts in place, written beside it: all that needs room on the disk, before the server
    is stopped. previous/ will hold the newer version, so `rollback` again goes forward."""
    facts = json.loads((kept.folder / KEPT).read_text(encoding="utf-8"))
    name = facts["service"]
    facts.update({"kept_server": live.server_version, "kept_kit": live.kit_release, "kept_tool": live.tool_version,
                  "live_server": kept.record.server_version, "live_kit": kept.record.kit_release,
                  "since": time.strftime("%Y-%m-%d %H:%M:%S %z"), "by": __version__})
    fresh = kept.folder.with_name(kept.folder.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    try:
        fresh.mkdir(parents=True)
        _write(fresh / RECORD, live_bytes)
        _write(fresh / name, live_service)
        _write(fresh / KEPT, (json.dumps(facts, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    except OSError:
        shutil.rmtree(fresh, ignore_errors=True)
        raise
    return fresh


def write_back(kept: Kept, fresh: Path, record_path: Path) -> None:
    """After the swap: the kept record comes back byte for byte (its own file, renamed), and
    prepare_back's notes take the place of the old ones."""
    os.replace(kept.folder / RECORD, record_path)
    shutil.rmtree(kept.folder)
    os.replace(fresh, kept.folder)


def remove(record_folder: Path, server_folder: Path) -> list[str]:
    """Uninstall: the kept server folder (only with install's marker) and previous/. The lines to say."""
    said = []
    shutil.rmtree(server_folder.with_name(server_folder.name + NEW), ignore_errors=True)  # of an update cut off
    kept_server = server_of(server_folder)
    if remove_tree(kept_server):
        said.append(f"== removed {kept_server} (the kept previous version)")
    folder = folder_of(record_folder)
    if folder.exists():
        shutil.rmtree(folder)
    return said


def doctor_text(kept: Kept) -> str:
    """The product owner's doctor line."""
    since = kept.since.split(" ")[0] if kept.since else "?"
    return (f"The way back: FreeRDP {kept.record.server_version} (kit {kept.record.kit_release}), kept since "
            f"{since} ({TOOL} rollback).")


# --- what changes between two server folders (the dry run) ----------------------------------


def _digests(folder: Path) -> dict[str, str] | None:
    if not folder.is_dir():
        return None
    out = {}
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            path = Path(root) / name
            rel = path.relative_to(folder).as_posix()
            if rel == rec.MARKER:
                continue
            try:
                out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                out[rel] = "?"
    return out


# an install that would change nothing restarts nothing (the product owner's live check of
# 20261202.1, his "update fear": a no-op install dropped the clients); the product owner's words
NOTHING_TO_CHANGE = ("Nothing to change: this server is already FreeRDP {version} (kit {kit}) with the same "
                     "settings. Nothing was restarted. If you changed the server's own settings, "
                     f"{TOOL} restart makes it read them.")
# the dry run's section 6 for it (the product owner's words, installer-usb-camera-words.v1 B1)
DRY_NOTHING = "   no restart: nothing changes, so no client is disconnected"


def nothing_to_change(old) -> str:
    return NOTHING_TO_CHANGE.format(version=old.server_version, kit=old.kit_release)


def same_server(old, server, now: Path, new: Path) -> bool:
    """The install here is this very server: the same FreeRDP, kit and rdp-kit-server, and every
    file the same as the bundle's (a file that can't be read counts as changed)."""
    from rdp_kit_server import __version__

    if not old or (old.server_version, old.kit_release, old.tool_version) != (
            server.version, server.kit_release, __version__):
        return False
    return tree_changes(now, new) == ([], [], [])


def tree_changes(now: Path, new: Path) -> tuple[list[str], list[str], list[str]] | None:
    """(changed, new, gone) file names between the installed folder and the bundled one; None when
    nothing is installed there."""
    have, will = _digests(now), _digests(new) or {}
    if have is None:
        return None
    changed = sorted(k for k in have.keys() & will.keys() if have[k] != will[k])
    return changed, sorted(will.keys() - have.keys()), sorted(have.keys() - will.keys())


def tree_lines(now: Path, new: Path, shown: int = 8) -> list[str]:
    found = tree_changes(now, new)
    if found is None:
        return [f"   {now}: nothing there now; the whole server is copied there"]
    changed, added, gone = found
    lines = [f"   {now}: {len(changed)} files change, {len(added)} new, {len(gone)} gone"]
    if "?" in (_digests(now) or {}).values():  # a file this user can't read: counted as changed
        lines.append(f"   Can't read {now} without administrator rights: run `sudo {TOOL} install --dry-run` to "
                     "see this part too.")
    for word, names in (("changes", changed), ("new", added), ("gone", gone)):
        main = [n for n in names if n.startswith(("bin/", "lib/")) or "/" not in n]
        for name in main[:shown]:
            lines.append(f"     {word}: {name}")
        if len(main) > shown:
            lines.append(f"     … and {len(main) - shown} more")
    return lines


def item_key(item: dict) -> str:
    return json.dumps(item, sort_keys=True, ensure_ascii=False)


def item_diff(live: list[dict], kept: list[dict]) -> tuple[list[dict], list[dict]]:
    """(what the live record has and the kept one doesn't: the update added it; what the kept record
    has and the live one doesn't: the update took it away)."""
    live_keys = {item_key(i) for i in live}
    kept_keys = {item_key(i) for i in kept}
    return ([i for i in live if item_key(i) not in kept_keys], [i for i in kept if item_key(i) not in live_keys])


def record_lines(old: rec.Record | None, server, listen, udp: bool, chosen, record_path: Path,
                 tcp_cc: str | None = None, camera: bool | None = None, system: str = "linux",
                 free_memory: int | None = None, quic: int | None = None) -> list[str]:
    """The dry run's "Your saved choices": each that changes, old -> new (tcp_cc, camera: Linux's
    session manager only, None elsewhere; quic: Windows and macOS; system: linux, windows or macos)."""
    from rdp_kit_server import codecs
    from rdp_kit_server import listen as lis

    if not old:
        return [f"   a new record: {record_path}"]
    on = {True: "on", False: "off"}
    pairs = [("server", f"{old.server_version} (kit {old.kit_release})",
              f"{server.version} (kit {server.kit_release})"),
             ("rdp-kit-server", old.tool_version, __version__),
             ("listening on", lis.of(old).text(), listen.text()),
             ("UDP", on[old.udp], on[udp]),
             ("video", codecs.summary(codecs.of(old), system).removeprefix("Video: "),
              codecs.summary(chosen, system).removeprefix("Video: "))]
    if system == "linux" and not listen.socket:  # the session manager's --missing-address (the product owner's words)
        start = {"": "retry (the default)", "error": "refuse to start"}
        pairs.append(("a missing address at start", start[getattr(old, "missing_address", "")], start[listen.missing]))
    if tcp_cc is not None:
        from rdp_kit_server import congestion as cc

        pairs.append(("TCP congestion control", cc.name_of(cc.had(old)), cc.name_of(tcp_cc)))
    if free_memory is not None:
        from rdp_kit_server import freememory as fm

        pairs.append(("the picture's memory is given back", fm.name_of(old.free_memory_after), fm.name_of(free_memory)))
    if camera is not None:
        pairs.append(("camera", on[old.camera], on[camera]))
    if quic is not None:
        pairs.append(("QUIC", *(f"on UDP {port}" if port else "off" for port in (old.quic, quic))))
    lines = [f"   {name}: {a} -> {b}" for name, a, b in pairs if a != b]
    return lines or ["   no change"]


# the product owner, 2026-12-22: also before a real update. "comes back by itself" in place of the last
# words only once a client was seen doing that after the service's clean stop
QUIC_UNCOUNTED = ("Clients connected over QUIC can't be counted here. If someone is connected, "
                  "the session is cut off.")


class Clients(int):
    """How many clients are connected, as far as it can be told. unsure: there may be more, over QUIC, on a server
    that can't be asked. Then it is true, even at 0: such a server counts as in use."""
    unsure: bool

    def __new__(cls, count: int = 0, unsure: bool = False):
        self = super().__new__(cls, count)
        self.unsure = unsure
        return self

    def __bool__(self) -> bool:
        return int(self) > 0 or self.unsure

    def plus(self, other: int) -> Clients:
        return Clients(int(self) + int(other), self.unsure or getattr(other, "unsure", False))


CANT_TELL = "Can't tell whether clients are connected over QUIC"


def unsure_lead(count: int) -> str | None:
    """How a sentence about the connected clients begins when their number can't be told; None when it can."""
    if not getattr(count, "unsure", False):
        return None
    if not int(count):
        return CANT_TELL
    return f"At least {count} client{' is' if count == 1 else 's are'} connected, maybe more over QUIC"


def clients_now(count: int) -> str:
    """The dry run's line for the clients an update or a going back would disconnect (the product
    owner's words; one client in the singular, the live check of 20261202.1)."""
    lead = unsure_lead(count)
    if lead:
        return f"{lead}: they would be disconnected for a moment; their sessions stay."
    if count == 1:
        return "1 client is connected now: it would be disconnected for a moment; its session stays."
    return f"{count} clients are connected now: they would be disconnected for a moment; their sessions stay."


# status and restart (the owner, 2026-12-02: "could the tool provide restart and status commands? First,
# they're easy to use; second, even if the server is the same, the parameters may differ": the
# server reads settings install doesn't own, e.g. ~/.config/freerdp/shadow/shadow.conf, only at its
# start). The product owner's words (rdp-product-plan drafts/installer-status-restart-words.v1.md)
STATUS_NONE = f"rdp-kit-server hasn't installed a server here: {TOOL} install"
RESTART_NONE = "rdp-kit-server hasn't installed a server here, so there is nothing to restart."
RESTART_NO = "Not restarted; nothing was changed."
RESTART_WHY = "restart the server so it reads its settings again"
MODE_NAMES = {"sesman": "under the session manager", "user-unit": "for your own desktop",
              "service": "as a Windows service", "daemon": "as a LaunchDaemon"}


def status_lines(record, running: bool, listening: bool, clients: int, system: str,
                 extra: list[str] | None = None) -> list[str]:
    """status: the same few lines on every system (the deep checks are doctor's)."""
    from rdp_kit_server import codecs
    from rdp_kit_server import listen as lis

    where = lis.of(record)
    mode = MODE_NAMES.get(record.mode, record.mode)
    state = ("running" if listening else "running, but not listening yet") if running else "stopped"
    lines = [f"FreeRDP Shadow server {record.server_version} (kit {record.kit_release}), {mode}: {state}",
             f"listening on {where.text()}" + (" (TCP and UDP)" if record.udp else ""),
             unsure_lead(clients) or ("1 client connected" if clients == 1 else f"{clients} clients connected"),
             codecs.summary(codecs.of(record), system), *(extra or [])]
    if not running:
        lines.append(f"To start it: {TOOL} restart. To see why it stopped: {TOOL} doctor")
    return lines


def restarting_ok(count: int) -> None:
    """restart with clients connected: asked in a terminal (no: nothing changes), said once without
    one, as rollback's question."""
    from rdp_kit_server.util import say

    if not count:
        return
    lead = unsure_lead(count)
    text = (f"{lead}: restarting disconnects them for a moment; their sessions stay." if lead else
            "1 client is connected: restarting disconnects it for a moment; its session stays." if count == 1 else
            f"{count} clients are connected: restarting disconnects them for a moment; their sessions stay.")
    try:
        terminal = sys.stdin.isatty()
    except (AttributeError, ValueError):
        terminal = False
    if terminal:
        try:
            answer = input(f"{text} Restart? [Y/n] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer not in ("", "y", "yes"):
            raise Stop(RESTART_NO)
        return
    say(f"== {text}")


def removing_says(count: int) -> None:
    """uninstall with clients connected: said before the server goes."""
    from rdp_kit_server.util import say

    if count:
        lead = unsure_lead(count) or ("1 client is connected" if count == 1 else f"{count} clients are connected")
        say(f"== {lead}: uninstalling disconnects {'it' if count == 1 and not unsure_lead(count) else 'them'}.")


# rollback brings the settings back with the version, and with them where the server can be reached. It says what
# changes there before anything is stopped, and where others could reach the server then who can't now, a person
# says yes to it (2027-01-01: after `install --bind 127.0.0.1` a rollback had put the server on the network again,
# QUIC included, without a word)
WIDER = 5  # the exit code when nobody is there to be asked
WIDER_SWITCH = "--wider"
WIDER_HELP = ("go back also when the server can then be reached by more than now (another address, a port instead of "
              "a socket, UDP, QUIC): at a terminal rollback asks, without one it stops (exit code 5)")
BACK_TOO = "== Your settings from before the last change come back too:"


class Wider(Stop):
    code = WIDER


def served(record: rec.Record, argv: list[str]) -> rec.Record:
    """The record with the address, port, UDP and QUIC of the service's own start line: a unit changed by hand comes
    back as it was, whatever its record says. No address in it: every one, as the server takes it. No line, or one
    that can't be read: the record."""
    from rdp_kit_server import listen as lis
    from rdp_kit_server import quic as qc
    from rdp_kit_server import settings

    if not argv:
        return record
    start = settings.parse(argv)
    try:
        where = lis.Listen(socket=start.socket) if start.socket else lis.Listen(
            lis.check_bind(start.bind or "0.0.0.0"), int(start.port or 3389))
    except ValueError:  # lis.ListenError is one
        return record
    out = replace_fields(record, udp=start.udp, quic=qc.port_of("ExecStart=" + " ".join(argv)))
    lis.store(out, where)
    return out


def reach_changes(live: rec.Record, kept: rec.Record) -> list[str]:
    """The address, port, UDP, QUIC and web gateway a rollback changes, each "from … to …"; [] when they stay."""
    from rdp_kit_server import listen as lis
    from rdp_kit_server import webgateway as gw

    was, now = lis.of(live), lis.of(kept)
    on = {True: "on", False: "off"}
    pairs = [("address", *(f"the socket {at.socket}" if at.socket else at.addresses() for at in (was, now))),
             ("port", *("none" if at.socket else str(at.port) for at in (was, now))),
             ("UDP", on[live.udp], on[kept.udp]),
             ("QUIC", *(f"on (UDP {r.quic})" if r.quic else "off" for r in (live, kept))),
             ("web gateway", *(f"on (port {gw.PORT}, for the users of this computer)" if gw.present(r) else "off"
                               for r in (live, kept)))]
    return [f"   {name}: from {a} to {b}" for name, a, b in pairs if a != b]


def reached_by_more(live: rec.Record, kept: rec.Record) -> bool:
    """The kept settings let somebody reach the server who can't now: a further address other computers reach, a
    port instead of the socket, UDP or QUIC on. 0.0.0.0 has every IPv4 address in it, :: every IPv6 one."""
    from rdp_kit_server import listen as lis

    was, now = lis.of(live), lis.of(kept)
    if (kept.udp and not live.udp) or (kept.quic and not live.quic) or (was.socket and not now.socket):
        return True
    have = {*was.reachable()}
    return any(a not in have and ("::" if ":" in a else "0.0.0.0") not in have for a in now.reachable())


def reach_text(record: rec.Record) -> str:
    """`192.0.2.10:3388`, `192.0.2.10:3388 (with UDP and QUIC)`."""
    from rdp_kit_server import listen as lis

    more = [name for name, on in (("UDP", record.udp), ("QUIC", record.quic)) if on]
    return lis.of(record).text() + (f" (with {' and '.join(more)})" if more else "")


def settings_back_ok(live: rec.Record, kept: rec.Record, agreed: bool) -> bool:
    """rollback, before any password is asked and before anything is stopped: says what changes, and asks where the
    server would be reached by more than now (no by default). agreed: --wider was typed. -> whether it would be."""
    from rdp_kit_server.util import say

    changes = reach_changes(live, kept)
    if changes:
        say(BACK_TOO)
        for line in changes:
            say(line)
    if not reached_by_more(live, kept):
        return False
    if agreed:
        return True
    new, old = reach_text(kept), reach_text(live)
    try:
        terminal = sys.stdin.isatty()
    except (AttributeError, ValueError):
        terminal = False
    if not terminal:
        raise Wider(f"The server will listen on {new} again; now it listens on {old}. There is no terminal here to "
                    f"ask at. To go back all the same: {TOOL} rollback {WIDER_SWITCH}\n{NOTHING}")
    try:
        answer = input(f"The server will listen on {new} again; now it listens on {old}. Go back all the same? "
                       "[y/N] ").strip().lower()
    except EOFError:
        answer = ""
    if answer not in ("y", "yes"):
        raise Stop(f"{SAID_NO}\n{NOTHING}")
    return True


def back_choices(live: rec.Record, kept: rec.Record, since: str) -> list[str]:
    """rollback --dry-run, "Your saved choices": the same lines, and that it asks."""
    lines = [f"   the ones saved on {since} come back", *reach_changes(live, kept)]
    if reached_by_more(live, kept):
        lines.append("   The server could then be reached by more than now: rollback asks first (without a terminal: "
                     f"{TOOL} rollback {WIDER_SWITCH}).")
    return lines


def going_back_ok(count: int) -> None:
    """rollback with clients connected: asked in a terminal (no: nothing changes), said once
    without one (the product owner's words, B1)."""
    from rdp_kit_server.util import say

    if not count:
        return
    lead = unsure_lead(count)
    try:
        terminal = sys.stdin.isatty()
    except (AttributeError, ValueError):
        terminal = False
    if terminal:
        try:
            answer = input((f"{lead}: going back disconnects them for a moment; their sessions stay." if lead else
                            "1 client is connected: going back disconnects it for a moment; its session stays."
                            if count == 1 else
                            f"{count} clients are connected: going back disconnects them for a moment; their "
                            "sessions stay.") + " Go back? [Y/n] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer not in ("", "y", "yes"):
            raise Stop(f"{SAID_NO}\n{NOTHING}")
        return
    say(f"== {lead}: they will be disconnected for a moment; their sessions stay." if lead else
        "== 1 client is connected: it will be disconnected for a moment; its session stays." if count == 1 else
        f"== {count} clients are connected: they will be disconnected for a moment; their sessions stay.")
