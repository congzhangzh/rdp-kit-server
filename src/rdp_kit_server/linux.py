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

import grp
import os
import posixpath
import pwd
import re
import shutil
import stat
import time
from pathlib import Path

from rdp_kit_server import TOOL, codecs, drive
from rdp_kit_server import camera as cam
from rdp_kit_server import congestion as cc
from rdp_kit_server import firewall as fw
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server, manifest_version
from rdp_kit_server.checks import FIX, INFO, OFF, OK, WARN, Check
from rdp_kit_server.util import Stop, copy_server, listens, remove_tree, run, say, wait_listens

SESMAN = "freerdp-shadow-sesman.service"
USER_UNIT = "freerdp-shadow.service"
OPT = Path("/opt/freerdp-host")
SYSTEM_UNITS = Path("/etc/systemd/system")
HEADLESS = "freerdp-headless"
SESMAN_RUN = Path("/run/freerdp-sesman")
SITE_REMOVE = {
    "sesman": "sudo systemctl disable --now freerdp-shadow-sesman.service; "
              "sudo rm /etc/systemd/system/freerdp-shadow-sesman.service; sudo rm -r /opt/freerdp-host",
    "user-unit": "systemctl --user disable --now freerdp-shadow.service; "
                 "rm ~/.config/systemd/user/freerdp-shadow.service; rm -r ~/.local/opt/freerdp-host",
}


def user_opt() -> Path:
    return Path.home() / ".local" / "opt" / "freerdp-host"


def user_units() -> Path:
    config = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(config) / "systemd" / "user"


CAMERA = "camera"  # the record of --enable-camera's system part for a user-unit install (root's)
FIREWALL = "firewall"  # the same for its --open-firewall


def record_dir(mode: str) -> Path:
    if mode in (CAMERA, FIREWALL):
        return rec.system_dir() / mode
    return rec.system_dir() if mode == "sesman" else rec.user_dir()


def needs_admin(mode: str) -> bool:
    return mode in ("sesman", CAMERA, FIREWALL)


def why_admin(mode: str, port: int, headless_user: str | None) -> list[str]:
    why = [f"copy the server to {OPT}", f"add the system unit {SESMAN}"]
    if headless_user:
        why.append(f"let {headless_user} have a headless GNOME session (the group {HEADLESS})")
    return why + ["keep a record of what it added (so uninstall removes exactly that)"]

SESMAN_LISTEN = re.compile(r"--bind \S+ --port \d+")
CLI_LISTEN = re.compile(r"/bind-address:\S+ /port:\d+")
# RDP's UDP transport (MS-RDPEMT), opt-in (the release manager, 2026-11-30). The user unit's
# shadow server offers it with /multitransport and binds UDP on the address and port each
# client's TCP connection came in on, so it follows --bind/--port by itself. The session
# manager (Boss Cong, 2026-11-30) takes --udp: it owns UDP on its own --bind/--port and relays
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
    return on_exec(f"--bind {listen.bind} --port {listen.port}" if sesman
                   else f"/bind-address:{listen.bind} /port:{listen.port}")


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
            "--enable-/--disable- switches, --max-chroma, --max-bit-depth, --bind and --port have no effect")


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


def _pinning_dropin(record: rec.Record, path: Path, unit: str, system: bool) -> None:
    """A drop-in that sets ExecStart=: in a terminal, install asks to move it aside (the release
    manager, 2026-12-01), records the move, and uninstall puts it back; otherwise, or on "n",
    the hint, and the file stays as it is. Never moved without asking."""
    if asks():
        aside = path.with_name(path.name + DISABLED)
        if aside.exists():  # an earlier move, then a new pin: nothing is overwritten
            aside = path.with_name(f"{path.name}{DISABLED}-{time.strftime('%Y%m%d-%H%M%S')}")
        say(f"A drop-in {path} pins the server's arguments, so the switches would do nothing.")
        try:
            answer = input(f"Move it aside to {aside}? [Y/n] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer in ("", "y", "yes"):
            path.rename(aside)
            record.add("dropin-moved", path=str(path), aside=str(aside))
            say(f"== moved aside {path} (uninstall puts it back)")
            return
    say(f"!! {pinning_text(path)}. To retire it by hand, when no one is connected: "
        f"{retire_command(path, unit, system)}")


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
    return f"port {number}" if out.returncode == 0 and out.stdout.strip() else None


def connected_count(listen: lis.Listen) -> int:
    """How many clients are connected to this listener now: its socket's connected ends, or the
    established TCP connections on its port."""
    if listen.socket:
        return unix_connected(listen.socket)
    out = run(["ss", "-Htn", "state", "established", f"( sport = :{listen.port} )"], check=False, quiet=True)
    return len([line for line in out.stdout.splitlines() if line.strip()]) if out.returncode == 0 else 0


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
    text = (f"{count} client{'s' if many else ''} connected: updating disconnects {'them' if many else 'it'} for "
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


def sesman_has_udp(server: Path) -> bool:
    """The session manager the bundle carries relays UDP: its --help lists --udp (on stderr)."""
    out = run([str(server / "bin" / "freerdp-shadow-sesman"), "--help"], check=False, quiet=True,
              timeout=20)
    return re.search(r"(?<!\S)--udp(?!\S)", out.stdout + out.stderr) is not None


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


def install(mode: str, port: int | None, server: Server, headless_user: str | None = None,
            for_user: str | None = None, listen: lis.Listen | None = None,
            udp: bool | None = None, video: dict | None = None, camera: bool | None = None,
            firewall: bool | None = None, bbr: bool | None = None) -> rec.Record:
    """Runs as root for sesman, as the user for user-unit. for_user: who asked (sudo's user).
    listen: what install was asked for; None keeps an update's listener (a first install:
    127.0.0.1:3388); port is the platforms' shared signature, listen says it here.
    udp: --enable-udp (True) or --disable-udp (False); None keeps what an update has (a first
    install: off). video: the codec switches asked for (codecs.merged), None each: keep.
    camera: --enable-camera / --disable-camera (the session manager only: it needs root), None keeps."""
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
    hand = None if old else hand_install(opt, units / unit, mode)  # checked again just before it's replaced
    listen = listen or (lis.of(old) if old else lis.Listen())
    if listen.socket and mode != "sesman":
        raise Stop("--socket is for the session manager (--mode sesman)")
    if listen.socket and not sesman_has_socket(server.path):
        # the product owner's words; its session manager's --help has no --socket
        raise Stop("this release's server can't listen on a socket yet; use --bind/--port "
                   "(the default is 127.0.0.1:3388)")
    udp = (old.udp if old else False) if udp is None else udp
    chosen = codecs.merged(codecs.of(old) if old else None, video or {})
    camera_on = (old.camera if old else False) if camera is None else camera
    bbr_on = (old.bbr if old else False) if bbr is None else bbr
    if bbr_on and mode == "sesman" and not sesman_has_tcp_congestion(server.path):
        raise Stop(cc.MISSING)  # asked before anything is stopped or changed
    if camera_on and mode == "sesman":  # asked before anything is stopped or changed
        cam.precheck(old.items if old else [], drive.distro())
    if udp and listen.socket:
        raise Stop(UDP_SOCKET)
    # asked before anything is stopped or changed; the session manager starts each user's
    # shadow server with /multitransport, so that one must know it too
    if udp and mode == "sesman" and not sesman_has_udp(server.path):
        raise Stop(UDP_MISSING_SESMAN)
    if udp and not shadow_has_udp(server.path):
        raise Stop(UDP_MISSING)
    if hand:  # the kit's own install by hand: replaced now, after every other check
        take_over(hand, unit, scope)
    if not old:
        why = busy(listen)
        if why:
            raise Stop(f"{why}. Stop it, or choose another: {TOOL} install --port <port> "
                       "(never 3389)" + (" or --socket <path>" if mode == "sesman" else ""))
        record = rec.new(folder, mode=mode, port=listen.port, server_version=server.version,
                         kit_release=server.kit_release, udp=udp)
        lis.store(record, listen)
        codecs.store(record, chosen)
        record.save()
    else:
        record = old
        say(f"== updating {old.server_version} (kit {old.kit_release}) to {server.version} "
            f"(kit {server.kit_release})")
        try:
            installed = (units / unit).read_text(encoding="utf-8")
        except OSError:
            installed = ""
        # the user unit's server is the one the clients talk to: an update always drops them;
        # the session manager's relays survive only with KillMode=process in its unit
        if mode != "sesman" or not keeps_clients(installed):
            disconnect_ok(lis.of(old))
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
        if codecs.of(old) != chosen:
            say(f"== {codecs.summary(chosen)} now")
        record.updating_to(server.version, server.kit_release)
        lis.store(record, listen)
        record.udp = udp
        codecs.store(record, chosen)
        record.save()

    def done(kind: str, **what) -> None:
        if not any(i["kind"] == kind and all(i.get(k) == v for k, v in what.items())
                   for i in record.items):
            record.add(kind, **what)

    # the shadow server makes its TLS certificate in its user's home on its first start (the
    # session manager's runs as each user who connects: only the one who installs is known).
    # Recorded first, so uninstall removes it last, once the server is stopped; with the
    # folders above it that were not there either (~/.config/freerdp), when they are empty.
    home = Path.home() if mode == "user-unit" else _home(for_user)
    if home:
        for kind, path in rec.state_items(home, home / ".config" / "freerdp" / "shadow"):
            done(kind, path=path)

    say(f"== {opt}")
    created_parents = [p for p in reversed(opt.parents) if not p.exists()]
    opt.parent.mkdir(parents=True, exist_ok=True)
    for parent in created_parents:  # ~/.local/opt when it was not there
        done("emptydir", path=str(parent))
    copy_server(server.path, opt)
    if mode == "sesman":
        for path in [opt, *opt.rglob("*")]:
            os.chown(path, 0, 0, follow_symlinks=False)
            mode_bits = path.lstat().st_mode & 0o7777
            os.chmod(path, mode_bits & ~0o022)
    relabel(opt)
    done("dir", path=str(opt))

    say(f"== {units / unit}")
    if not units.exists():
        created = [p for p in reversed([units, *units.parents]) if not p.exists()]
        units.mkdir(parents=True)
        for parent in created:
            done("emptydir", path=str(parent))
    text = with_video(with_udp(with_listen((server.path / unit).read_text(encoding="utf-8"), listen), udp),
                      chosen)
    if mode == "sesman":
        text = cc.with_bbr(text, bbr_on)
        if old and old.bbr != bbr_on:
            say("== TCP congestion control: bbr for the clients' connections now" if bbr_on
                else "== TCP congestion control: the system's now")
    elif bbr:
        say(cc.USER_UNIT)
    if record.bbr != bbr_on and mode == "sesman":
        record.bbr = bbr_on
        record.save()
    (units / unit).write_text(text, encoding="utf-8")
    os.chmod(units / unit, 0o644)
    done("file", path=str(units / unit))
    done("unit", name=unit, scope=scope)

    if headless_user:
        _add_headless(record, headless_user)
    if listen.socket:
        _add_socket_group(record, for_user)

    for path in pinning_dropins(units, unit):
        _pinning_dropin(record, path, unit, scope == "system")
    # before the server starts: it opens "FreeRDP Camera" at its start
    # the user unit's camera is set up by its own step with root rights (camera_step), before this
    if camera_on and mode == "sesman":
        cam.enable(record, for_user, drive.distro())
    elif record.camera and mode == "sesman":
        cam.disable(record, undo)
    if record.camera != camera_on:
        record.camera = camera_on
        record.save()
    # --open-firewall (opt-in), or the rule an earlier install opened, for the listener it has now
    if mode == "sesman" and (firewall or any(i["kind"] == fw.KIND for i in record.items)):
        fw.open_port(record, listen, udp)
    # a user-unit install's --open-firewall is its own step with root rights (firewall_step), after this
    say(f"== starting {unit}")
    run([*_systemd(scope), "daemon-reload"])
    # several installs in a row restart it often: systemd's start limit (5 in 10 s) would refuse
    run([*_systemd(scope), "reset-failed", unit], check=False, quiet=True)
    run([*_systemd(scope), "enable", "--now", unit])
    if mode == "sesman" and not _wait_listen(listen, 15):
        raise Stop(f"{unit} started but does not listen on {listen.text()}: "
                   f"sudo journalctl -u {unit.removesuffix('.service')}")
    if mode == "sesman" and old:
        stop_idle_shadows()
    return record


def selinux_enabled() -> bool:
    return bool(shutil.which("selinuxenabled")) and run(
        ["selinuxenabled"], check=False, quiet=True).returncode == 0


def relabel(path: Path) -> None:
    """The SELinux policy's own labels on what install copied (bin_t for /opt/*/bin), where
    SELinux is on; nothing to do, and nothing said, where it is not."""
    if not selinux_enabled() or not shutil.which("restorecon"):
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


SHADOW_SOCKET = "freerdp-sesman-shadow.sock"  # in /run/user/<uid>: each user's shadow server, where sesman relays
PROC_NET_UNIX = Path("/proc/net/unix")
RUN_USER = Path("/run/user")
CONNECTED = "03"  # SS_CONNECTED in /proc/net/unix's St column (a listener is 01)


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


def stop_idle_shadows(table: str | None = None) -> None:
    """After an update of the session manager: each user's shadow server with no client is
    stopped, so the session manager starts it at the next connection with the new arguments
    (it starts them with the arguments it has at that moment). One with a client keeps running,
    and is named. The users' GNOME sessions aren't touched."""
    for uid_dir in sorted(RUN_USER.glob("[0-9]*")):
        sock = uid_dir / SHADOW_SOCKET
        try:
            if not sock.exists():
                continue
        except OSError:  # another user's folder this process may not look into
            continue
        try:
            name = pwd.getpwuid(int(uid_dir.name)).pw_name
        except (KeyError, ValueError):
            continue
        busy = unix_connected(str(sock), table)
        for _ in range(6 if table is None and busy else 0):  # the relays the restart killed: their
            time.sleep(0.5)                                  # ends close within a moment
            busy = unix_connected(str(sock))
            if not busy:
                break
        if busy:
            say(f"== {name}'s shadow server had a client: the update disconnected it for a moment (the session "
                f"stays); this server keeps its old settings until it starts again (after {name} signs out).")
            continue
        out = run(["systemctl", "--user", f"--machine={name}@.host", "stop", "freerdp-sesman-shadow.service"],
                  check=False, quiet=True)
        if out.returncode == 0:
            say(f"== {name}'s shadow server had no client: stopped, it starts with the new settings at the "
                "next connection")


def _stop_sesman_children(end_sessions: bool) -> None:
    """What the session manager started: each user's shadow server (it shares a screen, so it
    always stops) and the headless GNOME sessions (with the users' open work in them)."""
    for uid_dir in Path("/run/user").glob("[0-9]*"):
        try:
            name = pwd.getpwuid(int(uid_dir.name)).pw_name
        except (KeyError, ValueError):
            continue
        run(["systemctl", "--user", f"--machine={name}@.host", "stop",
             "freerdp-sesman-shadow.service"], check=False, quiet=True)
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
    if active == "active":
        checks.append(Check("running", OK, f"{unit} runs ({enabled})"))
    else:
        start = (f"sudo systemctl start {unit}" if sesman else f"systemctl --user start {unit}")
        log = (f"sudo journalctl -u {unit.removesuffix('.service')}" if sesman
               else f"journalctl --user -u {unit.removesuffix('.service')}")
        checks.append(Check("running", FIX, f"{unit} is {active or 'unknown'} ({enabled})",
                            f"{start}; its log: {log}"))
    checks.append(_version(opt, record, bundled))
    try:
        unit_text = ((SYSTEM_UNITS if sesman else user_units()) / unit).read_text(encoding="utf-8")
    except OSError:
        unit_text = None
    checks.extend(udp_checks(record, unit_text))
    if sesman:
        checks.append(cc.doctor_check(cc.asks_bbr(unit_text) if unit_text is not None else record.bbr))
    units = SYSTEM_UNITS if sesman else user_units()
    for path in pinning_dropins(units, unit):
        checks.append(Check("dropin", WARN, pinning_text(path), retire_hint(path, unit, sesman)))
    checks.append(Check("video", INFO, codecs.summary(codecs.of(record), h264=False)))
    if sesman and (label := _selinux(opt / "bin" / "freerdp-shadow-sesman")):
        checks.append(label)

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    me = os.environ.get("USER") or ""
    if sesman:
        from rdp_kit_server import desktop as choice  # "desktop" below is the running one's name

        checks.extend(choice.doctor_checks(Path.home(), drive.distro()))
        headless = me and me in _group_members(HEADLESS)
        if "GNOME" in desktop.upper():
            checks.append(Check("session", OK, "GNOME session: the session manager hands you yours"))
        elif headless:
            checks.append(Check("session", OK, f"{me} is in {HEADLESS}: a headless GNOME when you have none"))
        else:
            checks.append(Check(
                "session", INFO,
                "the session manager serves GNOME sessions only"
                + (f" (this desktop: {desktop})" if desktop else ""),
                f"another desktop (Xfce, MATE, KDE on X11): {TOOL} uninstall, then "
                f"{TOOL} install --mode user-unit; no desktop session: {TOOL} install --mode headless"))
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

    checks.append(cam.check(me, drive.distro()))
    checks.append(_encoder(opt / "bin" / "freerdp-shadow-cli"))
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


def udp_checks(record: rec.Record, unit_text: str | None) -> list[Check]:
    """Is UDP offered, and where: the unit's ExecStart= says it (the source of truth on disk),
    the record when the unit can't be read."""
    on = offers_udp(unit_text) if unit_text is not None else record.udp
    return lis.udp_checks(lis.of(record), on)


def _encoder(cli: Path) -> Check:
    if not cli.exists():
        return Check("encoder", OFF, "no server to ask")
    out = run([str(cli), "/codec-list"], check=False, quiet=True, timeout=20)
    text = (out.stdout + out.stderr).strip()
    if "no hardware video encoder" in text or not text:
        return Check("encoder", OK, "video: AV1 and AV2 in software (no hardware video encoder found)")
    first = text.splitlines()[0]
    return Check("encoder", OK, f"video: AV1 on {first} (hardware)")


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
        cam.enable(record, for_user, drive.distro())
        record.camera = True
        record.save()
    elif had:
        cam.disable(record, undo)
        if record.items:
            record.save()
        else:
            rec.remove(record)


def firewall_step(listen: lis.Listen, udp: bool) -> None:
    """A user-unit install's --open-firewall (the user's explicit ask, so the tool does it: the
    release manager, 2026-12-01): only the firewall part runs with root rights, after the
    install, with a record of its own that uninstall takes back."""
    folder = record_dir(FIREWALL)
    record = rec.load(folder) or rec.new(folder, mode=FIREWALL, port=listen.port, server_version="",
                                         kit_release="")
    record.save()
    try:
        fw.open_port(record, listen, udp)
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
    the desktop, the camera when --enable-camera asked for it. Each with its exact command (Boss
    Cong's rule: the tool gives the hint, with sudo, when it matters; never "see the README").
    Runs as the user who installed (after the part with root rights)."""
    me = os.environ.get("USER") or ""
    opt = OPT if record.mode == "sesman" else user_opt()
    hints = [c for c in drive.checks(opt, Path.home()) if c.status != OK and c.fix]
    kde = _udmabuf(Path.home(), me)
    if kde:
        hints.append(kde)
    if record.camera:
        camera = cam.check(me, drive.distro())
        if camera.status != OK:
            hints.append(camera)
    return hints


def connect_lines(record: rec.Record) -> list[str]:
    from rdp_kit_server import CLIENT_HINT
    where = lis.of(record)
    lines = [f"To connect from another computer: ssh -L 13388:{where.ssh_target()} <user>@<this computer>,",
             f"then open 127.0.0.1:13388 in a client (e.g. {CLIENT_HINT})."]
    if where.socket:
        lines.append(f"Another user: {TOOL} allow <user> (then that user logs out and in again).")
    return lines
