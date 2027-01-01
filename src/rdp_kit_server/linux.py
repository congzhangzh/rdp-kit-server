"""Linux: the kit's systemd units, as its README and the site's "Get a server" lines do it.

- sesman (the default, the site's): the session manager as a system unit, root's,
  the server in /opt/freerdp-host; every user reaches their own GNOME session.
- user-unit (--user-unit, no root): the shadow server in your own desktop session,
  the server in ~/.local/opt/freerdp-host. Works with X11 desktops too (Xfce, MATE).
Both listen on 127.0.0.1:3388 by default (one or the other): --bind/--port choose another
address and port; the session manager can listen on a Unix socket instead (--socket, who may
connect: root and the group freerdp-sesman).
"""

from __future__ import annotations

import getpass
import grp
import json
import os
import posixpath
import pwd
import re
import shutil
import signal
import socket
import stat
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from rdp_kit_server import TOOL, bundle, certpair, codecs, drive, goback, libraries, previous, settings
from rdp_kit_server import camera as cam
from rdp_kit_server import congestion as cc
from rdp_kit_server import firewall as fw
from rdp_kit_server import freememory as fm
from rdp_kit_server import listen as lis
from rdp_kit_server import prestart as pre
from rdp_kit_server import quic as qc
from rdp_kit_server import record as rec
from rdp_kit_server import usb as usbhost
from rdp_kit_server import webgateway as gw
from rdp_kit_server import webtransport as wt
from rdp_kit_server.bundle import Server, manifest_version
from rdp_kit_server.checks import FIX, INFO, OFF, OK, WARN, Check
from rdp_kit_server.previous import BACK_FIRST, DRY_FIRST, DRY_LAST, DRY_NOW, UNTOUCHED
from rdp_kit_server.util import (
    NEW,
    Stop,
    copy_beside,
    listens,
    put_in_place,
    remove_tree,
    run,
    say,
    wait_listens,
    which,
    write_whole,
)

SESMAN = "freerdp-shadow-sesman.service"
USER_UNIT = "freerdp-shadow.service"
OPT = Path("/opt/freerdp-host")
SYSTEM_UNITS = Path("/etc/systemd/system")
# the unit's StateDirectory= (kits after 20261222.1): systemd makes it, root's alone, for the key of the session
# manager's QUIC resets, and never removes it
SESMAN_STATE = Path("/var/lib/freerdp-shadow-sesman")
HEADLESS = "freerdp-headless"
# the first GPU's render node: the VA-API video encoders (AV1, HEVC 4:2:0) open it, so a user whose
# server encodes there must be able to (its group: render on most systems)
RENDER_NODE = Path("/dev/dri/renderD128")
SESMAN_RUN = Path("/run/freerdp-sesman")
SITE_REMOVE = {
    "sesman": "sudo systemctl disable --now freerdp-shadow-sesman.service; "
              "sudo rm /etc/systemd/system/freerdp-shadow-sesman.service; sudo rm -r /opt/freerdp-host",
    "user-unit": "systemctl --user disable --now freerdp-shadow.service; "
                 "rm ~/.config/systemd/user/freerdp-shadow.service; rm -r ~/.local/opt/freerdp-host",
}


def user_opt() -> Path:
    return Path.home() / ".local" / "opt" / "freerdp-host"


def web_config_dirs(sesman: bool) -> list[Path]:
    """Where shadow servers keep FreeRDP's settings (its WebTransport certificates in
    freerdp/shadow/webtransport): this user's; behind the session manager each user's own too (the
    doctor reads what it may)."""
    dirs = [Path(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))]
    if sesman:
        for user in pwd.getpwall():
            if 1000 <= user.pw_uid < 60000 and user.pw_dir not in ("", "/"):
                d = Path(user.pw_dir) / ".config"
                if d not in dirs:
                    dirs.append(d)
    return dirs


# what each user's shadow server makes in <home>/.config/freerdp/shadow behind the session manager (it runs as
# that user): in shadow/, what the installer's own folder loses too (record.SERVER_MADE: its TLS certificate, the
# encoders' floor), and in shadow/webtransport its WebTransport certificates (wtcerts.c: wt-<time>.pem, hashes.json,
# and a .<name>.<pid>.tmp only while one is written)
WT_SERVER_MADE = re.compile(r"^(wt-\d+\.pem|hashes\.json|\.(wt-\d+\.pem|hashes\.json)\.\d+\.tmp)$")


def _open_dir(name: str | Path, dir_fd: int | None = None) -> int | None:
    """A folder opened without following a link (None when it is not a plain folder)."""
    try:
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError:
        return None


def _unlink_file(name: str, dir_fd: int) -> bool:
    """name in dir_fd removed when it is a plain file (never a link); True when removed."""
    try:
        if not stat.S_ISREG(os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode):
            return False
        os.unlink(name, dir_fd=dir_fd)
        return True
    except OSError:
        return False


def _rmdir_if_empty(name: str, dir_fd: int) -> bool:
    try:
        os.rmdir(name, dir_fd=dir_fd)
        return True
    except OSError:
        return False


def sweep_user_stores(config_dirs: list[Path]) -> list[str]:
    """A full uninstall of the session manager (root): each user's server-made WebTransport certificates and TLS
    certificate (the product owner, 2026-12-06). Only a store recognised by its hashes.json; only the files the server
    names (record.SERVER_MADE, WT_SERVER_MADE), plain files, never through a link (each user owns these folders: from
    .config down nothing is followed); a folder goes only when empty, up to freerdp/ (never .config). The lines say
    each path removed or kept, per user. Update and rollback never call it."""
    out: list[str] = []
    for config in config_dirs:
        fds: list[int] = []
        try:
            for name, parent in ((config, None), ("freerdp", 0), ("shadow", 1), ("webtransport", 2)):
                fd = _open_dir(name, fds[parent] if parent is not None else None)
                if fd is None:
                    break
                fds.append(fd)
            if len(fds) < 4:
                continue
            cfg, freerdp, shadow, wt = fds
            names = os.listdir(wt)
            if "hashes.json" not in names:
                continue  # not a server's store
            store = config / "freerdp" / "shadow" / "webtransport"
            removed = [n for n in sorted(names) if WT_SERVER_MADE.match(n) and _unlink_file(n, wt)]
            kept = sorted(set(os.listdir(wt)))
            gone = _rmdir_if_empty("webtransport", shadow)
            out.append(f"== removed {store} ({len(removed)} files: the server's WebTransport certificates)" if gone else
                       f"   kept {store}: {', '.join(kept)} (not the server's); its certificates removed")
            for name in rec.SERVER_MADE:
                if _unlink_file(name, shadow):
                    out.append(f"== removed {config / 'freerdp' / 'shadow' / name} (made by the server)")
            if _rmdir_if_empty("shadow", freerdp):
                out.append(f"== removed {config / 'freerdp' / 'shadow'} (empty)")
                if _rmdir_if_empty("freerdp", cfg):
                    out.append(f"== removed {config / 'freerdp'} (empty)")
        finally:
            for fd in fds:
                os.close(fd)
    return out


def sweep_sesman_state() -> list[str]:
    """The session manager's own folder in /var/lib. No record names it (systemd made it, maybe for a unit that an
    older rdp-kit-server installed), so it is looked for by its name; a link there is not systemd's."""
    if SESMAN_STATE.is_symlink() or not SESMAN_STATE.is_dir():
        return []
    try:
        shutil.rmtree(SESMAN_STATE)
    except OSError as e:
        return [f"   could not remove {SESMAN_STATE}: {e}"]
    return [f"== removed {SESMAN_STATE} (the session manager's QUIC key)"]


def sweep_stores(record: rec.Record) -> list[str]:
    """uninstall's last step (cli.py), once the unit is stopped and gone: in session manager mode, its own folder in
    /var/lib and every user's stores (web_config_dirs: the list doctor shows); nothing for a user unit (its own state
    item takes its folder). Update and rollback never call it."""
    return [*sweep_sesman_state(), *sweep_user_stores(web_config_dirs(True))] if record.mode == "sesman" else []


def user_units() -> Path:
    config = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(config) / "systemd" / "user"


CAMERA = "camera"  # the record of --enable-camera's system part for a user-unit install (root's)
FIREWALL = "firewall"  # the same for its --open-firewall
USB = "usb"  # the same for its --enable-usb


def record_dir(mode: str) -> Path:
    if mode in (CAMERA, FIREWALL, USB):
        return rec.system_dir() / mode
    return rec.system_dir() if mode == "sesman" else rec.user_dir()


def needs_admin(mode: str) -> bool:
    return mode in ("sesman", CAMERA, FIREWALL, USB)


def _session_check(word: str | None, desktop: str, me: str) -> Check:
    """doctor: can this user connect now (the product owner's words, 2026-12-22)? The session manager shares the
    desktop that runs, and starts one only for the group of --mode headless."""
    from rdp_kit_server import desktop as choice
    from rdp_kit_server import prestart

    x11 = os.environ.get("XDG_SESSION_TYPE", "").lower() == "x11"
    if word and (word == "gnome" or not x11):
        return Check("session", OK, f"{choice.NAMES[word]} session: the session manager hands you yours")
    if desktop:
        return Check("session", INFO, "the session manager shares GNOME, KDE Plasma and sway on Wayland "
                     f"(this desktop: {desktop}{' on X11' if word else ''})",
                     f"share this desktop: {TOOL} uninstall, then {TOOL} install --mode user-unit")
    if prestart.desktop_runs(os.getuid()):  # over SSH the desktop's variables aren't here
        return Check("session", OK, "your desktop is running: the session manager hands you yours")
    if me and me in _group_members(HEADLESS):
        return Check("session", OK, f"{me} is in {HEADLESS}: the server starts a desktop for you when you have none")
    return Check("session", INFO, "no desktop of yours is running, so you can't connect now",
                 f"log in on this computer, or let the server start a desktop for you: {TOOL} install --mode headless")


def why_admin(mode: str, port: int, headless_user: str | None) -> list[str]:
    why = [f"copy the server to {OPT}", f"add the system unit {SESMAN}"]
    if headless_user:
        why.append(f"let {headless_user} have a desktop started when not logged in here (the group {HEADLESS})")
    return why + ["keep a record of what it added (so uninstall removes exactly that)"]

SESMAN_LISTEN = re.compile(r"--bind \S+ --port \d+(?: --missing-address \S+)?")
CLI_LISTEN = re.compile(r"/bind-address:\S+ /port:\d+")
# RDP's UDP transport (MS-RDPEMT), opt-in (the release manager, 2026-11-30). The user unit's
# shadow server offers it with /multitransport and binds UDP on the address and port each
# client's TCP connection came in on, so it follows --bind/--port by itself. The session
# manager (the owner, 2026-11-30) takes --udp: it owns UDP on its own --bind/--port and relays
# each tunnel to the user's shadow server, which it starts with /multitransport itself.
UDP = "/multitransport"
SESMAN_UDP = "--udp"
# the option in an ExecStart= line, in any form a kit's unit could have it (+multitransport,
# -multitransport, /multitransport:off); the last one is what the server goes by
UDP_OPTION = re.compile(r"[ \t]([/+-])multitransport(?::(\S*))?(?=\s|$)")
# the session manager's own option, before its "--" (what follows is the shadow server's)
SESMAN_UDP_OPTION = re.compile(r"[ \t]--udp(?=\s|$)")
SESMAN_BINARY = re.compile(r"\S*freerdp-shadow-sesman(?=\s|$)")
UDP_SOCKET = ("--enable-udp needs a network address, and a socket (--socket) has none: use --bind <address> "
              "instead")
UDP_MISSING = ("this host build has no UDP (FreeRDP built without WITH_RDPEUDP_SERVER); install a newer "
               "kit host (a newer rdp-kit-server carries it), or leave --enable-udp out")
UDP_MISSING_SESMAN = ("this host's session manager has no UDP relay (its --help has no --udp); install a "
                      "newer kit host (a newer rdp-kit-server carries it), or leave --enable-udp out")


def with_listen(text: str, listen: lis.Listen) -> str:
    """The kit's unit with the listener install was asked for: the session manager's
    --bind/--port (or --socket and its group), the user unit's /bind-address and /port."""
    sesman = "freerdp-shadow-sesman" in text
    pattern = SESMAN_LISTEN if sesman else CLI_LISTEN
    # only the ExecStart= line: the unit's comments may quote the same options (the kit's do)
    lines = text.split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith("ExecStart=")]
    if len(starts) != 1 or len(pattern.findall(lines[starts[0]])) != 1:
        raise Stop("the kit's unit does not say where it listens the way rdp-kit-server knows "
                   f"(one ExecStart= with {pattern.pattern}): this rdp-kit-server does not fit its server")

    def on_exec(new: str) -> str:
        lines[starts[0]] = pattern.sub(new, lines[starts[0]])
        return "\n".join(lines)

    if listen.socket:
        if not sesman:
            raise Stop("--socket is for the session manager")
        text = on_exec(f"--socket {listen.socket} --socket-group {lis.SOCKET_GROUP}")
        if posixpath.dirname(listen.socket) == lis.SOCKET_DIR and not re.search(
                r"^RuntimeDirectory=", text, re.M):
            # systemd makes /run/freerdp-sesman (0755: users pass through it to the socket)
            # and removes it, the socket with it, when the unit stops; the session manager
            # does not make the folder
            text = text.replace("[Service]\n", "[Service]\nRuntimeDirectory=freerdp-sesman\n", 1)
        return text
    if listen.missing and not sesman:
        raise Stop(lis.MISSING_NOT_HERE)
    missing = f" --missing-address {listen.missing}" if listen.missing else ""
    return on_exec(f"--bind {listen.server_list()} --port {listen.port}{missing}" if sesman
                   else f"/bind-address:{listen.server_list()} /port:{listen.port}")


def _sesman_options(line: str) -> tuple[str, str]:
    """A session manager ExecStart= line cut where its own options end: (its part, the rest
    from " -- " on, the shadow server's options)."""
    head, sep, tail = line.partition(" -- ")
    return head, sep + tail


def with_udp(text: str, udp: bool) -> str:
    """The kit's unit with RDP's UDP transport offered or not (any form of the option taken out
    first): the session manager's --udp just after its path, the user unit's /multitransport
    just after where it listens."""
    lines = text.split("\n")
    # with_listen ran first: one ExecStart= line, with one listener in it
    start = next(i for i, line in enumerate(lines) if line.startswith("ExecStart="))
    if "freerdp-shadow-sesman" in text:
        head, rest = _sesman_options(lines[start])
        head = SESMAN_UDP_OPTION.sub("", head)
        if udp:
            if re.search(r"[ \t]--socket[ \t]", head):
                raise Stop(UDP_SOCKET)
            head = SESMAN_BINARY.sub(lambda m: f"{m[0]} {SESMAN_UDP}", head, count=1)
        lines[start] = head + rest
        return "\n".join(lines)
    line = UDP_OPTION.sub("", lines[start])
    if udp:
        line = CLI_LISTEN.sub(lambda m: f"{m[0]} {UDP}", line, count=1)
    lines[start] = line
    return "\n".join(lines)


def with_usb(text: str, allow: list[str], polkit: bool = False) -> str:
    """The unit with FREERDP_SHADOW_USB=on and its list in [Service] (usbhost.env_lines), or with
    neither: any earlier form taken out first. The session manager passes them on to each user's
    server; the user unit's server reads them itself. polkit: the session manager knows
    --usb-polkit-rule (sesman_has_usb_polkit): it gets the rule's path and its fix (usbhost.sesman_options)."""
    lines = [line for line in text.split("\n")
             if not line.startswith(("Environment=FREERDP_SHADOW_USB=", "Environment=FREERDP_SHADOW_USB_ALLOW="))]
    starts = [i for i, line in enumerate(lines) if line.startswith("ExecStart=")]
    if starts and "freerdp-shadow-sesman" in lines[starts[0]]:
        head, rest = _sesman_options(lines[starts[0]])
        head = usbhost.SESMAN_OPTIONS.sub("", head)
        if polkit and allow:
            head = SESMAN_BINARY.sub(lambda m: m[0] + usbhost.sesman_options(allow), head, count=1)
        lines[starts[0]] = head + rest
    add = usbhost.env_lines(allow)
    if add:
        at = next(i for i, line in enumerate(lines) if line.strip() == "[Service]") + 1
        lines[at:at] = add
    return "\n".join(lines)


STATS_ON = "Environment=FREERDP_SHADOW_STATS_IPC=on"


def with_stats(text: str, quic: int) -> str:
    """The unit with the shadow server's statistics socket on when it takes QUIC (FreeRDP's own default is off):
    only there a client over QUIC is named (stats_clients). The session manager passes it on to each user's server."""
    lines = [line for line in text.split("\n") if line != STATS_ON]
    if quic:
        lines.insert(next(i for i, line in enumerate(lines) if line.strip() == "[Service]") + 1, STATS_ON)
    return "\n".join(lines)


def with_video(text: str, video: codecs.Video) -> str:
    """The unit with this choice of codecs on its ExecStart= line: the kit's own codec options
    (/gfx-av1 /gfx-av2) taken out and the choice's put in their place (codecs.args)."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("ExecStart="))
    lines[start] = codecs.replace_in(lines[start], video, "linux")
    return "\n".join(lines)


def pinning_dropins(units: Path, unit: str) -> list[Path]:
    """The drop-ins beside the unit (<unit>.d/*.conf, the only names systemd reads there) that set
    ExecStart= themselves: they replace the unit's command line, so what install writes there
    (the listener, UDP, the codecs) has no effect. Not ours: install never moves or changes
    them (the release manager, 2026-12-01: a product that moves the admin's files is a
    surprise); it and doctor say so, with the command to retire one."""
    found = []
    for path in sorted((units / f"{unit}.d").glob("*.conf")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if re.search(r"^[ \t]*ExecStart[ \t]*=", text, re.M):
            found.append(path)
    return found


def pinning_text(path: Path) -> str:
    return (f"{path} sets ExecStart= itself: it pins the server's arguments, so install's "
            "--enable-/--disable- switches, --bind and --port have no effect")


def retire_command(path: Path, unit: str, system: bool) -> str:
    """The exact command to retire a pinning drop-in: renamed beside itself, never deleted."""
    sudo, ctl = ("sudo ", "sudo systemctl") if system else ("", "systemctl --user")
    return (f"{sudo}mv '{path}' '{path}.retired-'$(date +%Y%m%d-%H%M) && {ctl} daemon-reload && "
            f"{ctl} restart {unit.removesuffix('.service')}")


DISABLED = ".disabled-by-rdp-kit-server"


def asks() -> bool:
    """A person answers: install's input is a terminal (sudo keeps it; a script, CI or a pipe
    don't have one)."""
    try:
        import sys
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def _may_move(path: Path) -> bool:
    try:
        answer = input(f"Move it aside to {_aside(path)}? [Y/n] ").strip().lower()
    except EOFError:
        answer = "n"
    return answer in ("", "y", "yes")


def _asks_to_move() -> bool:
    """`update` never moves a drop-in, so it asks nothing: every setting stays as it is, the address in that
    file too, which may be the one way to this computer for the person who types."""
    return asks() and not goback.asked


def settle_pinning(p: Plan) -> set[Path]:
    """The other drop-ins that set ExecStart=: in a terminal, install asks to move each aside (the release
    manager, 2026-12-01), before it stops the server: a question may stay without an answer. Returns the
    ones agreed to: moved later, recorded, and uninstall puts them back. Never moved without asking."""
    agreed = set()
    for path in [d for d in p.dropins if d not in {one[0] for one in p.doomed}] if _asks_to_move() else []:
        say(f"A drop-in {path} pins the server's arguments, so the switches would do nothing.")
        if _may_move(path):
            agreed.add(path)
    return agreed


def _aside(path: Path) -> Path:
    aside = path.with_name(path.name + DISABLED)
    if aside.exists():  # an earlier move, then a new pin: nothing is overwritten
        aside = path.with_name(f"{path.name}{DISABLED}-{time.strftime('%Y%m%d-%H%M%S')}")
    return aside


def _move_aside(record: rec.Record, path: Path) -> None:
    aside = _aside(path)
    path.rename(aside)
    record.add("dropin-moved", path=str(path), aside=str(aside))
    say(f"== moved aside {path} (uninstall puts it back)")


# --- must-fix A: a kept pinning drop-in that would start a program the update removes ---------
# (the product owner's dry run on his host, 2026-12-02; the owner's must-fix: a lockout after an
# update he expects to be safe). Decided at the plan, before anything changes.

def dropin_line(path: Path) -> str:
    """The command line a drop-in starts: its last non-empty ExecStart= (an empty one resets the
    list; a line ending in a backslash goes on), "" when it can't be read or has none."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    line = ""
    for m in re.finditer(r"^[ \t]*ExecStart[ \t]*=(.*)$", re.sub(r"\\\n", " ", text), re.M):
        if m[1].strip():
            line = m[1].strip()
    return line


def dropin_program(path: Path) -> str | None:
    """The program a pinning drop-in starts (systemd's prefixes @ - : + ! taken off), or None
    when no path names it (a bare name systemd looks up, a %-specifier): then today's way."""
    import shlex

    line = dropin_line(path).lstrip("@-:+!")
    try:
        words = shlex.split(line)
    except ValueError:
        words = line.split()
    if not words or not words[0].startswith("/") or "%" in words[0]:
        return None
    return posixpath.normpath(words[0])


def program_after(program: str, opt: Path, new_tree: Path, keeps_previous: bool) -> tuple[bool, bool]:
    """(will it be there after this install, is it in a folder this install replaces). In the
    server's folder: only if the new server has it too. In the kept version's folder: an update
    that keeps a version puts the server that is there now in its place. Anywhere else: install
    doesn't touch it, so as it is now."""
    where = Path(program)
    if where.is_relative_to(opt):
        return (new_tree / where.relative_to(opt)).exists(), True
    kept = previous.server_of(opt)
    if keeps_previous and where.is_relative_to(kept):
        return (opt / where.relative_to(kept)).exists(), True
    return where.exists(), False


def doomed_dropins(dropins: list[Path], opt: Path, new_tree: Path,
                   keeps_previous: bool) -> list[tuple[Path, str, bool]]:
    """The pinning drop-ins whose program won't be there after this install: (the drop-in, its
    program, whether this install is what removes it). The unit could not start with them."""
    doomed = []
    for path in dropins:
        program = dropin_program(path)
        if program is None:
            continue
        there, ours = program_after(program, opt, new_tree, keeps_previous)
        if not there:
            doomed.append((path, program, ours))
    return doomed


def doomed_text(path: Path, program: str, ours: bool) -> str:
    return f"{path} starts {program}, which " + ("this update removes" if ours else "isn't there")


def _pinned(path: Path) -> tuple[str, str]:
    """The addresses and the port in a drop-in's command line, "" for what it doesn't name."""
    line = dropin_line(path)
    if " -- " in line:  # the session manager's own options come before its "--"
        line = line.partition(" -- ")[0]
    bind = re.search(r"(?:[ \t]--bind[ \t]+|/bind-address:)(\S+)", line)
    port = re.search(r"(?:[ \t]--port[ \t]+|/port:)(\d+)", line)
    return bind[1] if bind else "", port[1] if port else ""


def pinned_listener(path: Path) -> str:
    """install's switches for the addresses (and port) a drop-in pinned, "" when it pinned none:
    retiring it drops them, install --bind keeps them."""
    bind, port = _pinned(path)
    return (f" --bind {bind}" + (f" --port {port}" if port else "")) if bind else ""


def listens_at(where: lis.Listen, mode: str) -> lis.Listen:
    """Where the server listens now: a drop-in that sets ExecStart= may name another place than the record."""
    pins = pinning_dropins(SYSTEM_UNITS, SESMAN) if mode == "sesman" else pinning_dropins(user_units(), USER_UNIT)
    bind, port = _pinned(pins[-1]) if pins else ("", "")  # systemd reads them by name: the last one counts
    try:
        return lis.Listen(lis.check_bind(bind or where.bind), int(port or where.port)) if bind or port else where
    except lis.ListenError:
        return where


def refusal(path: Path, program: str, ours: bool, unit: str, system: bool) -> str:
    """install's refusal, before it changes anything: the drop-in, its program, the way out."""
    return (f"{doomed_text(path, program, ours)}, so the server could not start after this install. "
            f"Nothing has been changed. Retire it by hand, when no one is connected: "
            f"{retire_command(path, unit, system)}; then: {TOOL} install{pinned_listener(path)}")


def settle_doomed(p: Plan) -> set[Path]:
    """Before apply changes anything: each drop-in whose program won't be there afterwards is
    moved aside on a person's yes (asked in a terminal; the default is yes); otherwise (no
    terminal: a script, CI, sudo without one; `update`; or "n") the install is refused. Returns the drop-ins
    agreed to: moved later, where install moves drop-ins, so uninstall puts them back."""
    agreed = set()
    for path, program, ours in p.doomed:
        if _asks_to_move():
            say(f"A drop-in {doomed_text(path, program, ours)}: the server could not start with it.")
            if _may_move(path):
                agreed.add(path)
                continue
        raise Stop(refusal(path, program, ours, p.unit, p.scope == "system"))
    return agreed


KIT_MANIFEST = "FreeRDP's shadow server"


def hand_install(opt: Path, unit_file: Path, mode: str) -> list[Path] | None:
    """An install by hand from the kit where rdp-kit-server has no record: the paths to replace,
    or None when there is none. Replaced only when it is recognisably the kit's (its MANIFEST, or
    the kit's unit naming the kit's server) and no client is connected to it; anything else is
    refused with the commands to remove it, as before (the release manager, 2026-12-01)."""
    there = [p for p in (opt, unit_file) if p.exists() or p.is_symlink()]
    if not there:
        return None
    try:
        manifest = (opt / "MANIFEST").read_text(encoding="utf-8", errors="replace")
    except OSError:
        manifest = ""
    try:
        text = unit_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    kits = manifest.startswith(KIT_MANIFEST) or (not opt.exists() and "freerdp-shadow" in text
                                                  and str(opt) in text)
    if not kits:
        raise Stop(f"{there[0]} is there, but rdp-kit-server did not install it, and it isn't the kit's own "
                   f"server. Remove that one first: {SITE_REMOVE[mode]}")
    where = connected_to(text)
    if where:
        raise Stop(f"the kit's own server, installed here by hand, has a client connected on {where}: "
                   "disconnect, then run install again (it replaces that server then)")
    return there


def connected_to(unit_text: str) -> str | None:
    """Where a server of this unit has a client now (its socket or its TCP port), or None."""
    line = next((x for x in unit_text.split("\n") if x.startswith("ExecStart=")), "")
    sock = re.search(r"[ \t]--socket[ \t]+(\S+)", line)
    if sock:
        return sock[1] if unix_connected(sock[1]) else None
    port = re.search(r"(?:--port[ \t]+|/port:)(\d+)", line)
    number = port[1] if port else "3388"
    out = run(["ss", "-Htn", "state", "established", f"( sport = :{number} )"], check=False, quiet=True)
    if out.returncode == 0 and out.stdout.strip():
        return f"port {number}"
    return f"UDP port {number} (QUIC)" if int(quic_connected(lis.Listen(port=int(number)))) else None


def connected_count(listen: lis.Listen) -> previous.Clients:
    """How many clients are connected to this listener now: its socket's connected ends or the
    established TCP connections on its port, and those over QUIC, which neither shows."""
    if listen.socket:
        return quic_connected(listen).plus(unix_connected(listen.socket))
    out = run(["ss", "-Htn", "state", "established", f"( sport = :{listen.port} )"], check=False, quiet=True)
    tcp = len([line for line in out.stdout.splitlines() if line.strip()]) if out.returncode == 0 else 0
    return quic_connected(listen).plus(tcp)


def keeps_clients(unit_text: str) -> bool:
    """The session manager's unit keeps its relays through a restart: KillMode=process (a kit unit
    may set it; then stopping it ends only the session manager itself, not the clients' relays)."""
    found = re.findall(r"(?m)^[ \t]*KillMode[ \t]*=[ \t]*(\S+)", unit_text)
    return bool(found) and found[-1] == "process"


def disconnect_ok(listen: lis.Listen) -> None:
    """An update stops the server, and with the session manager that kills the relay of every
    connected client (one child per client in the unit's cgroup, sesman.c:1742; systemd's
    KillMode=control-group): their sessions stay and they can reconnect. Said before anything is
    stopped; asked in a terminal (no: nothing changes), said once without one (the product
    owner's words, 2026-12-01)."""
    count = connected_count(listen)
    if not count:
        return
    many = count > 1
    lead = previous.unsure_lead(count)
    text = (f"{lead}: updating disconnects them for a moment (their sessions stay)." if lead else
            f"{count} client{'s' if many else ''} connected: updating disconnects {'them' if many else 'it'} for "
            f"a moment ({'their sessions stay' if many else 'its session stays'}).")
    if asks():
        try:
            answer = input(f"{text} Go on? [Y/n] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer not in ("", "y", "yes"):
            raise Stop("not updated: nothing changed. Run install again when they're done.")
        return
    say(f"== {text}")


def take_over(there: list[Path], unit: str, scope: str) -> None:
    """Stop the kit's hand install and rename what it put here aside (never deleted): systemd
    reads neither name. Not recorded: uninstall doesn't bring a hand install back."""
    run([*_systemd(scope), "disable", "--now", unit], check=False, quiet=True)
    if unit == SESMAN:
        _stop_sesman_children(False)  # its users' shadow servers ran the program that moves now
    stamp = time.strftime("%Y%m%d-%H%M%S")
    moved = []
    for path in there:
        aside = path.with_name(f"{path.name}.replaced-{stamp}")
        path.rename(aside)
        moved.append(f"{path} -> {aside.name}")
    run([*_systemd(scope), "daemon-reload"], check=False, quiet=True)
    say(f"== replaced the kit's own install by hand (kept, renamed: {'; '.join(moved)})")


def retire_hint(path: Path, unit: str, system: bool) -> str:
    """doctor's fix for a pinning drop-in: install first (it asks; like any update it restarts the
    server, which disconnects connected clients for a moment), the manual way only when no one is
    connected (the product owner's words, 2026-12-01)."""
    server = "the session manager" if system else "your server"
    return (f"{TOOL} install (it asks before moving it aside; like any update it restarts {server}, which "
            "disconnects connected clients for a moment: they can reconnect)\n"
            f"           or by hand, when no one is connected: {retire_command(path, unit, system)}")


def offers_udp(text: str) -> bool:
    """The unit's ExecStart= offers UDP (the unit on disk is what the server runs with): the
    session manager's --udp (before its "--"), or the user unit's last /multitransport,
    +multitransport or /multitransport:on, with no -multitransport or :off after it."""
    for line in text.split("\n"):
        if not line.startswith("ExecStart="):
            continue
        if SESMAN_BINARY.search(_sesman_options(line)[0]):
            return bool(SESMAN_UDP_OPTION.search(_sesman_options(line)[0]))
        found = UDP_OPTION.findall(line)
        if found:
            sign, value = found[-1]
            return sign != "-" and value.lower() in ("", "on", "true", "1")
    return False


def shadow_has_udp(server: Path) -> bool:
    """The shadow server the bundle carries knows /multitransport: only a FreeRDP built with
    WITH_RDPEUDP_SERVER has it (it lists it in its /help)."""
    out = run([str(server / "bin" / "freerdp-shadow-cli"), "/help"], check=False, quiet=True,
              timeout=20)
    return "multitransport" in out.stdout + out.stderr


def sesman_has_tcp_congestion(server: Path) -> bool:
    """The session manager the bundle carries knows --tcp-congestion (FreeRDP next90)."""
    out = run([str(server / "bin" / "freerdp-shadow-sesman"), "--help"], check=False, quiet=True,
              timeout=20)
    return "--tcp-congestion" in out.stdout + out.stderr


def sesman_has_free_memory(server: Path) -> bool:
    """The session manager the bundle carries knows --free-memory-after."""
    out = run([str(server / "bin" / "freerdp-shadow-sesman"), "--help"], check=False, quiet=True,
              timeout=20)
    return "--free-memory-after" in out.stdout + out.stderr


def sesman_has_usb_polkit(server: Path) -> bool:
    """The session manager the bundle carries tells a client when its disk will ask for a password,
    and takes the rule's path to name the fix (--usb-polkit-rule, FreeRDP 20261207.x)."""
    out = run([str(server / "bin" / "freerdp-shadow-sesman"), "--help"], check=False, quiet=True,
              timeout=20)
    return usbhost.SESMAN_RULE_OPTION in out.stdout + out.stderr


def sesman_has_udp(server: Path) -> bool:
    """The session manager the bundle carries relays UDP: its --help lists --udp (on stderr)."""
    out = run([str(server / "bin" / "freerdp-shadow-sesman"), "--help"], check=False, quiet=True,
              timeout=20)
    return re.search(r"(?<!\S)--udp(?!\S)", out.stdout + out.stderr) is not None


def sesman_has_door(server: Path) -> bool:
    """The session manager the bundle carries starts a desktop for a QUIC connection (kit 20261227.2): it starts a
    server that waits for a login, with an option of its own, /sesman-door, that no --help lists."""
    try:
        return b"/sesman-door" in (server / "bin" / "freerdp-shadow-sesman").read_bytes()
    except OSError:
        return False


def shadow_has_web(server: Path) -> bool:
    """The bundle's shadow server takes WebTransport (webtransport.server_has): its /help."""
    shadow = run([str(server / "bin" / "freerdp-shadow-cli"), "/help"], check=False, quiet=True, timeout=20)
    return wt.server_has(shadow.stdout + shadow.stderr)


def server_has_quic(server: Path, sesman: bool) -> bool:
    """The bundle's server takes QUIC (quic.server_has): its shadow server's /help, and the session
    manager's --help when it is the one installed."""
    shadow = run([str(server / "bin" / "freerdp-shadow-cli"), "/help"], check=False, quiet=True, timeout=20)
    helped = ""
    if sesman:
        out = run([str(server / "bin" / "freerdp-shadow-sesman"), "--help"], check=False, quiet=True,
                  timeout=20)
        helped = out.stdout + out.stderr
    return qc.server_has(shadow.stdout + shadow.stderr, sesman, helped)


def sesman_has_socket(server: Path) -> bool:
    """The session manager the bundle carries knows --socket (its --help goes to stderr)."""
    out = run([str(server / "bin" / "freerdp-shadow-sesman"), "--help"], check=False, quiet=True,
              timeout=20)
    return "--socket " in out.stdout + out.stderr


def busy(listen: lis.Listen) -> str | None:
    """Why that listener cannot be had now (something else has it), or None."""
    if listen.socket:
        state = lis.probe_socket(listen.socket)
        if state == lis.ANSWERS:
            return f"something already listens on {listen.socket}"
        if state == lis.NOT_A_SOCKET:
            return f"{listen.socket} is there and is not a socket (never replaced)"
        folder = posixpath.dirname(listen.socket)
        # systemd makes the session manager's own folder when the unit starts (RuntimeDirectory=)
        if folder != lis.SOCKET_DIR and not os.path.isdir(folder):
            return f"its folder {folder} is not there (the server does not make it)"
        return None
    if listens(listen.port, host=listen.probe_host()):
        return f"something already listens on {listen.text()}"
    return None


def _systemd(scope: str) -> list[str]:
    return ["systemctl", "--user"] if scope == "user" else ["systemctl"]


def _has_systemd() -> bool:
    return Path("/run/systemd/system").is_dir()


# --- install -----------------------------------------------------------------------------


@dataclass
class Plan:
    """What install would do here, decided before anything changes (plan): every check and refusal
    has run, and every result is computed. apply carries it out; install --dry-run prints it."""
    mode: str
    scope: str
    folder: Path
    opt: Path
    units: Path
    unit: str
    server: Server
    old: rec.Record | None
    old_bytes: bytes
    hand: list[Path] | None
    listen: lis.Listen
    udp: bool
    quic: int  # the UDP port the server takes QUIC on, 0 for none (quic.py)
    chosen: codecs.Video
    camera_on: bool
    usb_on: list[str]
    cc: str  # the TCP congestion control the session manager's unit asks for (congestion.py)
    cc_asked: str | None  # --tcp-congestion as given; None: not given
    cc_chosen: str  # the explicit choice the record keeps ("" = the default)
    firewall: bool | None
    headless_user: str | None
    for_user: str | None
    unit_now: bytes | None
    unit_text: str
    dropins: list[Path]
    clients: int
    keeps_previous: bool
    unchanged: bool = False  # nothing would change: install says so and restarts nothing
    cc_fallback: bool = False  # the default, but this host's session manager can't choose: the system's
    # pinning drop-ins whose program won't be there after this install (must-fix A): asked about
    # or refused before anything changes
    doomed: list[tuple[Path, str, bool]] = field(default_factory=list)
    # the render node's group, and who install adds to it (render_joins)
    render_group: str | None = None
    render_users: list[str] = field(default_factory=list)
    # the session manager's pre-start list (prestart.py): the user who installs on it (the default) or
    # not, and what install does to the file: "add", "remove" or "" (needs no restart: sesman re-reads it)
    prestart_on: bool = True
    prestart_change: str = ""
    prestart_pending: bool = False  # the file or the record's choice changes (even when nothing else does)
    # the session manager: --disable-udp's choice for the record (record.udp_off), and whether --enable-quic turns
    # UDP on here (the product owner, 2026-12-22: QUIC's first connect needs it)
    udp_off: bool | None = False
    udp_with_quic: bool = False
    free_memory: int = 0  # the session manager's --free-memory-after, in minutes; 0: off (freememory.py)
    gateway: gw.Want = field(default_factory=lambda: gw.Want(False, ""))
    gateway_pending: bool = False  # its units or its choice change: the server isn't started again for that

    @property
    def choice_pending(self) -> bool:
        """Only the record, the pre-start list or the web gateway changes: no restart for it."""
        return self.prestart_pending or self.gateway_pending or bool(self.old and self.old.udp_off != self.udp_off)


def plan(mode: str, port: int | None, server: Server, headless_user: str | None = None,
         for_user: str | None = None, listen: lis.Listen | None = None,
         udp: bool | None = None, video: dict | None = None, camera: bool | None = None,
         firewall: bool | None = None, tcp_congestion: str | None = None,
         usb: list[str] | None = None, quic: int | None = None, web_origins: str | None = None,
         web_host: str | None = None, prestart: bool | None = None, free_memory: int | None = None,
         web_gateway: bool | None = None) -> Plan:
    """Every check install makes before it changes anything, and what it would write. Read-only.
    listen: what install was asked for; None keeps an update's listener (a first install:
    127.0.0.1:3388); port is the platforms' shared signature, listen says it here.
    udp: --enable-udp (True) or --disable-udp (False); None keeps what an update has (a first
    install: off). video: the codec switches asked for (codecs.merged), None each: keep.
    camera: --enable-camera / --disable-camera (the session manager only: it needs root), None keeps.
    usb: --enable-usb's list, [] for --disable-usb, None keeps (its system part: the session manager
    here, a user unit's own step usb_step).
    tcp_congestion: bbr, cubic or system; None keeps an update's explicit choice, else the default.
    quic: --enable-quic's UDP port, 0 for =off; None keeps what an update has (a first install: off).
    web_origins: --web-origins (webtransport.py), checked; None keeps what the unit has (the default
    page on a first install). WebTransport follows QUIC, on a server that has it.
    web_host: --web-host (webtransport.parse_host), "auto" for the bind address, None keeps
    (webtransport.chosen_host).
    prestart: --enable-prestart (True) / --disable-prestart (False), None keeps (a first install: on); the
    session manager only (prestart_plan).
    free_memory: --free-memory-after's minutes, 0 for off; None keeps what an update has (a first install:
    off); the session manager only (freememory.py).
    web_gateway: --enable-web-gateway (True) / --disable-web-gateway (False), None keeps (a first install: on);
    web_origins is its list too (webgateway.py)."""
    if not _has_systemd():
        raise Stop("this computer does not run systemd; the kit's server needs it on Linux")
    folder = record_dir(mode)
    old = rec.load(folder)
    other = rec.load(rec.user_dir() if mode == "sesman" else rec.system_dir())
    if other:
        raise Stop(f"rdp-kit-server already installed the server here as {other.mode}: "
                   f"run {TOOL} uninstall first")
    if old and old.mode != mode:
        raise Stop(f"rdp-kit-server installed it as {old.mode}: run {TOOL} uninstall first")
    opt, units, unit, scope = ((OPT, SYSTEM_UNITS, SESMAN, "system") if mode == "sesman"
                               else (user_opt(), user_units(), USER_UNIT, "user"))
    libraries.stop_install(server.path, drive.distro())  # before any question to the server's own programs
    certpair.stop_install(*cert_folder(mode, for_user))
    hand = None if old else hand_install(opt, units / unit, mode)  # checked again just before it's replaced
    listen = listen or (lis.of(old) if old else lis.Listen())
    if listen.socket and mode != "sesman":
        raise Stop("--socket is for the session manager (--mode sesman)")
    if listen.socket and not sesman_has_socket(server.path):
        # the product owner's words; its session manager's --help has no --socket
        raise Stop("this release's server can't listen on a socket yet; use --bind/--port "
                   "(the default is 127.0.0.1:3388)")
    udp_asked, udp = udp, (old.udp if old else False) if udp is None else udp
    chosen = codecs.merged(codecs.of(old) if old else None, video or {})
    camera_on = (old.camera if old else False) if camera is None else camera
    cc_chosen = tcp_congestion or (old.tcp_congestion if old else "")
    cc_on, cc_fallback = cc_chosen or cc.DEFAULT, False
    if cc_on != "system" and mode == "sesman" and not sesman_has_tcp_congestion(server.path):
        if cc_chosen:  # asked for, now or in the record: honoured or refused
            raise Stop(cc.MISSING)
        cc_on, cc_fallback = "system", True  # the default: said, not refused
    free_after = (old.free_memory_after if old else 0) if free_memory is None else free_memory
    if free_after and mode != "sesman":
        raise Stop(fm.ELSEWHERE)
    if free_after and not sesman_has_free_memory(server.path):
        raise Stop(fm.MISSING)
    if camera_on and mode == "sesman":
        cam.precheck(old.items if old else [], drive.distro())
    usb_on = list(old.usb if old else []) if usb is None else usb
    if usb_on and mode == "sesman":
        usbhost.precheck(old.items if old else [], drive.distro())
    if udp and listen.socket:
        raise Stop(UDP_SOCKET)
    # the session manager starts each user's shadow server with /multitransport, so that one must
    # know it too
    if udp and mode == "sesman" and not sesman_has_udp(server.path):
        raise Stop(UDP_MISSING_SESMAN)
    if udp and not shadow_has_udp(server.path):
        raise Stop(UDP_MISSING)
    quic_on = (old.quic if old else 0) if quic is None else quic
    if quic is None and old and quic_on in (qc.OLD_PORT, old.port):
        quic_on = qc.ONE_PORT  # the one port follows the TCP port; the old default moves to it (quic.py)
    quic_on = qc.resolve(quic_on, listen.port)
    if quic_on and listen.socket:
        raise Stop(qc.SOCKET)
    if quic_on and not server_has_quic(server.path, mode == "sesman"):
        raise Stop(qc.MISSING)
    # --enable-quic, typed, on the shared port: RDP's UDP too, without which the session manager starts no server
    # ahead of time, so a browser could never be the first to connect; not over a --disable-udp, now or earlier
    udp_off = (old.udp_off if old else False) if udp_asked is None or mode != "sesman" else not udp_asked
    udp_with_quic = mode == "sesman" and bool(quic) and quic_on == listen.port and not udp and not udp_off \
        and udp_asked is None and sesman_has_udp(server.path) and shadow_has_udp(server.path)
    if udp_with_quic:
        udp, udp_off = True, False
    if web_host is not None and not quic_on:
        raise Stop("--web-host: WebTransport rides on QUIC: add --enable-quic")
    try:
        unit_had = (units / unit).read_text(encoding="utf-8")
    except OSError:
        unit_had = None
    gateway = gw.want(mode, listens_at(listen, mode), server.path, old, web_gateway, web_origins,
                      wt.origins_of(unit_had))
    gateway_on = gateway.on and bool(gateway.server)
    if web_origins is not None and not quic_on and not gateway_on:
        raise Stop("--web-origins: WebTransport rides on QUIC: add --enable-quic"
                   + (" (or --enable-web-gateway)" if gw.program_of(server.path).exists() else ""))
    web_on = (web_origins or wt.origins_of(unit_had) or wt.DEFAULT_ORIGINS) if quic_on else ""
    if web_on and not shadow_has_web(server.path):
        if web_origins is not None and not gateway_on or web_host is not None:  # asked for: honoured or refused
            flag = "--web-host" if web_host is not None else "--web-origins"
            raise Stop(f"{flag}: this host's server has no WebTransport (/quic-web): install a newer "
                       f"kit host, or leave {flag} out")
        web_on = ""  # an older server: QUIC without it, as before
    old_listen = lis.of(old) if old else None
    web_at = wt.chosen_host(web_host, unit_had, old_listen.binds if old_listen and not old_listen.socket else (),
                            listen.binds if not listen.socket else ()) if web_on else ""
    if not old and not hand:
        why = busy(listen)
        if why:
            raise Stop(f"{why}. Stop it, or choose another: {TOOL} install --port <port> "
                       "(never 3389)" + (" or --socket <path>" if mode == "sesman" else ""))
    kept = previous.server_of(opt)
    if old and kept.exists() and not (kept / rec.MARKER).exists() and any(kept.iterdir()):
        raise Stop(f"{kept} is there, and rdp-kit-server did not put it there: move it away, then "
                   f"run {TOOL} install again")
    text = with_video(wt.with_web(qc.with_quic(with_udp(with_listen((server.path / unit).read_text(encoding="utf-8"),
                                                                    listen), udp), quic_on), quic_on, web_on, web_at),
                      chosen)
    if mode == "sesman":
        text = fm.with_free(cc.with_cc(text, cc_on), free_after)
    text = with_usb(text, usb_on, bool(usb_on) and mode == "sesman" and sesman_has_usb_polkit(server.path))
    text = with_stats(text, quic_on)
    try:
        unit_now = (units / unit).read_bytes()
    except OSError:
        unit_now = None
    old_bytes = old.path.read_bytes() if old and old.path else b""
    # the user unit's server is the one the clients talk to: an update always drops them; the
    # session manager's relays survive only with KillMode=process in its unit
    drops = bool(old) and (mode != "sesman" or not keeps_clients((unit_now or b"").decode("utf-8", "replace")))
    dropins = pinning_dropins(units, unit)
    unchanged = bool(old) and not hand and not dropins and previous.same_server(old, server, opt, server.path) \
        and unit_now == text.encode("utf-8") and lis.of(old) == listen and old.udp == udp and old.quic == quic_on \
        and codecs.of(old) == chosen and old.camera == camera_on and (mode != "sesman" or cc.had(old) == cc_on) \
        and (not camera_on or mode != "sesman" or cam.up_to_date(server.kit_release)) \
        and list(old.usb) == usb_on and (not usb_on or mode != "sesman" or usbhost.files_present()) \
        and not (firewall and not any(i["kind"] == fw.KIND for i in old.items)) \
        and (not headless_user or headless_user in _group_members(HEADLESS)) \
        and (not listen.socket or not for_user or for_user == "root"
             or for_user in _group_members(lis.SOCKET_GROUP)) \
        and run([*_systemd(scope), "is-active", unit], check=False, quiet=True).stdout.strip() == "active"
    keeps_previous = bool(old) and (opt / rec.MARKER).exists()
    render_group, render_users = render_joins(headless_user, for_user) if mode == "sesman" else (None, [])
    unchanged = unchanged and not render_users
    prestart_on, prestart_change, prestart_pending = prestart_plan(mode, old, for_user, prestart)
    return Plan(mode, scope, folder, opt, units, unit, server, old, old_bytes, hand, listen, udp, quic_on, chosen,
                camera_on, usb_on, cc_on, tcp_congestion, cc_chosen, firewall, headless_user, for_user, unit_now,
                text, dropins, connected_count(lis.of(old)) if drops and not unchanged else 0,
                keeps_previous, unchanged, cc_fallback, doomed_dropins(dropins, opt, server.path, keeps_previous),
                render_group, render_users, prestart_on, prestart_change, prestart_pending, udp_off, udp_with_quic,
                free_after, gateway, gw.pending(mode, gateway, old))


def prestart_who(for_user: str | None) -> str | None:
    """Who goes on the pre-start list: the user who installs (sudo's user), never root."""
    return for_user if for_user and for_user != "root" else None


def prestart_plan(mode: str, old: rec.Record | None, for_user: str | None,
                  asked: bool | None) -> tuple[bool, str, bool]:
    """(on, change, pending) for the session manager's pre-start list. On by default; an update keeps the
    record's choice. "add": the user is not listed yet; "remove": --disable-prestart and the line is the
    one install added (a line put there by hand stays). pending: the file or the record's choice changes."""
    on = (not old.prestart_off if old else True) if asked is None else asked
    who = prestart_who(for_user)
    if mode != "sesman":
        return on, "", False
    change = ""
    if who and on and not pre.listed(who):
        change = "add"
    elif who and not on and old and pre.listed(who) and any(
            i["kind"] == pre.KIND and i.get("user") == who for i in old.items):
        change = "remove"
    return on, change, bool(change) or (old.prestart_off if old else False) != (not on)


def _prestart(p: Plan, record: rec.Record) -> None:
    """Carry out prestart_plan: root's (the session manager's install runs as root)."""
    who = prestart_who(p.for_user)
    if p.prestart_change == "add" and who:
        added, created, made = pre.add(who)
        if added:  # the folders it made (/etc/freerdp, /etc/freerdp/sesman) in the same item: undone with it
            record.add(pre.KIND, path=str(pre.FILE), user=who, created=created, folders=[str(f) for f in made])
        say(f"== {pre.FILE}: {who} is pre-started (QUIC from the first connect after a reboot)" if p.udp else
            f"== {pre.FILE}: {who} is on the list; the pre-start begins once RDP's own UDP is on "
            f"({TOOL} install --enable-udp)")
    elif p.prestart_change == "remove" and who:
        for item in [i for i in record.items if i["kind"] == pre.KIND and i.get("user") == who]:
            pre.undo(item)
            record.items.remove(item)
        say(f"== {pre.FILE}: {who} is no longer pre-started")
    record.prestart_off = not p.prestart_on
    record.save()


def install(mode: str, port: int | None, server: Server, headless_user: str | None = None,
            for_user: str | None = None, listen: lis.Listen | None = None,
            udp: bool | None = None, video: dict | None = None, camera: bool | None = None,
            firewall: bool | None = None, tcp_congestion: str | None = None,
            usb: list[str] | None = None, quic: int | None = None,
            web_origins: str | None = None, web_host: str | None = None,
            prestart: bool | None = None, free_memory: int | None = None,
            web_gateway: bool | None = None) -> rec.Record:
    """Runs as root for sesman, as the user for user-unit. for_user: who asked (sudo's user)."""
    return apply(plan(mode, port, server, headless_user, for_user, listen, udp, video, camera, firewall,
                      tcp_congestion, usb, quic, web_origins, web_host, prestart, free_memory, web_gateway))


def udp_with_quic_lines(p: Plan, unrecorded: bool) -> list[str]:
    """That --enable-quic turned UDP on (the product owner's words), and for a record from before the choice was
    kept, that a --disable-udp of then is not known here."""
    if not p.udp_with_quic:
        return []
    return [f"QUIC shares UDP port {p.quic} with RDP's own UDP, so that is on too (--disable-udp turns it off).",
            *(["The earlier install didn't record whether UDP was turned off on purpose, so it counts as never "
               "chosen."] if unrecorded else [])]


def background_lines(p: Plan) -> list[str]:
    """That the user's own background services run from the start of the computer with QUIC on (the product owner's
    words): said once, by the install that brings it, not by every update after it."""
    if not (p.mode == "sesman" and p.quic and p.udp and sesman_has_door(p.server.path)):
        return []
    if not (p.headless_user or _group_members(HEADLESS)):  # nobody for whom a desktop is started
        return []
    if p.old and p.old.quic and p.old.udp and sesman_has_door(p.opt):
        return []
    return ["With QUIC on, a connection over QUIC can start your desktop, also after a restart or a logout. For that, "
            "your own background services (systemctl --user) run from the start of the computer and go on after a "
            f"logout. To turn it off: {TOOL} install --enable-quic=off"]


def apply(p: Plan) -> rec.Record:
    """Carry out what plan decided."""
    goback.alone(p.folder / "install.json")
    try:
        return _apply(p)
    finally:  # in its place by then, or of no use
        shutil.rmtree(p.opt.with_name(p.opt.name + NEW), ignore_errors=True)


def _own(tree: Path) -> None:
    for path in [tree, *tree.rglob("*")]:
        os.chown(path, 0, 0, follow_symlinks=False)
        mode_bits = path.lstat().st_mode & 0o7777
        os.chmod(path, mode_bits & ~0o022)


def _apply(p: Plan) -> rec.Record:
    if p.unchanged and p.old:  # the same server and settings, running: no restart, nothing written
        if p.prestart_pending:  # but the pre-start list: the session manager re-reads it, no restart
            _prestart(p, p.old)
        if p.old.udp_off != p.udp_off:  # or only that UDP, off already, is off by choice
            p.old.udp_off = p.udp_off
            p.old.save()
        say(previous.nothing_to_change(p.old))
        if p.gateway_pending:
            _gateway(p, p.old)
        return p.old
    mode, scope, opt, units, unit, server, old = p.mode, p.scope, p.opt, p.units, p.unit, p.server, p.old
    listen, udp, chosen = p.listen, p.udp, p.chosen
    agreed = settle_doomed(p) | settle_pinning(p)  # first: a refusal here changes nothing
    unrecorded = bool(old) and old.udp_off is None  # read before the record changes
    if p.hand:  # the kit's own install by hand: replaced now, after every other check
        hand_install(opt, units / unit, mode)  # no client since the plan
        take_over(p.hand, unit, scope)
    if not old:
        if p.hand:
            why = busy(listen)
            if why:
                raise Stop(f"{why}. Stop it, or choose another: {TOOL} install --port <port> "
                           "(never 3389)" + (" or --socket <path>" if mode == "sesman" else ""))
        record = rec.new(p.folder, mode=mode, port=listen.port, server_version=server.version,
                         kit_release=server.kit_release, udp=udp, udp_off=p.udp_off, quic=p.quic)
        lis.store(record, listen)
        codecs.store(record, chosen)
        record.save()
    else:
        record = old
        say(f"== updating {old.server_version} (kit {old.kit_release}) to {server.version} "
            f"(kit {server.kit_release})")
        if mode != "sesman" or not keeps_clients((p.unit_now or b"").decode("utf-8", "replace")):
            disconnect_ok(lis.of(old))
        # what takes time and room on the disk is done beside the old server while that still runs: an
        # error there (a full disk) changes nothing
        fresh = copy_beside(server.path, opt)
        if mode == "sesman":
            _own(fresh)
        goback.before_stop(scope, p.folder / "install.json", opt, units / unit)
        clients = shadow_clients() if mode == "sesman" else {}
        run([*_systemd(scope), "stop", unit], check=False)
        was = lis.of(old)
        if was != listen:
            _remove_socket(was.socket)  # the old one, if the stop left it
            why = busy(listen)
            if why:
                raise Stop(f"{why}: it stays stopped. Choose another, or stop that one, then "
                           f"{TOOL} install again")
            say(f"== it listened on {was.text()}, now on {listen.text()}")
        if old.udp != udp:
            say("== UDP: offered now" if udp else "== UDP: off now")
        if old.quic != p.quic:
            say((f"== QUIC: on UDP {p.quic} now, the one port with TCP" if p.quic == listen.port
                 else f"== QUIC: on UDP {p.quic} now")
                if p.quic else "== QUIC: off now")
        if old.quic and not p.quic and udp and mode == "sesman":
            say("== RDP's own UDP stays on (--disable-udp turns it off)")
        if codecs.of(old) != chosen:
            say(f"== {codecs.summary(chosen, 'linux')} now")
        if codecs.migrated_line(old, "linux"):  # 20261130.14's --max-chroma / --max-bit-depth, once
            say(f"== {codecs.migrated_line(old, 'linux')}")
        # the way back: the server as it is, its unit and its record, kept before they change
        previous.keep(p.folder, opt, p.old_bytes, p.unit_now or b"", unit, old, server.version, server.kit_release)
        record.updating_to(server.version, server.kit_release)
        lis.store(record, listen)
        record.udp = udp
        record.udp_off = p.udp_off
        record.quic = p.quic
        codecs.store(record, chosen)
        record.save()

    for line in [*udp_with_quic_lines(p, unrecorded), *background_lines(p)]:  # before p.opt gets the new server
        say(f"== {line}")

    def done(kind: str, **what) -> None:
        if not any(i["kind"] == kind and all(i.get(k) == v for k, v in what.items())
                   for i in record.items):
            record.add(kind, **what)

    # the shadow server makes its TLS certificate in its user's home on its first start (the
    # session manager's runs as each user who connects: only the one who installs is known).
    # Recorded first, so uninstall removes it last, once the server is stopped; with the
    # folders above it that were not there either (~/.config/freerdp), when they are empty.
    home = Path.home() if mode == "user-unit" else _home(p.for_user)
    if home:
        for kind, path in rec.state_items(home, home / ".config" / "freerdp" / "shadow"):
            done(kind, path=path)

    say(f"== {opt}")
    created_parents = [x for x in reversed(opt.parents) if not x.exists()]
    opt.parent.mkdir(parents=True, exist_ok=True)
    for parent in created_parents:  # ~/.local/opt when it was not there
        done("emptydir", path=str(parent))
    if not old:
        fresh = copy_beside(server.path, opt)
        if mode == "sesman":
            _own(fresh)
    put_in_place(fresh, opt)
    relabel(opt)
    done("dir", path=str(opt))

    say(f"== {units / unit}")
    if not units.exists():
        created = [x for x in reversed([units, *units.parents]) if not x.exists()]
        units.mkdir(parents=True)
        for parent in created:
            done("emptydir", path=str(parent))
    if mode == "sesman":
        if p.cc_fallback:
            say(f"== {cc.FALLBACK}")
        if old and cc.had(old) != p.cc:
            say(cc.now_line(p.cc, by_default=not p.cc_chosen))
        if (record.bbr, record.tcp_congestion) != (p.cc == "bbr", p.cc_chosen):
            record.bbr, record.tcp_congestion = p.cc == "bbr", p.cc_chosen
            record.save()
        if record.free_memory_after != p.free_memory:
            record.free_memory_after = p.free_memory
            record.save()
            say(fm.now_line(p.free_memory))
            if old:
                say(f"   {fm.RUNNING}")
    elif p.cc_asked and p.cc_asked != "system":
        say(cc.user_unit(p.cc_asked))
    write_whole(units / unit, p.unit_text.encode("utf-8"))
    done("file", path=str(units / unit))
    done("unit", name=unit, scope=scope)

    if p.headless_user:
        _add_headless(record, p.headless_user)
    if p.render_group:
        _add_render(record, p.render_group, p.render_users)
    if listen.socket:
        _add_socket_group(record, p.for_user)

    for path in pinning_dropins(units, unit):
        if path in agreed:
            _move_aside(record, path)
        else:
            say(f"!! {pinning_text(path)}. To retire it by hand, when no one is connected: "
                f"{retire_command(path, unit, scope == 'system')}")
    # before the server starts: it opens "FreeRDP Camera" at its start
    # the user unit's camera is set up by its own step with root rights (camera_step), before this
    if p.camera_on and mode == "sesman":
        cam.enable(record, p.for_user, drive.distro(), p.server.kit_release)
    elif record.camera and mode == "sesman":
        cam.disable(record, undo)
    if record.camera != p.camera_on:
        record.camera = p.camera_on
        record.save()
    # before the server starts too: it opens vhci-hcd's attach file when a client lends a device
    # (a user unit's system part is its own step with root rights, usb_step, before this)
    if p.usb_on and mode == "sesman":
        usbhost.enable(record, p.for_user, drive.distro())
    elif record.usb and mode == "sesman":
        usbhost.disable(record, undo)
    if record.usb != p.usb_on:
        record.usb = list(p.usb_on)
        record.save()
    if mode == "sesman" and p.prestart_pending:  # read again by the session manager every ~10 s
        _prestart(p, record)
    # --open-firewall (opt-in), or the rule an earlier install opened, for the listener it has now
    if mode == "sesman" and (p.firewall or any(i["kind"] == fw.KIND for i in record.items)):
        fw.open_port(record, listen, udp, p.quic)
    # a user-unit install's --open-firewall is its own step with root rights (firewall_step), after this
    if mode == "sesman" and old:
        with _started_after(scope, unit):
            stop_idle_shadows(clients=clients)
    _start(scope, unit, mode, listen)
    _gateway(p, record)
    return record


def _gateway(p: Plan, record: rec.Record) -> None:
    """The web gateway, once the server runs; it never undoes the server's own install."""
    if (record.web_gateway_off, record.web_gateway_origins) != (not p.gateway.on, p.gateway.origins):
        record.web_gateway_off, record.web_gateway_origins = not p.gateway.on, p.gateway.origins
        record.save()
    try:
        gw.put(record, p.gateway, not p.unchanged, update=bool(p.old))
    except (OSError, Stop) as e:
        say(f"== The web gateway could not be put there: {e}. The server itself runs.")


@contextmanager
def _started_after(scope: str, unit: str):
    """For a step while the server is stopped: however the step ends, the server starts again, or a person who
    works on this computer from elsewhere is locked out. Ctrl-C, a terminal that closes (SIGHUP) and SIGTERM
    are ignored until then, by systemctl too, which inherits that; and nothing is printed before the start: to
    a terminal that is gone it would raise."""
    kept = {s: signal.signal(s, signal.SIG_IGN)
            for s in (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP, signal.SIGTERM)}
    try:
        try:
            yield
        finally:
            run([*_systemd(scope), "daemon-reload"], check=False, quiet=True)
            run([*_systemd(scope), "reset-failed", unit], check=False, quiet=True)  # a start limit hit earlier
            run([*_systemd(scope), "start", unit], quiet=True)
    finally:
        for s, was in kept.items():
            signal.signal(s, was if was is not None else signal.SIG_DFL)


def _start(scope: str, unit: str, mode: str, listen: lis.Listen) -> None:
    say(f"== starting {unit}")
    listen = listens_at(listen, mode)
    run([*_systemd(scope), "daemon-reload"])
    # several installs in a row restart it often: systemd's start limit (5 in 10 s) would refuse
    run([*_systemd(scope), "reset-failed", unit], check=False, quiet=True)
    goback.started()
    run([*_systemd(scope), "enable", "--now", unit])
    if mode == "sesman" and not _wait_listen(listen, 15):
        raise Stop(f"{unit} started but does not listen on {listen.text()}: "
                   f"sudo journalctl -u {unit.removesuffix('.service')}")


# --- install --dry-run ---------------------------------------------------------------------

def unit_diff(now: bytes | None, new: str, name: str) -> list[str]:
    import difflib

    before = (now or b"").decode("utf-8", "replace").splitlines()
    lines = list(difflib.unified_diff(before, new.splitlines(), f"{name} (now)", f"{name} (after)", lineterm="", n=0))
    if not lines:
        return ["   no change"]
    return [f"   {line}" for line in lines]


def describe(p: Plan) -> list[str]:
    """install --dry-run: what apply would do (the product owner's headings, A1-A7)."""
    old = p.old
    out = [DRY_FIRST, ""]
    have = manifest_version(p.opt) if p.opt.exists() else None
    if old:
        out.append(f"1. Server: FreeRDP {old.server_version} (kit {old.kit_release}) → {p.server.version} "
                   f"(kit {p.server.kit_release})")
    else:
        out.append(f"1. Server: FreeRDP {p.server.version} (kit {p.server.kit_release}), new here"
                   + (f" (replacing the kit's own install by hand, FreeRDP {have})" if p.hand and have else ""))
    out += previous.tree_lines(p.opt, p.server.path)
    if p.keeps_previous:
        out.append(f"   The version you have now is kept: `{TOOL} rollback` brings it back.")
    out += ["", "2. The service's settings (its command line)", f"   {p.units / p.unit}"]
    out += unit_diff(p.unit_now, p.unit_text, p.unit)
    out += ["", "3. Setting files beside the service"]
    dropin_dir = p.units / f"{p.unit}.d"
    others = sorted(dropin_dir.glob("*.conf")) if dropin_dir.is_dir() else []
    doomed = {d[0]: d for d in p.doomed}
    for path in others:
        if path in doomed:
            out.append(f"   {doomed_text(*doomed[path])}: install would ask before moving it aside, and refuse "
                       "on \"n\"." if asks() else f"   !! would refuse: {doomed_text(*doomed[path])}")
        elif path in p.dropins:
            out.append(f"   {path} sets the command line: install would ask before moving it aside."
                       if asks() else f"   !! {pinning_text(path)}")
        else:
            out.append(f"   {path}: stays as it is.")
    if not others:
        out.append("   none")
    out += ["", "4. Your saved choices",
            *previous.record_lines(old, p.server, p.listen, p.udp, p.chosen, rec.path_in(p.folder),
                                   p.cc if p.mode == "sesman" else None,
                                   p.camera_on if p.mode == "sesman" else None, "linux",
                                   p.free_memory if p.mode == "sesman" else None)]
    out += [f"   {line}" for line in udp_with_quic_lines(p, bool(old) and old.udp_off is None)]
    out += [f"   {line}" for line in background_lines(p)]
    if p.old and p.old.usb != p.usb_on:  # the product owner's words (C9)
        out.append(f"   USB devices: {', '.join(p.old.usb) or 'off'} → {', '.join(p.usb_on) or 'off'}")
    elif not p.old and p.usb_on:
        out.append(f"   USB devices: {', '.join(p.usb_on)}")
    out += ["", "5. Other changes (groups, camera, firewall)", *other_changes(p)]
    out += ["", "6. Connected clients and sessions"]
    if p.unchanged:
        out.append(previous.DRY_NOTHING)
    elif old:
        out.append(f"   restarts {p.unit}")
        if p.clients:
            out.append(f"   {previous.clients_now(p.clients)}")
        if p.mode == "sesman":
            idle = idle_shadow_users()
            if idle:
                out.append(f"   stops the idle shadow servers of: {', '.join(idle)} (they start again at the next "
                           "connection)")
        out.append(f"   {UNTOUCHED}")
        out.append(f"   {DRY_NOW}")
    else:
        out.append(f"   starts {p.unit}")
    out += ["", "7. The way back"]
    if p.keeps_previous:
        out.append(f"   `{TOOL} rollback` would bring back FreeRDP {old.server_version} "
                   f"(kit {old.kit_release}), as it is now.")
    elif old:
        out.append(f"   {p.opt} has no {rec.MARKER}: nothing whole to keep, so no way back after this update.")
    else:
        out.append(f"   a first install: `{TOOL} uninstall` removes it again.")
    if would_refuse(p):  # no terminal to ask in: install would stop before any change (must-fix A)
        path, program, ours = p.doomed[0]
        return [*out, "", previous.DRY_REFUSED + refusal(path, program, ours, p.unit, p.scope == "system")]
    return [*out, "", DRY_LAST]


def would_refuse(p: Plan) -> bool:
    """install would refuse this plan before changing anything: a drop-in whose program won't be
    there, and no terminal to ask in."""
    return bool(p.doomed) and not asks()


def other_changes(p: Plan) -> list[str]:
    out = []
    old = p.old
    if p.hand:
        out.append(f"   the kit's own install by hand is stopped and renamed aside: {', '.join(map(str, p.hand))}")
    if p.headless_user and p.headless_user not in _group_members(HEADLESS):
        out.append(f"   {p.headless_user} joins the group {HEADLESS}")
    out.extend(f"   {user} joins the group {p.render_group} (the GPU's video encoders, {RENDER_NODE})"
               for user in p.render_users)
    if p.listen.socket and p.for_user and p.for_user != "root" and p.for_user not in _group_members(lis.SOCKET_GROUP):
        out.append(f"   {p.for_user} joins the group {lis.SOCKET_GROUP} (who may open the socket)")
    if p.mode == "sesman":
        had_camera = bool(old and old.camera)
        if p.camera_on and not had_camera:
            out.append(f"   the camera: {cam.LOAD_FILE} and {cam.OPTIONS_FILE} written, v4l2loopback loaded")
        elif had_camera and not p.camera_on:
            out.append(f"   the camera: {cam.LOAD_FILE} and {cam.OPTIONS_FILE} removed")
        had_usb = bool(old and old.usb)
        who = p.for_user if p.for_user and p.for_user != "root" else None
        if p.usb_on and not had_usb:  # the product owner's words (C9)
            made = not usbhost.group_exists()
            joins = bool(who) and not usbhost.in_group(who)
            out.append(f"   USB: writes {usbhost.LOAD_FILE}, {usbhost.RULE_FILE}, {usbhost.POLKIT_FILE} and "
                       f"{usbhost.HELPER_FILE}, loads vhci-hcd"
                       + (f", installs the SELinux module {usbhost.SELINUX_MODULE}" if usbhost.selinux_on() else "")
                       + (f", creates the group {usbhost.GROUP}" if made else "")
                       + ((f" and adds {who} to it" if made else f", adds {who} to the group {usbhost.GROUP}")
                          if joins else ""))
        elif had_usb and not p.usb_on:
            out.append(f"   USB: removes {usbhost.LOAD_FILE}, {usbhost.RULE_FILE}, {usbhost.POLKIT_FILE} and "
                       f"{usbhost.HELPER_FILE}"
                       + (f", and the SELinux module {usbhost.SELINUX_MODULE}" if usbhost.selinux_on() else "")
                       + (f"; {who} leaves the group {usbhost.GROUP}" if who else ""))
        if p.prestart_change == "add":
            out.append(f"   pre-start: {who} goes on {pre.FILE} (QUIC from the first connect after a reboot)")
        elif p.prestart_change == "remove":
            out.append(f"   pre-start: {who} comes off {pre.FILE}")
        had_rule = bool(old) and any(i["kind"] == fw.KIND for i in old.items)
        if p.firewall or had_rule:
            if p.listen.local():
                out.append("   firewall: nothing to open (the server listens on this computer only)")
            elif not had_rule or (old and (lis.of(old) != p.listen or old.udp != p.udp)):
                out.append(f"   firewall: port {p.listen.port} let in ({'TCP and UDP' if p.udp else 'TCP'})"
                           + (", the earlier rule closed" if had_rule else ""))
    out += gw.dry_lines(p.mode, p.gateway, old)
    return out or ["   none"]


# --- status, restart ------------------------------------------------------------------------

def _scope_unit(record: rec.Record) -> tuple[str, str, Path]:
    if record.mode == "sesman":
        return "system", SESMAN, SYSTEM_UNITS / SESMAN
    return "user", USER_UNIT, user_units() / USER_UNIT


def status(record: rec.Record) -> tuple[bool, list[str]]:
    scope, unit, _ = _scope_unit(record)
    running = run([*_systemd(scope), "is-active", unit], check=False, quiet=True).stdout.strip() == "active"
    where = lis.of(record)
    extra = []
    if record.mode == "sesman":
        users = shadow_users()
        extra.append(f"users with a shadow server running: {', '.join(users) or 'none'}")
    if record.camera:
        extra.append("camera: on")
    if record.usb:
        extra.append(f"USB from clients: {', '.join(record.usb)}")
    extra += gw.status_line(record)
    if running:
        extra[:0] = [waiting_line(a, why) for a, why in sesman_waiting(record).items()]
    return running, previous.status_lines(record, running, running and _wait_listen(where, 0),
                                          connected_count(where), "linux", extra)


# The session manager's own lines for an address that isn't there yet (FreeRDP release-20261202.15,
# --missing-address retry, its default): "<addr>:<port>: waiting for the address to appear; trying again
# every 5 s", "<addr>:<port>: cannot listen yet (<reason>); trying again every 5 s", and once it is there
# "listening on <addr>:<port> now (TCP and UDP)". The last one per address since the unit started counts.
SESMAN_WAITING = re.compile(r"(\[[0-9a-fA-F:.]+\]|[0-9.]+):(\d+): (?:(waiting for the address to appear)|"
                            r"cannot listen yet \((.*)\)); trying again every 5 s")
SESMAN_NOW = re.compile(r"listening on (\[[0-9a-fA-F:.]+\]|[0-9.]+):(\d+) now\b")


def waiting_addresses(text: str) -> dict[str, str]:
    """From the session manager's log since its start: each address still waiting -> "" (it isn't
    there yet) or the reason it can't listen yet."""
    waiting: dict[str, str] = {}
    for line in text.splitlines():
        if m := SESMAN_WAITING.search(line):
            waiting[m[1].strip("[]")] = "" if m[3] else m[4]
        elif m := SESMAN_NOW.search(line):
            waiting.pop(m[1].strip("[]"), None)
    return waiting


def sesman_waiting(record: rec.Record) -> dict[str, str]:
    """The addresses the running session manager still waits for, read from its journal since this
    start (its invocation); {} when none, or when this user can't read the system's journal."""
    if record.mode != "sesman" or record.socket:
        return {}
    invocation = run(["systemctl", "show", "-p", "InvocationID", "--value", SESMAN], check=False,
                     quiet=True).stdout.strip()
    if not invocation:
        return {}
    out = run(["journalctl", "--no-pager", "-o", "cat", "-u", SESMAN, f"_SYSTEMD_INVOCATION_ID={invocation}"],
              check=False, quiet=True)
    return waiting_addresses(out.stdout) if out.returncode == 0 else {}


def waiting_line(address: str, reason: str) -> str:
    """The product owner's words (installer-bind-list-words v1, line 2)."""
    shown = lis.bracketed(address)
    if reason:
        return f"{shown}: can't listen there yet ({reason}); the server retries every 5 s"
    return f"{shown}: waiting for the address to appear (the server retries every 5 s; the others already listen)"


def waiting_checks(record: rec.Record) -> list[Check]:
    return [Check("waiting", WARN, waiting_line(a, why), f"is the network that owns {lis.bracketed(a)} up? "
                  "(ip -brief address)") for a, why in sesman_waiting(record).items()]


def unit_argv(unit: bytes) -> list[str]:
    """The words of a unit file's start line, [] when it has none."""
    import shlex

    starts = [line.partition("=")[2].strip() for line in unit.decode("utf-8", "replace").split("\n")
              if line.startswith("ExecStart=")]
    raw = next((s for s in reversed(starts) if s), "").lstrip("-@+!:")
    try:
        return shlex.split(raw)
    except ValueError:
        return raw.split()


def start_line(record: rec.Record) -> tuple[str, list[str]] | None:
    """The line the server really starts with: systemd's own ExecStart= for the unit (a drop-in's
    included), else the unit file's; (as written, its words)."""
    import shlex

    scope, unit, path = _scope_unit(record)
    out = run([*_systemd(scope), "show", "-p", "ExecStart", "--value", unit], check=False, quiet=True)
    found = re.search(r"argv\[\]=(.*?) ;", out.stdout or "")
    raw = found[1].strip() if found else ""
    if not raw:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        starts = [line.partition("=")[2].strip() for line in text.split("\n") if line.startswith("ExecStart=")]
        raw = next((s for s in reversed(starts) if s), "").lstrip("-@+!:")
    try:
        return (raw, shlex.split(raw)) if raw else None
    except ValueError:
        return raw, raw.split()


def clients(record: rec.Record) -> previous.Clients:
    return connected_count(lis.of(record))


def restart_clients(record: rec.Record) -> previous.Clients:
    """The clients a restart would disconnect: the session manager's TCP relays survive one only
    with KillMode=process in its unit (keeps_clients); its QUIC port closes with it, always."""
    _, _, path = _scope_unit(record)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if record.mode == "sesman" and keeps_clients(text):
        return quic_connected(lis.of(record))
    return connected_count(lis.of(record))


def restart(record: rec.Record) -> None:
    """restart: the unit again, so the server reads its settings again; with the session manager,
    each user's shadow server too (stop_idle_shadows: it starts again at the next connection)."""
    scope, unit, _ = _scope_unit(record)
    where = lis.of(record)
    say(f"== restarting {unit}")
    if record.mode == "sesman":
        clients = shadow_clients()
        with _started_after(scope, unit):
            run([*_systemd(scope), "stop", unit], check=False)
            stop_idle_shadows(why="restart", clients=clients)
    else:
        run([*_systemd(scope), "reset-failed", unit], check=False, quiet=True)  # a start limit hit earlier
        run([*_systemd(scope), "restart", unit])
    if not _wait_listen(where, 15):
        raise Stop(f"{unit} started but does not listen on {where.text()}: {TOOL} doctor")
    say(f"Restarted: the server is running again, listening on {where.text()}.")


def shadow_users() -> list[str]:
    """The users who connected through the session manager and whose shadow server runs now (its
    socket in /run/user/<uid>): the ones doctor can see."""
    names = []
    for uid_dir in sorted(RUN_USER.glob("[0-9]*")):
        try:
            if shadow_sockets(uid_dir):
                names.append(pwd.getpwuid(int(uid_dir.name)).pw_name)
        except (OSError, KeyError, ValueError):
            continue
    return names


def idle_shadow_users(table: str | None = None) -> list[str]:
    """The users with a shadow server that certainly has no client now."""
    names = []
    for uid_dir in sorted(RUN_USER.glob("[0-9]*")):
        try:
            socks = shadow_sockets(uid_dir)
            if not socks:
                continue
            name = pwd.getpwuid(int(uid_dir.name)).pw_name
        except (OSError, KeyError, ValueError):
            continue
        if any(not clients_of(s, table) for s in socks):
            names.append(name)
    return names


# --- rollback ------------------------------------------------------------------------------

# kinds whose paths are the same in both versions: the swap and the unit file take care of them
SAME = ("dir", "file", "unit", "emptydir", "state")


@dataclass
class Back:
    """What rollback would do, decided before anything changes."""
    mode: str
    scope: str
    opt: Path
    units: Path
    unit: str
    live: rec.Record
    live_bytes: bytes
    live_unit: bytes
    kept: previous.Kept
    added: list[dict]  # the update added them: undone
    removed: list[dict]  # the update took them away: put back, with install's own functions
    clients: int
    warning: str = ""  # the certificate and its key (certpair.before_rollback)

    def reach(self) -> tuple[rec.Record, rec.Record]:
        """Where the server listens now, and where it would after going back: what the two units start."""
        return previous.served(self.live, unit_argv(self.live_unit)), \
            previous.served(self.kept.record, unit_argv(self.kept.service))


def back_plan(mode: str) -> Back:
    """Every check rollback makes before it changes anything (the product owner's refusals)."""
    folder = record_dir(mode)
    live = rec.load(folder)
    if not live or not live.path:
        raise Stop(f"rdp-kit-server hasn't installed anything here, so there is nothing to go back to.\n"
                   f"{previous.NOTHING}")
    opt, units, unit, scope = ((OPT, SYSTEM_UNITS, SESMAN, "system") if mode == "sesman"
                               else (user_opt(), user_units(), USER_UNIT, "user"))
    kept, why = previous.load(folder, opt)
    kept = previous.check(kept, why, live)
    try:
        live_unit = (units / unit).read_bytes()
    except OSError:
        live_unit = b""
    added, removed = previous.item_diff(live.items, kept.record.items)
    added = [i for i in added if i["kind"] not in SAME]
    removed = [i for i in removed if i["kind"] not in SAME]
    if any(i["kind"] == "camera-file" for i in removed):
        cam.precheck([i for i in kept.record.items if i["kind"] == "camera-file"], drive.distro())
    if any(i["kind"] == "usb-file" for i in removed):
        usbhost.precheck([i for i in kept.record.items if i["kind"] == "usb-file"], drive.distro())
    drops = mode != "sesman" or not keeps_clients(live_unit.decode("utf-8", "replace"))
    return Back(mode, scope, opt, units, unit, live, live.path.read_bytes(), live_unit, kept, added, removed,
                connected_count(lis.of(live)) if drops else 0, certpair.before_rollback(*cert_folder(mode)))


def rollback(b: Back) -> rec.Record:
    """Root for sesman, the user for user-unit: the kept version back, the newer one kept in its place.
    What can fail comes before the swap: the listener, then the undo and the re-apply."""
    kept = b.kept.record
    goback.alone(b.live.path)
    if b.warning:
        say(b.warning)
    if b.clients:
        previous.going_back_ok(b.clients)
    try:  # all that needs room on the disk, before the stop
        notes = previous.prepare_back(b.kept, b.live_bytes, b.live_unit, b.live)
        unit_new = b.units / (b.unit + NEW)
        unit_new.write_bytes(b.kept.service)
        os.chmod(unit_new, 0o644)
    except OSError as e:
        (b.units / (b.unit + NEW)).unlink(missing_ok=True)
        raise Stop(f"{e}\n{previous.NOTHING}") from e
    say(f"== Stopping the server and bringing back FreeRDP {kept.server_version} (kit {kept.kit_release})…")
    clients = shadow_clients() if b.mode == "sesman" else {}
    run([*_systemd(b.scope), "stop", b.unit], check=False)
    was, now = lis.of(b.live), lis.of(kept)
    if was != now:
        _remove_socket(was.socket)
        why = busy(now)
        if why:
            unit_new.unlink()
            shutil.rmtree(notes)
            run([*_systemd(b.scope), "start", b.unit], check=False)
            raise Stop(f"{why}: the kept version listens there. Stop that one, then {TOOL} rollback again.\n"
                       f"{previous.NOTHING}")
    for item in reversed(b.added):
        say(f"== Undoing what the update added: {item_text(item)}")
        undo(item, b.live, False)
    reapply(b)  # before the server starts: it opens "FreeRDP Camera" at its start
    previous.swap(b.opt, b.kept.server)
    os.replace(unit_new, b.units / b.unit)
    since = b.kept.since.split(" ")[0] or "?"
    previous.write_back(b.kept, notes, b.live.path)
    say(f"== Your saved choices from {since} are back. FreeRDP {b.live.server_version} is kept: `{TOOL} rollback` "
        "again brings it back.")
    if b.mode == "sesman":
        with _started_after(b.scope, b.unit):
            stop_idle_shadows(clients=clients)
    _start(b.scope, b.unit, b.mode, now)
    say(f"== The server is running, listening on {now.text()}.")
    if any(i["kind"] == "camera-file" for i in b.removed):
        say(f"The camera was turned on again; check it with `{TOOL} doctor`.")
    if any(i["kind"] == "usb-file" for i in b.removed):  # the product owner's words (C10)
        say(f"USB from clients is on again; check it with `{TOOL} doctor`.")
    restored = rec.load(record_dir(b.mode))
    assert restored
    try:
        gw.follow(restored)
    except (OSError, Stop) as e:
        say(f"== The web gateway: {e}")
    return restored


def reapply(b: Back) -> None:
    """What the update took away, put back with install's own functions (the release manager,
    2026-12-02), on a copy of the kept record: the record itself comes back byte for byte after."""
    if not b.removed:
        return
    scratch = previous.kept_record(b.kept.record_bytes)
    scratch.path = b.kept.folder / "reapply.json"
    kinds = {i["kind"] for i in b.removed}
    for item in b.removed:
        if item["kind"] == "dropin-moved":
            path, aside = Path(item["path"]), Path(item["aside"])
            if path.exists() and not aside.exists():
                say(f"== Putting back what the update had turned off: {path} moved aside again")
                path.rename(aside)
    if "camera-file" in kinds or any(i["kind"] == "member" and i.get("group") == cam.GROUP for i in b.removed):
        user = next((i["user"] for i in scratch.items if i["kind"] == "member" and i.get("group") == cam.GROUP),
                    None)
        say("== Putting back what the update had turned off: the camera")
        cam.enable(scratch, user, drive.distro(), scratch.kit_release)
    if any(usbhost.is_ours(i) for i in b.removed):
        user = next((i["user"] for i in scratch.items if i["kind"] == "member" and i.get("group") == usbhost.GROUP),
                    None)
        say("== Putting back what the update had turned off: USB from clients")
        usbhost.enable(scratch, user, drive.distro())
    for item in b.removed:
        if item["kind"] == "group" and item["name"] in (HEADLESS, lis.SOCKET_GROUP):
            try:
                grp.getgrnam(item["name"])
            except KeyError:
                say(f"== Putting back what the update had turned off: {item_text(item)}")
                run(["groupadd", item["name"]])
    for item in b.removed:
        if item["kind"] == "member" and (item.get("group") in (HEADLESS, lis.SOCKET_GROUP) or item.get("gpu")) \
                and item["user"] not in _group_members(item["group"]):
            say(f"== Putting back what the update had turned off: {item_text(item)}")
            run(["usermod", "-aG", item["group"], item["user"]])
    for item in b.removed:  # rollback towards a version that had the user on the pre-start list
        if item["kind"] == pre.KIND:
            say(f"== Putting back what the update had turned off: {item_text(item)}")
            pre.add(item["user"], Path(item["path"]))
    if fw.KIND in kinds:
        say("== Putting back what the update had turned off: the firewall rule")
        fw.open_port(scratch, lis.of(scratch), scratch.udp, scratch.quic)
    scratch.path.unlink(missing_ok=True)


def item_text(item: dict) -> str:
    kind = item["kind"]
    if kind == "member":
        return f"{item['user']} in the group {item['group']}"
    if kind == "group":
        return f"the group {item['name']}"
    if kind == "camera-file":
        return f"the camera ({item['path']})"
    if kind == "usb-file":
        return f"USB from clients ({item['path']})"
    if kind == fw.KIND:
        return f"the firewall rule ({item['tool']})"
    if kind == "dropin-moved":
        return f"{item['path']} moved aside"
    if kind == pre.KIND:
        return f"{item['user']} on the pre-start list {item['path']}"
    return item.get("path") or item.get("name") or kind


def describe_back(b: Back) -> list[str]:
    """rollback --dry-run, in the dry run's headings."""
    kept = b.kept.record
    out = [BACK_FIRST, "",
           f"1. Server: FreeRDP {b.live.server_version} (kit {b.live.kit_release}) → {kept.server_version} "
           f"(kit {kept.kit_release})", *previous.tree_lines(b.opt, b.kept.server),
           "", "2. The service's settings (its command line)", f"   {b.units / b.unit}",
           *unit_diff(b.live_unit, b.kept.service.decode("utf-8", "replace"), b.unit),
           "", "3. Setting files beside the service"]
    moved = [i for i in (*b.added, *b.removed) if i["kind"] == "dropin-moved"]
    out += [f"   {Path(i['path'])}: " + ("put back in place" if i in b.added else "moved aside again")
            for i in moved] or ["   no change"]
    since = b.kept.since.split(" ")[0] or "?"
    out += ["", "4. Your saved choices", *previous.back_choices(*b.reach(), since)]
    out += ["", "5. Other changes (groups, camera, firewall)"]
    others = [i for i in (*b.added, *b.removed) if i["kind"] != "dropin-moved"]
    out += [f"   Undoing what the update added: {item_text(i)}" for i in others if i in b.added]
    out += [f"   Putting back what the update had turned off: {item_text(i)}" for i in others if i in b.removed]
    if not others:
        out.append("   none")
    out += ["", "6. Connected clients and sessions", f"   restarts {b.unit}"]
    if b.clients:
        out.append(f"   {previous.clients_now(b.clients)}")
    out += [f"   {UNTOUCHED}", f"   {DRY_NOW}", "", "7. The way back",
            f"   FreeRDP {b.live.server_version} is kept: `{TOOL} rollback` again brings it back.", "", DRY_LAST]
    return out


def remove_previous(mode: str) -> list[str]:
    """Uninstall's last step: the kept version and its notes."""
    if mode not in ("sesman", "user-unit"):
        return []
    goback.alone(record_dir(mode) / "install.json")  # first: beside an update nothing is removed, its guard neither
    goback.sweep(record_dir(mode) / "install.json")
    return [*gw.sweep(mode), *previous.remove(record_dir(mode), OPT if mode == "sesman" else user_opt())]


def kept_check(record: rec.Record) -> Check | None:
    """doctor: the version kept for the way back."""
    opt = OPT if record.mode == "sesman" else user_opt()
    kept, _ = previous.load(record_dir(record.mode), opt)
    if not kept or (kept.live_server, kept.live_kit) != (record.server_version, record.kit_release) \
            or previous.whole(kept):
        return None
    return Check("previous", INFO, previous.doctor_text(kept))


def selinux_enabled() -> bool:
    return bool(which("selinuxenabled")) and run(
        ["selinuxenabled"], check=False, quiet=True).returncode == 0


def relabel(path: Path) -> None:
    """The SELinux policy's own labels on what install copied (bin_t for /opt/*/bin), where
    SELinux is on; nothing to do, and nothing said, where it is not."""
    if not selinux_enabled() or not which("restorecon"):
        return
    run(["restorecon", "-R", str(path)], check=False, quiet=True)


def selinux_type(path: Path) -> str:
    """The type in a file's SELinux label (bin_t), or "" when it has none or SELinux is off."""
    try:
        label = os.getxattr(path, "security.selinux")
    except (OSError, AttributeError):  # no label; os.getxattr is Linux only
        return ""
    parts = label.rstrip(b"\0").decode("utf-8", "replace").split(":")
    return parts[2] if len(parts) > 2 else ""


def _selinux(binary: Path) -> Check | None:
    """The session manager runs under systemd (init_t), which may not run a file labelled for a
    home folder: an install by rdp-kit-server 20261130.1 and older copied the uv cache's label."""
    if not selinux_enabled():
        return None
    kind = selinux_type(binary)
    if not kind:
        return None
    if kind.endswith("_home_t"):
        return Check("selinux", FIX, f"{binary} carries the SELinux label {kind} (copied from a home "
                     "folder): systemd may not run it", f"sudo restorecon -R {OPT}")
    return Check("selinux", OK, f"SELinux: the server is labelled {kind}")


XRDP_INI = Path("/etc/xrdp/xrdp.ini")
XRDP_UNITS = ("xrdp.service", "xrdp-sesman.service")  # the same names on Debian and Fedora


def xrdp_listener(ini: str | None = None) -> str:
    """Where xrdp listens, from [Globals] port= in xrdp.ini ("port 3389", or a socket's
    address as written); xrdp's own default when it can't be read."""
    if ini is None:
        try:
            ini = XRDP_INI.read_text(encoding="utf-8", errors="replace")
        except OSError:
            ini = ""
    section, value = "", ""
    for line in ini.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
        elif section == "globals" and "=" in line and not line.startswith((";", "#")):
            key, _, val = line.partition("=")
            if key.strip().lower() == "port":
                value = val.strip()
    if not value:
        return "port 3389"
    if match := re.fullmatch(r"(?:tcp6?://)?(?:(?:\[[^\]]*\]|[^:/\s]*):)?(\d+)", value):
        return f"port {match[1]}"
    return value


def _xrdp() -> Check | None:
    """xrdp can run beside this server (another port): an info line for whoever moves from it,
    never a fix. Running: its units are active, or xrdp holds port 3389 (seen with root)."""
    states = run(["systemctl", "is-active", *XRDP_UNITS], check=False, quiet=True).stdout.split()
    held = '"xrdp"' in run(["ss", "-Hltnp", "sport = :3389"], check=False, quiet=True).stdout
    if "active" not in states and not held:
        return None
    where = "port 3389" if held else xrdp_listener()
    return Check("xrdp", INFO, f'xrdp is running on {where}; it can stay beside this server '
                 '(see "Moving from xrdp")')


def _wait_listen(listen: lis.Listen, seconds: float) -> bool:
    if not listen.socket:
        return wait_listens(listen.port, seconds, host=listen.probe_host())
    import time

    end = time.monotonic() + seconds
    while lis.probe_socket(listen.socket) != lis.ANSWERS:
        if time.monotonic() > end:
            return False
        time.sleep(0.5)
    return True


def _add_socket_group(record: rec.Record, user: str | None) -> None:
    """The group that may open the socket (made when missing, recorded), and the user who ran
    install in it (the sudo user, never root): who may reach the login screen; the login
    still asks for the account's password."""
    group = lis.SOCKET_GROUP
    try:
        grp.getgrnam(group)
    except KeyError:
        run(["groupadd", group])
        record.add("group", name=group)
    if not user or user == "root":
        return
    if user not in grp.getgrnam(group).gr_mem:
        run(["usermod", "-aG", group, user])
        record.add("member", group=group, user=user)
        say(f'Added {user} to the group {group}: log in again (or run "newgrp {group}") to use it '
            "in this terminal; a new SSH login has it already.")


def allow(record: rec.Record, user: str) -> None:
    """`allow <user>` (C10), as root: the user may open the session manager's socket (its group),
    recorded so uninstall takes them out before the group goes. The login still asks for the
    account's password."""
    try:
        pwd.getpwnam(user)
    except KeyError as e:
        raise Stop(f"there's no user {user!r} on this computer") from e
    group = lis.SOCKET_GROUP
    if user in _group_members(group):
        say(f"{user} is allowed already (in the group {group}).")
        return
    run(["usermod", "-aG", group, user])
    if not any(i["kind"] == "member" and i.get("user") == user and i.get("group") == group for i in record.items):
        record.add("member", group=group, user=user)
    say(f"== {user} may connect now (the group {group}): {user} must log out and in again first, since a "
        "group counts from the next login.")


def deny(record: rec.Record, user: str) -> None:
    """`deny <user>` (C10), as root: out of the socket's group, and out of the record."""
    group = lis.SOCKET_GROUP
    if user not in _group_members(group):
        say(f"{user} isn't allowed now (not in the group {group}): nothing to do.")
        return
    run(["gpasswd", "-d", user, group], check=False)
    record.items = [i for i in record.items
                    if not (i["kind"] == "member" and i.get("user") == user and i.get("group") == group)]
    record.save()
    say(f"== {user} may no longer connect (out of the group {group}); a session open now goes on until it ends.")


def _remove_socket(path: str) -> None:
    """A socket the server left behind (never anything else at that path)."""
    if not path:
        return
    try:
        if stat.S_ISSOCK(os.lstat(path).st_mode):
            os.unlink(path)
            say(f"== removed the socket {path}")
    except FileNotFoundError:
        pass
    except OSError as e:
        say(f"   could not remove the socket {path}: {e}")


def cert_folder(mode: str, user: str | None = None) -> tuple[Path | None, bool]:
    """The folder with the certificate and key of the person who installs, and whether we are that person. Behind
    the session manager every user's server has a pair of its own: root looks at this one person's only."""
    if mode == "user-unit" or os.geteuid() != 0:
        return certpair.config_folder(Path.home()), True
    home = _home(user or os.environ.get("SUDO_USER"))
    return (certpair.config_folder(home) if home else None), False


def _home(user: str | None) -> Path | None:
    if not user or user == "root":
        return None
    try:
        return Path(pwd.getpwnam(user).pw_dir)
    except KeyError:
        return None


def _add_headless(record: rec.Record, user: str) -> None:
    try:
        group = grp.getgrnam(HEADLESS)
    except KeyError:
        run(["groupadd", HEADLESS])
        record.add("group", name=HEADLESS)
        group = grp.getgrnam(HEADLESS)
    if user not in group.gr_mem:
        run(["usermod", "-aG", HEADLESS, user])
        record.add("member", group=HEADLESS, user=user)


def render_group() -> str | None:
    """The group that may open the GPU's render node (render on most systems), or None: no GPU,
    or a node every user may open already."""
    try:
        st = RENDER_NODE.stat()
    except OSError:
        return None
    if st.st_mode & 0o006 == 0o006:
        return None
    try:
        return grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        return None


def render_joins(headless_user: str | None, for_user: str | None) -> tuple[str | None, list[str]]:
    """The render node's group and who install adds to it (the release manager, 2026-12-03): each
    member of the group freerdp-headless (with the one this install adds) and the user who ran
    install, who aren't in it yet; their servers encode on the GPU then (VA-API: AV1, and HEVC
    4:2:0 since FreeRDP release-20261203.11), not in software."""
    group = render_group()
    if not group:
        return None, []
    have = set(_group_members(group))
    users: list[str] = []
    for user in (*_group_members(HEADLESS), headless_user, for_user):
        if user and user != "root" and user not in have and user not in users:
            users.append(user)
    return group, users


def _add_render(record: rec.Record, group: str, users: list[str]) -> None:
    """Each user into the render node's group, recorded (gpu: the node) so uninstall takes out only
    the users install put in; the group itself is the system's, never made or removed here."""
    for user in users:
        if user in _group_members(group):
            continue
        run(["usermod", "-aG", group, user])
        record.add("member", group=group, user=user, gpu=str(RENDER_NODE))
        say(f"== added {user} to the group {group}, for the GPU's video encoders ({RENDER_NODE}): "
            f"it counts once {user} signs out completely (or at the next restart)")


def render_checks(me: str, sesman: bool) -> list[Check]:
    """doctor: a user whose server can't open the render node encodes in software (the VA-API
    encoders say why in the server's log); for the session manager, each freerdp-headless member
    too."""
    group = render_group()
    if not group:
        return []
    out = []
    if me and not os.access(RENDER_NODE, os.R_OK | os.W_OK):
        if me in _group_members(group):
            out.append(Check("gpu", INFO, f"you were added to the group {group}; this login doesn't have it "
                             "yet: video is encoded in software until then", "sign out completely and in again"))
        else:
            out.append(Check("gpu", INFO, f"{me} can't open {RENDER_NODE} (its group: {group}): video is "
                             "encoded in software, not on the GPU",
                             f'sudo usermod -aG {group} "$USER", then sign out completely and in again'))
    if sesman:
        have = _group_members(group)
        missing = [u for u in _group_members(HEADLESS) if u != me and u not in have]
        if missing:
            out.append(Check("gpu", INFO, f"not in the group {group}: {', '.join(missing)} ({HEADLESS}); "
                             "their headless sessions encode video in software, not on the GPU",
                             "; ".join(f"sudo usermod -aG {group} {u}" for u in missing)))
    return out


# --- uninstall ---------------------------------------------------------------------------


def undo(item: dict, record: rec.Record, end_sessions: bool) -> None:
    kind = item["kind"]
    if kind == "unit":
        scope = item["scope"]
        say(f"== stopping {item['name']}")
        run([*_systemd(scope), "disable", "--now", item["name"]], check=False)
        if item["name"] == SESMAN:
            _stop_sesman_children(end_sessions)
            _remove_socket(record.socket)
        if scope == "user":  # enable made graphical-session.target.wants/; disable leaves it
            for wants in user_units().glob("*.wants"):
                try:
                    wants.rmdir()
                except OSError:
                    pass
    elif kind == "file":
        path = Path(item["path"])
        if path.exists():
            say(f"== removing {path}")
            path.unlink()
        scope = "user" if record.mode == "user-unit" else "system"
        run([*_systemd(scope), "daemon-reload"], check=False)
        run([*_systemd(scope), "reset-failed"], check=False, quiet=True)
    elif kind == fw.KIND:
        fw.undo(item)
    elif kind == "camera-file":
        cam.undo_file(Path(item["path"]))
    elif kind == "usb-file":
        usbhost.undo_file(Path(item["path"]))
    elif kind == pre.KIND:
        if pre.undo(item):
            say(f"== {item['user']} taken off the pre-start list {item['path']}")
    elif kind == "dropin-moved":
        path, aside = Path(item["path"]), Path(item["aside"])
        if aside.exists() and not path.exists():
            aside.rename(path)
            say(f"== put back {path}")
    elif kind == "dir":
        if remove_tree(Path(item["path"])):
            say(f"== removed {item['path']}")
    elif kind in ("emptydir", "state"):
        said = rec.undo_state(kind, Path(item["path"]))
        if said:
            say(said)
    elif kind == "member":
        run(["gpasswd", "-d", item["user"], item["group"]], check=False)
        say(f"== removed {item['user']} from the group {item['group']}")
    elif kind == "group":
        members = _group_members(item["name"])
        if members:
            say(f"   kept the group {item['name']}: other users are still in it ({', '.join(members)})")
        else:
            run(["groupdel", item["name"]], check=False)
            say(f"== removed the group {item['name']} (no members left)")
    else:
        say(f"   (unknown item {kind}: left alone)")


def _group_members(name: str) -> list[str]:
    try:
        return list(grp.getgrnam(name).gr_mem)
    except KeyError:
        return []


# a user's shadow servers, one for each desktop: -gnome, -plasma, -sway, -soul
SHADOW_UNITS = "freerdp-sesman-shadow*"
PROC_NET_UNIX = Path("/proc/net/unix")
RUN_USER = Path("/run/user")
CONNECTED = "03"  # SS_CONNECTED in /proc/net/unix's St column (a listener is 01)
LISTENS, LISTENER = "00010000", "01"  # its flags (__SO_ACCEPTCON) and state for a socket that listens


def shadow_sockets(uid_dir: Path) -> list[Path]:
    """The sockets of a user's shadow servers in /run/user/<uid>, where the session manager relays: <unit>.sock."""
    return sorted(uid_dir.glob(f"{SHADOW_UNITS}.sock"))


def unix_connected(path: str, table: str | None = None) -> int:
    """How many connections the socket at `path` has accepted and still holds: the entries of
    /proc/net/unix under that path in state 03 (the accepted ends; the listener itself is 01)."""
    if table is None:
        try:
            table = PROC_NET_UNIX.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return 0
    count = 0
    for line in table.splitlines()[1:]:
        fields = line.split(None, 7)
        if len(fields) == 8 and fields[7] == path and fields[5] == CONNECTED:
            count += 1
    return count


def unix_listens(path: str) -> bool:
    """A server listens on the socket at `path` (a pattern) now (the kernel's list: the file alone may be a stopped one's)."""
    try:
        table = PROC_NET_UNIX.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    fields = [line.split(None, 7) for line in table.splitlines()[1:]]
    return any(len(f) == 8 and fnmatchcase(f[7], path) and f[3] == LISTENS and f[5] == LISTENER for f in fields)


PROC = Path("/proc")
STATS_FRESH_MS = 60_000  # a client reports every 5 s; one that left stays in the last line until the next


def _connect_as_owner(s: socket.socket, sock: Path) -> None:
    """The server answers its own user only, not even root (shadow_stats_ipc.c, same_user: the effective user at
    the connect): root's step connects as that user."""
    me = os.geteuid()
    owner = sock.stat().st_uid if me == 0 else me
    if owner != me:
        os.seteuid(owner)
    try:
        s.connect(str(sock))
    finally:
        if owner != me:
            os.seteuid(me)


def stats_clients(sock: Path, timeout: float = 1.0) -> list[dict] | None:
    """The clients a shadow server names on its statistics socket (shadow_stats_ipc.h: a reader gets the newest
    line at once). [] too when it has no line yet: nobody was connected for 5 s since it started. None when it
    can't be read."""
    data = b""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(timeout)
            _connect_as_owner(s, sock)
            deadline = time.monotonic() + 5 * timeout  # a server that drips its line must not hold up root's step
            while b"\n" not in data and len(data) < 1 << 20 and time.monotonic() < deadline:
                try:
                    part = s.recv(65536)
                except TimeoutError:
                    if data:
                        return None
                    return []
                if not part:
                    break
                data += part
        clients = json.loads(data.split(b"\n", 1)[0])["clients"]
        now = time.time() * 1000
        return [c for c in clients if now - (c.get("time_ms") or 0) < STATS_FRESH_MS]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


def _shadow_processes(argument: str) -> list[tuple[int, str, bool]]:
    """The running shadow servers started with `argument` (a pattern): pid, the argument itself, takes QUIC."""
    found = []
    for line in PROC.glob("[0-9]*/cmdline"):
        try:
            words = [a.decode(errors="replace") for a in line.read_bytes().split(b"\0")]
        except OSError:  # gone meanwhile
            continue
        mine = next((w for w in words if fnmatchcase(w, argument)), None)
        if mine is not None and "freerdp-shadow" in words[0]:
            forms = [m for w in words for m in [qc.CLI_OPTION.fullmatch(f" {w}")] if m]
            found.append((int(line.parent.name), mine, bool(forms) and forms[-1][1] != "-" and forms[-1][2] != "off"))
    return sorted(found)


def _quic_of(argument: str, table: str | None = None) -> previous.Clients:
    """The QUIC clients of the running shadow servers that were started with `argument` (a pattern; another server
    of the same user is not ours). A TCP client has a peer in the statistics, or, behind the session manager, a
    connected end of the server's own socket: the rest came over QUIC. A server that takes QUIC and can't be asked
    (no statistics socket, another user's) makes the count unsure."""
    count = previous.Clients()
    for pid, mine, quic in _shadow_processes(argument):
        named = None
        for uid_dir in sorted(RUN_USER.glob("[0-9]*")):
            sock = uid_dir / f"freerdp-shadow-{pid}.stats.sock"
            try:
                sock.stat()
            except OSError:  # not there, or another user's folder
                continue
            named = stats_clients(sock)
            break
        if named is None:
            count = previous.Clients(count, count.unsure or quic)
            continue
        here = len([c for c in named if not c.get("peer")])
        if here and mine.startswith("/ipc-socket:"):  # each server's own socket: a user can have several servers
            here = max(0, here - unix_connected(mine.split(":", 1)[1], table))
        count = count.plus(here)
    return count


def quic_connected(listen: lis.Listen) -> previous.Clients:
    """How many clients are connected over QUIC now. `ss` can't tell: they share one UDP port."""
    count = _quic_of(f"/ipc-socket:{RUN_USER}/[0-9]*/{SHADOW_UNITS}.sock")
    return count.plus(_quic_of(f"/port:{listen.port}"))


def clients_of(sock: Path, table: str | None = None) -> previous.Clients:
    """The clients of one user's shadow server behind the session manager, whatever way they came: the one place
    that says whether it is in use (true when it can't be told)."""
    return _quic_of(f"/ipc-socket:{sock}", table).plus(unix_connected(str(sock), table))


def shadow_clients() -> dict[Path, previous.Clients]:
    """clients_of each user's shadow server. Asked before the session manager stops: the stop cuts them all off."""
    found: dict[Path, previous.Clients] = {}
    for uid_dir in sorted(RUN_USER.glob("[0-9]*")):
        try:
            found.update({sock: clients_of(sock) for sock in shadow_sockets(uid_dir)})
        except OSError:  # another user's folder this process may not look into
            continue
    return found


RELAYS_END = 3.0  # seconds, for all users together


def stop_idle_shadows(table: str | None = None, why: str = "update",
                      clients: dict[Path, previous.Clients] | None = None) -> None:
    """After an update of the session manager: each user's shadow server is stopped, so the session manager
    starts it at the next connection with the new arguments (it starts them with the arguments it has at that
    moment). One that still has a client's relay (KillMode=process) keeps running. clients: shadow_clients() from
    before the stop, so that a server whose clients the stop cut off is never called idle; they were asked about
    before (disconnect_ok, restarting_ok, going_back_ok). The users' desktops aren't touched.

    Called while the session manager is stopped: at its start it hands QUIC to the user's server that
    runs then, and looks again only 10 s later. One stopped after that start left browsers without a
    server for those 10 s. Nobody can log in meanwhile, so the wait below is one for all users."""
    servers: list[tuple[str, Path]] = []
    for uid_dir in sorted(RUN_USER.glob("[0-9]*")):
        try:
            socks = shadow_sockets(uid_dir)
            if not socks:
                continue
        except OSError:  # another user's folder this process may not look into
            continue
        try:
            name = pwd.getpwuid(int(uid_dir.name)).pw_name
        except (KeyError, ValueError):
            continue
        servers += [(name, sock) for sock in socks]
    # the relays the stop killed: their ends close within a moment (KillMode=process keeps them: no end comes)
    deadline = time.monotonic() + RELAYS_END
    while table is None and any(unix_connected(str(sock)) for _, sock in servers) and time.monotonic() < deadline:
        time.sleep(0.5)
    for name, sock in servers:
        busy = unix_connected(str(sock), table)
        if busy and why == "restart":  # the product owner's words (status/restart 12)
            say(f"== {name}'s shadow server is in use: its client was disconnected for a moment and the session "
                f"stays; that server keeps its old settings until {name} signs out.")
            continue
        if busy:
            say(f"== {name}'s shadow server had a client: the {why} disconnected it for a moment (the session "
                f"stays); this server keeps its old settings until it starts again (after {name} signs out).")
            continue
        out = run(["systemctl", "--user", f"--machine={name}@.host", "stop", f"{sock.stem}.service"],
                  check=False, quiet=True, timeout=10)  # one user's hanging systemd must not keep everybody out
        had = (clients or {}).get(sock)
        if out.returncode == 0 and had:
            say((f"== {name}'s shadow server was in use" if int(had) else
                 f"== Can't tell whether {name}'s shadow server was in use")
                + ": stopped (the session stays); it starts with the new settings at the next connection.")
        elif out.returncode == 0:
            say(f"== {name}'s shadow server was idle: stopped; it starts with the new settings at the next "
                "connection." if why == "restart" else
                f"== {name}'s shadow server had no client: stopped, it starts with the new settings at the "
                "next connection")


BESIDE = ("sway", "soul")  # the desktops that run beside another one


def stop_other_shadows(word: str) -> bool:
    """`desktop <word>`: only one shadow server at a time serves QUIC, so the one of another desktop would go on
    answering an app that comes over QUIC. Its own user stops it; the desktop itself stays. Said back: whether one
    was stopped. One of GNOME or Plasma goes only for a desktop that starts beside it."""
    stopped = False
    for sock in shadow_sockets(RUN_USER / str(os.getuid())):
        name = sock.stem.rsplit("-", 1)[-1]
        if name == word or (word not in BESIDE and name not in BESIDE) or not unix_listens(str(sock)):
            continue
        out = run(["systemctl", "--user", "stop", f"{sock.stem}.service"], check=False, quiet=True, timeout=20)
        stopped = stopped or out.returncode == 0
    return stopped


def _stop_sesman_children(end_sessions: bool) -> None:
    """What the session manager started: each user's shadow server (it shares a screen, so it
    always stops) and the headless GNOME sessions (with the users' open work in them)."""
    for uid_dir in Path("/run/user").glob("[0-9]*"):
        try:
            name = pwd.getpwuid(int(uid_dir.name)).pw_name
        except (KeyError, ValueError):
            continue
        run(["systemctl", "--user", f"--machine={name}@.host", "stop",
             f"{SHADOW_UNITS}.service"], check=False, quiet=True)
    listed = run(["systemctl", "list-units", "--all", "--plain", "--no-legend",
                  "freerdp-sesman-gnome-*"], check=False, quiet=True).stdout
    sessions = [line.split()[0] for line in listed.splitlines() if line.split()]
    if sessions and end_sessions:
        for unit in sessions:
            run(["systemctl", "stop", unit], check=False)
            say(f"== ended the headless session {unit}")
    elif sessions:
        say("   headless GNOME sessions are still running, with their users' work in them: "
            + ", ".join(sessions))
        say("   end them yourself (sudo systemctl stop <unit>), or run "
            f"{TOOL} uninstall --end-sessions")
    if SESMAN_RUN.exists() and (end_sessions or not sessions):
        shutil.rmtree(SESMAN_RUN, ignore_errors=True)


# --- doctor ------------------------------------------------------------------------------


def running_check(record: rec.Record, active: str, enabled: str) -> Check:
    """R2 (the product owner's words, item 9): the server in status's words, the unit only in the fix."""
    sesman = record.mode == "sesman"
    unit = SESMAN if sesman else USER_UNIT
    starts = "starts with the computer" if sesman else "starts when you sign in"  # the product owner's words
    if active == "active" and enabled in ("enabled", "enabled-runtime", "static", "alias", "indirect"):
        return Check("running", OK, f"the server is running {previous.MODE_NAMES[record.mode]}, and {starts}")
    if active == "active":
        return Check("running", WARN, f"the server is running, but won't {starts.replace('starts', 'start')}",
                     f"{TOOL} install")
    log = (f"sudo journalctl -u {unit.removesuffix('.service')} -n 50" if sesman
           else f"journalctl --user -u {unit.removesuffix('.service')} -n 50")
    return Check("running", FIX, "the server is stopped", f"{TOOL} restart   (why it stopped: {log})")


@dataclass
class Web:
    """What `link` and the end of install need of this install and one user's server, from the unit on disk."""
    host: str
    port: int  # QUIC's, 0 without WebTransport
    hashes: Path
    cert: Path
    setting: tuple[str, str] | None  # prestart.missing_setting: what the install left out
    desktop: bool  # one of the user's runs (the session manager looks for it; the user unit doesn't care)
    headless: bool
    sockets: Path | None  # the folder of the user's shadow servers' sockets, behind the session manager

    def ready(self) -> bool:
        """The certificates are there, and behind the session manager the user's server is up."""
        return wt.made(self.hashes, self.cert) and (
            self.sockets is None or unix_listens(f"{self.sockets}/{SHADOW_UNITS}.sock"))

    def stands(self) -> tuple[str, str] | None:
        """What stands between a browser and this server until the user does something."""
        if not self.desktop and not self.ready():  # ready: a desktop's server runs, whatever the desktop is (Soul)
            from rdp_kit_server import desktop as choice

            return pre.missing_desktop(self.headless, wt.made(self.hashes, self.cert),
                                       choice.to_install(drive.distro()))
        return self.setting


def web_of(record: rec.Record, who: str) -> Web:
    sesman = record.mode == "sesman"
    unit = (SYSTEM_UNITS if sesman else user_units()) / (SESMAN if sesman else USER_UNIT)
    try:
        text = unit.read_text(encoding="utf-8")
    except OSError:
        text = None
    port = qc.port_of(text) if text is not None else record.quic
    if not wt.origins_of(text):
        port = 0  # QUIC without WebTransport
    # under `sudo rdp-kit-server install` the user's folder, not root's
    home = _home(who) if who != getpass.getuser() else None
    shadow = (home / ".config" if home else web_config_dirs(False)[0]) / "freerdp" / "shadow"
    setting, desktop, headless, sock = None, True, False, None
    if sesman:
        setting = pre.missing_setting(pre.users(), offers_udp(text) if text is not None else record.udp,
                                      bool(record.udp_off), who)
        headless = who in _group_members(HEADLESS)
        try:
            uid = pwd.getpwnam(who).pw_uid
        except KeyError:
            pass  # an account this computer can't look up: nothing more to say about it
        else:
            desktop = pre.desktop_runs(uid)
            sock = RUN_USER / str(uid)
    return Web(wt.host_of(text), port, shadow / "webtransport" / "hashes.json", shadow / "shadow.crt", setting,
               desktop, headless, sock)


def link(record: rec.Record, user: str) -> tuple[list[str], int]:
    """`link` (cli.py): what a FreeRDP Web page on any computer needs to reach this user's server, from the unit on
    disk (QUIC's port, the pages, the address browsers reach) and this user's FreeRDP folder (the WebTransport
    certificates' hashes.json, the TLS certificate shadow.crt that the shadow server presents), read-only. It waits
    for a server that is starting, and says at once what waiting can't bring."""
    me = getpass.getuser()
    if record.mode == "user-unit" and no_desktop_here(me):  # it starts with a desktop, and there is none
        where = lis.of(record)
        bind = where.bind if where.reachable() else "<an address browsers reach>"
        return ["No link yet. No desktop is running on this computer, and none is installed. Let the server start one "
                "for you:", f"  {TOOL} uninstall", f"  {TOOL} install --mode headless --bind {bind} --enable-quic"], 1
    web = web_of(record, me)
    if lis.of(record).local() and not (web.port and web.host) and gw.usable(record):  # the browser's way is SSH
        if record.mode != "sesman":  # its server makes the certificate at its start
            wt.wait_for(web.cert.exists)
        return gw.link_lines(record, web.cert, user)
    return _link(web, user)[:2]


def no_desktop_here(user: str) -> bool:
    from rdp_kit_server import desktop as choice

    return choice.none_installed() and not pre.desktop_runs(pwd.getpwnam(user).pw_uid)


def _link(web: Web, user: str) -> tuple[list[str], int, tuple[str, str] | None]:
    stands = web.stands()
    if web.port and web.host and not stands and not wt.wait_for(web.ready) and wt.made(web.hashes, web.cert):
        stands = pre.NOT_UP
    return (*wt.link_lines(web.host, web.port, web.hashes, web.cert, user, stands=stands), stands)


def link_after_install(record: rec.Record, who: str, asked: bool) -> tuple[list[str], bool]:
    """The end of install with QUIC. asked: --enable-quic was typed: the link itself, or the reason and the one
    command. Otherwise only what the install lacks for a browser to be the first to connect; an update changes
    nothing by itself. -> (the lines, whether they end with a link that works now)"""
    web = web_of(record, who)
    if not (web.port and web.host):
        return [], False
    if not asked:
        return (["", web.setting[0], f"  {web.setting[1]}"], False) if web.setting else ([], False)
    lines, code, stands = _link(web, who)
    if code:
        return ["", *lines[next((i for i, line in enumerate(lines) if line.startswith("No link yet.")), 0):]], False
    before = [stands[0], *([f"  {stands[1]}"] if stands[1] else [])] if stands else []
    return ["", *before, wt.LINK_TITLE, lines[-1]], not stands

def doctor(record: rec.Record | None, bundled: Server | None) -> list[Check]:
    checks = []
    if not record:
        return checks
    sesman = record.mode == "sesman"
    unit = SESMAN if sesman else USER_UNIT
    opt = OPT if sesman else user_opt()
    cmd = ["systemctl"] if sesman else ["systemctl", "--user"]
    active = run([*cmd, "is-active", unit], check=False, quiet=True).stdout.strip()
    enabled = run([*cmd, "is-enabled", unit], check=False, quiet=True).stdout.strip()
    checks.append(running_check(record, active, enabled))
    checks.extend(certpair.doctor_checks(*cert_folder(record.mode)))
    if active == "active":
        checks.extend(waiting_checks(record))
    checks.append(_version(opt, record, bundled))
    if lacking := libraries.check(opt, drive.distro()):
        checks.append(lacking)
    if kept := kept_check(record):
        checks.append(kept)
    try:
        unit_text = ((SYSTEM_UNITS if sesman else user_units()) / unit).read_text(encoding="utf-8")
    except OSError:
        unit_text = None
    checks.extend(udp_checks(record, unit_text))
    quic_port = qc.port_of(unit_text) if unit_text is not None else record.quic
    checks.extend(qc.doctor_checks(lis.of(record), quic_port,
                                   fw.quic_hint(lis.of(record), quic_port) if quic_port else None,
                                   prestarted=prestarted_here(record, unit_text) if sesman else None))
    checks.extend(wt.doctor_checks(quic_port, wt.origins_of(unit_text), wt.stores(web_config_dirs(sesman)),
                                   host=wt.host_of(unit_text)))
    checks.extend(gw.checks(record))
    if sesman:
        checks.append(prestart_check(record, unit_text))
        checks.append(cc.doctor_check(cc.asked(unit_text) if unit_text is not None else cc.had(record),
                                      record.tcp_congestion))
    units = SYSTEM_UNITS if sesman else user_units()
    for path in pinning_dropins(units, unit):
        program = dropin_program(path)
        if program and not Path(program).exists():  # must-fix A: the server can't start with it now
            checks.append(Check("dropin", FIX, f"{doomed_text(path, program, False)}: the server can't start "
                                "with it", retire_hint(path, unit, sesman)))
        else:
            checks.append(Check("dropin", WARN, pinning_text(path), retire_hint(path, unit, sesman)))
    checks.append(Check("video", INFO, codecs.summary(codecs.of(record), "linux")))
    if sesman and (label := _selinux(opt / "bin" / "freerdp-shadow-sesman")):
        checks.append(label)

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    me = os.environ.get("USER") or ""
    if sesman:
        from rdp_kit_server import desktop as choice  # "desktop" below is the running one's name

        checks.extend(choice.doctor_checks(Path.home(), drive.distro()))
        checks.append(_session_check(choice.running(), desktop, me))
    else:
        target = run(["systemctl", "--user", "is-active", "graphical-session.target"],
                     check=False, quiet=True).stdout.strip()
        if target != "active":
            checks.append(Check(
                "session", INFO, "graphical-session.target is not active (Xfce, MATE, or no desktop now)",
                "from the desktop's autostart: systemctl --user import-environment DISPLAY XAUTHORITY "
                "&& systemctl --user start freerdp-shadow"))
        else:
            checks.append(Check("session", OK, "your desktop session starts it"))

    checks.append(cam.check(me, drive.distro(), record.kit_release if record else ""))
    checks.append(usbhost.check(list(record.usb) if record else [], me, drive.distro()))
    if sesman:  # each user who connected needs the group too (the product owner's D5)
        checks.extend(usbhost.others_missing(list(record.usb), shadow_users(), me))
    checks.append(_encoder(opt / "bin" / "freerdp-shadow-cli", me))
    checks.extend(render_checks(me, sesman))
    checks.extend(drive.checks(opt, Path.home()))  # the shadow server runs as this user
    kde = _udmabuf(Path.home(), me)
    if kde:
        checks.append(kde)
    xrdp = _xrdp()
    if xrdp:
        checks.append(xrdp)
    checks.append(_ssh())
    return checks


def _version(opt: Path, record: rec.Record, bundled: Server | None) -> Check:
    have = manifest_version(opt)
    if not have:
        return Check("version", FIX, f"{opt} has no server", f"{TOOL} install")
    if bundled and have != bundled.version:
        return Check("version", INFO, f"a newer server comes with this rdp-kit-server: {bundled.version} "
                     f"(kit {bundled.kit_release}), installed {have}",
                     f"{TOOL} install (it updates in place)")
    return Check("version", OK, f"the server is {have} (kit {record.kit_release})")


def prestarted_here(record: rec.Record, unit_text: str | None) -> bool:
    """The session manager pre-starts the shadow server of the user who runs doctor: they are on the
    pre-start list and it runs with --udp (which pre-start needs)."""
    udp = offers_udp(unit_text) if unit_text is not None else record.udp
    names = pre.users()
    return bool(udp and names and getpass.getuser() in names)


def prestart_check(record: rec.Record, unit_text: str | None) -> Check:
    """One line: who is on the session manager's pre-start list, and whether it runs with --udp (the unit's
    ExecStart= says it; the record when the unit can't be read)."""
    udp = offers_udp(unit_text) if unit_text is not None else record.udp
    status, text, fix = pre.doctor_line(pre.users(), udp)
    return Check("prestart", status, text, fix)


def udp_checks(record: rec.Record, unit_text: str | None) -> list[Check]:
    """Is UDP offered, and where: the unit's ExecStart= says it (the source of truth on disk),
    the record when the unit can't be read."""
    on = offers_udp(unit_text) if unit_text is not None else record.udp
    return lis.udp_checks(lis.of(record), on)


def _encoder(cli: Path, me: str = "") -> Check:
    """The encoder line from /codec-list, and under it why the GPU takes no H.264 or HEVC 4:2:0
    (the product owner's words, h264-vaapi-words v1, 1), from the server's own reasons."""
    if not cli.exists():
        return Check("encoder", OFF, "no server to ask")
    out = run([str(cli), "/codec-list"], check=False, quiet=True, timeout=20)
    text = (out.stdout + out.stderr).strip()
    return Check("encoder", OK, settings.encoders(av1=settings.codec_list_name(text),
                                                  hevc=settings.hevc_words(settings.codec_list_hevc(text))),
                 note=settings.gpu_hints(_floor(cli), me))


_FLOORS: dict[str, str] = {}  # one /encode-floor a run: doctor's settings line and encoder line share it


def _floor(cli: Path) -> str:
    if str(cli) not in _FLOORS:
        _FLOORS[str(cli)] = settings.encode_floor(cli)
    return _FLOORS[str(cli)]


def h264_here(record: rec.Record) -> bool | None:
    """Does the installed server encode H.264 here (the GPU's, VA-API)? None: it said nothing."""
    opt = OPT if record.mode == "sesman" else user_opt()
    reasons = settings.gpu_reasons(_floor(opt / "bin" / "freerdp-shadow-cli"))
    return reasons["H.264"] is None if "H.264" in reasons else None


def _ssh() -> Check:
    if listens(22):
        return Check("ssh", OK, "SSH server on port 22: ok (clients reach this server through it)")
    return Check("ssh", INFO, "no SSH server: clients can't reach this computer yet",
                 "Debian, Ubuntu: sudo apt install openssh-server; Fedora: sudo systemctl enable --now sshd")


DESKTOP_CHOICE = Path(".config") / "freerdp" / "sesman" / "desktop"  # in the user's home
UDMABUF = Path("/dev/udmabuf")


def camera_step(enable: bool, for_user: str | None) -> None:
    """--enable-camera / --disable-camera for a user-unit install: only the system part (the
    module's two files in /etc, loading it, the group video) runs with root rights, with a record
    of its own in /var/lib/rdp-kit-server/camera that uninstall takes back (C3, the product owner's
    v2: one sudo, never a refusal)."""
    folder = record_dir(CAMERA)
    had = rec.load(folder)
    record = had or rec.new(folder, mode=CAMERA, port=0, server_version="", kit_release="")
    if enable:
        cam.precheck(record.items, drive.distro())  # a refusal writes nothing, not even the record
        record.save()
        server = bundle.bundled()  # the server this kit brings (the user unit's)
        cam.enable(record, for_user, drive.distro(), server.kit_release if server else "")
        record.camera = True
        record.save()
    elif had:
        cam.disable(record, undo)
        if record.items:
            record.save()
        else:
            rec.remove(record)


def usb_step(allow: list[str], for_user: str | None) -> None:
    """--enable-usb / --disable-usb for a user-unit install: only the system part (the group, the
    udev rule, vhci-hcd) runs with root rights, with a record of its own in
    /var/lib/rdp-kit-server/usb that uninstall takes back (as camera_step); the unit's environment is
    the user unit's own install."""
    folder = record_dir(USB)
    had = rec.load(folder)
    record = had or rec.new(folder, mode=USB, port=0, server_version="", kit_release="")
    if allow:
        usbhost.precheck(record.items, drive.distro())  # a refusal writes nothing, not even the record
        record.save()
        usbhost.enable(record, for_user, drive.distro())
        record.usb = list(allow)
        record.save()
    elif had:
        usbhost.disable(record, undo)
        if record.items:
            record.save()
        else:
            rec.remove(record)


def firewall_step(listen: lis.Listen, udp: bool, quic: int = 0) -> None:
    """A user-unit install's --open-firewall (the user's explicit ask, so the tool does it: the
    release manager, 2026-12-01): only the firewall part runs with root rights, after the
    install, with a record of its own that uninstall takes back."""
    folder = record_dir(FIREWALL)
    record = rec.load(folder) or rec.new(folder, mode=FIREWALL, port=listen.port, server_version="",
                                         kit_release="")
    record.save()
    try:
        fw.open_port(record, listen, udp, quic)
    finally:
        if not record.items:
            rec.remove(record)


def _udmabuf(home: Path, me: str) -> Check | None:
    """KDE Plasma without a GPU draws through /dev/udmabuf (KWin in software), so the user must be
    able to open it; most often it belongs to a group (kvm) the user isn't in. Said when Plasma is
    what this user gets: chosen for the session manager, or the desktop they're on."""
    try:
        chosen = (home / DESKTOP_CHOICE).read_text(encoding="utf-8").strip().lower()
    except OSError:
        chosen = ""
    if chosen != "plasma" and "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        return None
    try:
        st = UDMABUF.stat()
    except OSError:
        return None
    if os.access(UDMABUF, os.R_OK | os.W_OK):
        return None
    try:
        group = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        group = str(st.st_gid)
    return Check("udmabuf", INFO, f"KDE Plasma without a GPU draws through {UDMABUF}, which {me or 'your user'} "
                 f"can't open (its group: {group})", f'sudo usermod -aG {group} "$USER", then sign out completely '
                 "and in again")


def install_hints(record: rec.Record) -> list[Check]:
    """What install says after it's done, for what matters on this computer and isn't ready yet:
    the shared drives' needs (fuse3: they're on by default), KDE's /dev/udmabuf when Plasma is
    the desktop, the camera when --enable-camera asked for it. Each with its exact command (the
    owner's rule: the tool gives the hint, with sudo, when it matters; never "see the README").
    Runs as the user who installed (after the part with root rights)."""
    me = os.environ.get("USER") or ""
    opt = OPT if record.mode == "sesman" else user_opt()
    hints = [c for c in drive.checks(opt, Path.home()) if c.status != OK and c.fix]
    if lacking := libraries.check(opt, drive.distro()):  # first: without them no desktop starts
        hints.insert(0, lacking)
    if record.mode == "sesman" and me in _group_members(HEADLESS):
        from rdp_kit_server import desktop as choice

        if first := choice.to_install(drive.distro()):
            hints.insert(0, Check("desktop", INFO, "no desktop is installed here, so your first connection can't start "
                                  "one", "\n      ".join(first)))
    kde = _udmabuf(Path.home(), me)
    if kde:
        hints.append(kde)
    if record.camera:
        camera = cam.check(me, drive.distro(), record.kit_release)
        if camera.status != OK:
            hints.append(camera)
    if record.usb:
        usb = usbhost.check(list(record.usb), me, drive.distro())
        if usb.status != OK:
            hints.append(usb)
    return hints


def connect_lines(record: rec.Record) -> list[str]:
    from rdp_kit_server import CLIENT_HINT
    where = lis.of(record)
    lines = [f"To connect from another computer: ssh -L 13388:{where.ssh_target()} <user>@<this computer>,",
             f"then open 127.0.0.1:13388 in a client (e.g. {CLIENT_HINT}).",
             # where a browser comes in directly, link prints that way instead
             *(gw.connect_lines(record) if where.local() else [])]
    if where.socket:
        lines.append(f"Another user: {TOOL} allow <user> (then that user logs out and in again).")
    return lines
