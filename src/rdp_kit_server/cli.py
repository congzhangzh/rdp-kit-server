"""rdp-kit-server install | uninstall | doctor."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from rdp_kit_server import DEFAULT_PORT, TOOL, __version__, bundle, codecs, direct
from rdp_kit_server import congestion as cc
from rdp_kit_server import freememory as fm
from rdp_kit_server import listen as lis
from rdp_kit_server import quic as qc
from rdp_kit_server import record as rec
from rdp_kit_server import webgateway as gw
from rdp_kit_server import webtransport as wt
from rdp_kit_server.checks import FIX, INFO, OFF, OK, WARN, Check
from rdp_kit_server.util import Stop, is_admin, listens, run_as_admin, say

KIT_PLATFORMS = ("Windows x64 and arm64, Linux x86_64 and aarch64 (glibc 2.34 or newer), "
                 "macOS on Apple Silicon (13 or newer)")


def plat():
    if sys.platform == "win32":
        from rdp_kit_server import windows as p
    elif sys.platform == "darwin":
        from rdp_kit_server import macos as p
    elif sys.platform.startswith("linux"):
        from rdp_kit_server import linux as p
    else:
        raise Stop(f"no server for {sys.platform}: the kit builds it for {KIT_PLATFORMS}")
    return p


# what each mode lets a person do (the product owner, 2026-12-22). The session manager starts a desktop only for the
# group --mode headless puts them in, so a plain install must not promise a connection before anyone is logged in
def shared_line(name: str) -> str:
    return (f"mode: session manager. Connect while you're logged in to {name} on this computer. To connect when nobody is "
            f"logged in, for example after a restart: {TOOL} install --mode headless")


def headless_line() -> str:
    """Names the desktop a new session really gets: the choice, else the one this login runs, else the one this
    install sets, else GNOME; or one that is there, when that one can't start here. With no desktop in the login and
    none chosen (e.g. over ssh), it goes by what is installed -- GNOME, then KDE Plasma, then sway -- names a second
    one that is there too (sway beside KDE Plasma), and stops with the version needed when the only one is too old
    (the product owner, 2026-12-24)."""
    from rdp_kit_server import desktop, drive

    line = "mode: session manager. When you aren't logged in on this computer, it starts a desktop for you (--mode headless)"
    if not is_admin() and desktop.chosen(Path.home()) is None and desktop.running() is None:
        # no choice and no desktop in this login (e.g. over ssh, or a desktop the three words don't name):
        # the name comes from the same decision that writes the choice file, so the two can't drift
        from rdp_kit_server.linux import HEADLESS, _group_members

        before = any(record.mode == "sesman" for record in rec.find())
        update_keeps = before and installing_user() in _group_members(HEADLESS)
        _write, name, too_old = desktop.new_session_desktop(Path.home(), update_keeps)
        if name is None and too_old is not None:  # the only desktop installed is too old: stop, name the version
            raise Stop(f"{desktop.NAMES[too_old]} here is too old for the session manager; it needs "
                       f"{desktop.NEEDS[too_old][3]} or newer. "
                       f"{desktop.readiness(too_old, drive.distro()).fix}\nNothing was changed.")
        if name is not None:  # name it, and name sway when it is there beside KDE Plasma
            other = next((w for w in ("sway",) if w != name and desktop.readiness(w, drive.distro()) is None), None)
            change = f"change it with {TOOL} desktop" + (f" {other}" if other else "")
            return f"{line}; it is {desktop.NAMES[name]}, {change}"
    first = desktop.to_install(drive.distro())
    if first and not is_admin():  # with sudo, Soul in the user's own home isn't seen
        return f"{line}; no desktop is installed here yet. Install one before you connect:\n  " + "\n  ".join(first)
    word = "gnome"
    if not is_admin():  # with sudo the choice is in the home of the user, not in root's
        now = desktop.chosen(Path.home())
        before = any(record.mode == "sesman" for record in rec.find())
        word = now if now in desktop.WORDS else \
            desktop_to_set("sesman", True, before, installing_user()) or "gnome"
    name, stops = desktop.NAMES[word], desktop.readiness(word, drive.distro())
    if not stops:
        return f"{line}; " + (f"choose which with {TOOL} desktop" if is_admin() else
                              f"it is {name}, change it with {TOOL} desktop")
    why = f"{name} isn't installed here" if desktop.version_of(word) is None else f"{name} here is too old for it"
    there = next((w for w in desktop.WORDS if w != word and desktop.readiness(w, drive.distro()) is None), None)
    return f"{line}; {why}" + (f"; choose a desktop with {TOOL} desktop {there}" if there else f": {stops.fix}")


def sesman_line(name: str) -> str:
    """A plain install; who chose --mode headless earlier is in its group, and stays in it."""
    from rdp_kit_server.linux import HEADLESS, _group_members

    return headless_line() if installing_user() in _group_members(HEADLESS) else shared_line(name)


KEPT_LINE = {"sesman": "mode: session manager, as you installed it",
             "user-unit": "mode: your own desktop, as you installed it"}


def installed_mode() -> str:
    """Linux: the mode the server is installed in here; "" for none, or for both (install stops then and says so)."""
    modes = [r.mode for r in (rec.load(rec.system_dir()), rec.load(rec.user_dir())) if r and r.mode in KEPT_LINE]
    return modes[0] if len(modes) == 1 else ""


def pick_mode(asked: str | None) -> tuple[str, bool, str]:
    """(mode, headless, why): Windows and macOS have one way; on Linux --mode wins, an update keeps
    what is installed, and a new install picks by the desktop (the PO's decision, 2026-11-28:
    beginners never choose)."""
    if sys.platform == "win32":
        return "service", False, ""
    if sys.platform == "darwin":
        return "daemon", False, ""
    if asked == "headless":
        return "sesman", True, headless_line()
    if asked == "sesman":
        return "sesman", False, "mode: session manager (--mode sesman)"
    if asked == "user-unit":
        return "user-unit", False, "mode: your own desktop (--mode user-unit)"
    had = installed_mode()
    if had:  # chosen earlier: an update keeps the mode it was installed in, whatever the desktop is now
        return had, False, KEPT_LINE[had]
    return pick_by_desktop()


def pick_by_desktop() -> tuple[str, bool, str]:
    """The PO's rule of 2026-12-22 for a new install on Linux: the session manager for GNOME, and on
    Wayland for KDE Plasma (KWin 6.8) and sway (1.12), which it serves since 2026-12-01; an X11 desktop
    that isn't GNOME gets the desktop's own server; an older KWin or sway on Wayland stops with the
    version it needs."""
    from rdp_kit_server import desktop as choice

    desktop, word = _desktop(), choice.running()
    if word == "gnome":  # logged in to GNOME: the session manager shares it
        return "sesman", False, sesman_line("GNOME")
    if not desktop:  # no desktop in this login (e.g. ssh): the name comes from the same decision that writes the file
        before = any(record.mode == "sesman" for record in rec.find())
        _write, name, too_old = choice.new_session_desktop(Path.home(), update_keeps=before)
        if name:  # GNOME first, then KDE Plasma, then sway -- the first one installed and new enough
            return "sesman", False, sesman_line(choice.NAMES[name])
        if shutil.which("gnome-shell") and too_old != "gnome":  # GNOME is there, its version just can't be read
            return "sesman", False, sesman_line("GNOME")
        if too_old:
            return "user-unit", False, (f"mode: your own desktop ({choice.NAMES[too_old]} here is too old for "
                                        f"the session manager, which needs {choice.NEEDS[too_old][3]} or newer; "
                                        "it starts with your desktop)")
        if choice.none_installed():  # nothing would ever start it (the product owner, 2026-12-31)
            import shlex

            typed = sys.argv[2:] if sys.argv[1:2] == ["install"] else []
            raise Stop("no desktop is running on this computer, and none is installed. Let the server start one for "
                       f"you:\n  {TOOL} {shlex.join(['install', *typed, '--mode', 'headless'])}\nNothing was changed.")
        return "user-unit", False, ("mode: your own desktop (no desktop session here now and none installed: "
                                    "it starts with your desktop)")
    if not word:
        return "user-unit", False, (f"mode: your own desktop (this desktop is {desktop}; the session manager "
                                    "serves GNOME, KDE Plasma and sway)")
    name = choice.NAMES[word]
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "x11":
        return "user-unit", False, (f"mode: your own desktop ({name} runs on X11 here; "
                                    "the session manager serves it on Wayland)")
    have, (_, _, oldest, label) = choice.version_of(word), choice.NEEDS[word]
    if have is None:
        return "user-unit", False, (f"mode: your own desktop (the session manager needs {label} or newer, and the "
                                    f"version of {name} here can't be read; --mode sesman chooses it anyway)")
    if have < oldest:
        raise Stop(f"{name} here is {label.split()[0]} {have[0]}.{have[1]}; on Wayland the server needs "
                   f"{label} or newer. Update it from your distribution, or sign in to an X11 session, then run "
                   "install again.\nNothing was changed.")
    return "sesman", False, sesman_line(name)


def desktop_to_set(mode: str, headless: bool, before, who: str) -> str | None:
    """The desktop install chooses for this user's new sessions (the PO, 2026-12-22): on KDE Plasma or sway, for the
    user who runs it, when the session manager is installed first, or when --mode headless lets this user have such
    sessions for the first time; an update never changes the sessions a person already gets. Never root's."""
    if not sys.platform.startswith("linux") or mode != "sesman" or who == "root" or is_admin():
        return None
    from pathlib import Path

    from rdp_kit_server import desktop

    # an update that already gives this user working sessions keeps them (the choice file and the words
    # shown both come from desktop.new_session_desktop, so they can't drift apart)
    update_keeps = bool(before)
    if update_keeps and headless:
        from rdp_kit_server.linux import HEADLESS, _group_members

        update_keeps = who in _group_members(HEADLESS)
    write, _name, _too_old = desktop.new_session_desktop(Path.home(), update_keeps)
    return write


def desktop_line(word: str, done: bool) -> str:
    from pathlib import Path

    from rdp_kit_server import desktop

    name, other = desktop.NAMES[word], "|".join(w for w in desktop.WORDS if w != word)
    return (f"{'Your new sessions start' if done else 'It would also make your new sessions start'} {name} "
            f"({desktop.path(Path.home())}). Another desktop: {TOOL} desktop {other}")


def need_server() -> bundle.Server:
    server = bundle.bundled()
    if not server:
        raise Stop(f"this rdp-kit-server carries no server for {platform.system()} "
                   f"{platform.machine()}: the kit builds it for {KIT_PLATFORMS}")
    return server


# --- install -----------------------------------------------------------------------------


def cmd_install(args) -> int:
    p = plat()
    if args.gone_bbr:  # one name, no alias (the release manager, 2026-12-03): a script breaks loudly
        raise Stop(cc.GONE[args.gone_bbr])
    video = video_asked(args)  # a value a codec can't take, a gone switch: first, before anything
    usb = usb_asked(args)  # the same for USB's list
    quic_asked(args)  # and for QUIC's port
    web_asked(args)  # and for WebTransport's pages
    web_host_asked(args)  # and its address
    server = need_server()
    try:
        asked = lis.from_options(args.bind, args.port, args.socket, args.missing_address)
    except lis.ListenError as e:
        raise Stop(str(e)) from e
    if args.mode and sys.platform != "linux":
        raise Stop("--mode is for Linux")
    if args.socket is not None and not sys.platform.startswith("linux"):
        raise Stop("--socket is for Linux's session manager; here the server listens on an address "
                   "(--bind, 127.0.0.1 by default) and a port (--port)")
    # a switch is honoured or refused (the owner's model): a --disable- that is already true here is
    # said and the install goes on; an --enable- this system can't do stops it, with the reason
    # (the release manager, 2026-12-02, from his Windows server's install --enable-camera)
    if args.tcp_congestion is not None and not sys.platform.startswith("linux"):
        if args.tcp_congestion != "system":
            raise Stop(cc.ELSEWHERE)
        say(cc.NOTHING_ELSEWHERE)
        args.tcp_congestion = None
    if getattr(args, "free_memory_after", None) is not None and not sys.platform.startswith("linux"):
        if args.free_memory_after:
            raise Stop(fm.ELSEWHERE)
        say(fm.NOTHING_ELSEWHERE)
        args.free_memory_after = None
    if getattr(args, "web_gateway", None) is not None and not sys.platform.startswith("linux"):
        if args.web_gateway:
            raise Stop(gw.ELSEWHERE)
        say(gw.NOTHING_ELSEWHERE)
        args.web_gateway = None
    if args.camera is not None and sys.platform == "darwin":
        if args.camera:
            raise Stop(MAC_NO_CAMERA)
        say(NOTHING_TO_DISABLE["camera-macos"])
        args.camera = None
    if args.camera and sys.platform == "win32":
        from rdp_kit_server import windows

        build = windows.windows_build()
        if build < windows.CAMERA_MIN_BUILD:  # the product owner's D1: honoured or refused, never ignored
            raise Stop(windows.camera_line(build))
        say(windows.camera_line(build))
    mode, headless, why = pick_mode(args.mode)
    if asked and asked.socket and mode != "sesman":
        raise Stop("--socket is for the session manager (it listens for every user); this desktop "
                   "gets its own desktop's server, which listens on a port: add --mode sesman, "
                   "or leave --socket out")
    if args.udp and asked and asked.socket:
        from rdp_kit_server.linux import UDP_SOCKET  # Linux only, as checked above

        raise Stop(UDP_SOCKET)
    if quic_asked(args) and asked and asked.socket:
        raise Stop(qc.SOCKET)
    if args.missing_address is not None and mode != "sesman":  # honoured or refused, never ignored
        raise Stop(lis.MISSING_NOT_HERE)
    if args.prestart is not None and mode != "sesman":  # honoured or refused, never ignored
        if args.prestart:
            raise Stop(PRESTART_NOT_HERE)
        say(NOTHING_TO_DISABLE["prestart"])
        args.prestart = None
    who = installing_user()
    headless_user = who if headless else None
    before = rec.load(p.record_dir(mode))  # an update: what it had, for "what changed for you"
    if mode == "sesman" and not before and rec.load(rec.user_dir()):
        # asked here, as the user: the administrator's step looks in root's home and never saw it, and two servers
        # were installed for one port (2026-12-31). Not on an update: whoever has both keeps getting updates
        raise Stop(f"the server is installed here already, for your own desktop. Remove that one first:\n"
                   f"  {TOOL} uninstall\nThen run the same command again. Nothing was changed.")
    if before:  # --bind alone keeps the port the server has, --port alone its addresses
        asked = lis.from_options(args.bind, args.port, args.socket, args.missing_address, lis.of(before))
    asked = with_missing(asked, args.missing_address, before)
    say(f"rdp-kit-server {__version__}: the FreeRDP shadow server {server.version} "
        f"(rdp-release-kit {server.kit_release})")
    if why:
        say(why)
    inner = ["_do", "install", "--mode", mode, *(asked.inner_args() if asked else []),
             "--bundle", str(server.path), "--for-user", who]
    if getattr(args, "go_back", False):
        inner.append("--go-back")
    if headless_user:
        inner += ["--headless-user", headless_user]
    if args.udp is not None:  # neither: an update keeps what it has
        inner.append("--enable-udp" if args.udp else "--disable-udp")
    if args.quic is not None:  # none: an update keeps what it has
        inner.append(qc.inner_arg(quic_asked(args)))
    if args.web_origins is not None:  # none: an update keeps what it has
        inner.append(f"--web-origins={web_asked(args)}")
    if getattr(args, "web_host", None) is not None:  # none: an update keeps what it has
        inner.append(f"--web-host={web_host_asked(args)}")
    if getattr(args, "web_gateway", None) is not None:  # neither: an update keeps what it has (a first install: on)
        inner.append("--enable-web-gateway" if args.web_gateway else "--disable-web-gateway")
    inner += video_inner_args(args)
    if args.camera is not None:
        inner.append("--enable-camera" if args.camera else "--disable-camera")
    inner += usb_inner_args(usb)
    if args.tcp_congestion is not None:
        inner += ["--tcp-congestion", args.tcp_congestion]
    if getattr(args, "free_memory_after", None) is not None:  # none: an update keeps what it has
        inner += ["--free-memory-after", str(args.free_memory_after)]
    if args.open_firewall:
        inner.append("--open-firewall")
    if args.prestart is not None:  # neither: an update keeps what it has (a first install: on)
        inner.append("--enable-prestart" if args.prestart else "--disable-prestart")
    from rdp_kit_server import settings

    linux = sys.platform.startswith("linux")  # its only H.264 is the GPU's (VA-API): asked only for a switch
    if args.h264 is not None and linux and not settings.h264_on_gpu(server.path / "bin" / "freerdp-shadow-cli"):
        say(codecs.H264_NONE_HERE)
    elif args.h264 is False:
        say(f"--disable-h264: {codecs.H264_OFF}")
    elif video.get("h264_chroma") == 444 and system_name() in codecs.H264_444:
        say(f"--enable-h264={args.h264}: {codecs.H264_444[system_name()]}")
    new_desktop = desktop_to_set(mode, headless, before, who)
    if args.dry_run:
        code = dry_run(p, args, mode, server, asked, who, headless_user)
        if new_desktop and code == 0:
            say(desktop_line(new_desktop, False))
        return code
    if hasattr(p, "libraries"):  # Linux: before a password is asked, as the certificate below
        p.libraries.stop_install(server.path, p.drive.distro())
    if hasattr(p, "cert_folder"):  # before a password is asked and before any step of its own (camera, USB)
        from rdp_kit_server import certpair

        certpair.stop_install(*p.cert_folder(mode, who))
    camera = camera_switch(p, args, mode, server, before)
    if before and camera is None and nothing_changes(p, args, mode, server, asked, who, headless_user):
        # the same server and settings, running: no administrator rights asked, no restart (his "update
        # fear": the product owner's live check of 20261202.1, where a no-op install dropped the clients)
        from rdp_kit_server import previous

        if new_desktop:  # the desktop a new session needs still has to be written -- no root, no restart
            from pathlib import Path

            from rdp_kit_server import desktop

            desktop.choose_by_install(Path.home(), new_desktop)
            say(desktop_line(new_desktop, True))
        say(previous.nothing_to_change(before))
        browser_link(p, args, before, who)
        return 0
    if camera is not None:
        # the user unit runs without root; the camera's system part takes one sudo of its own, first,
        # so a refusal there changes nothing else
        step = ["_do", "camera", "--mode", "camera", "--for-user", who,
                "--enable-camera" if camera else "--disable-camera"]
        code = run_as_admin(step, camera_why(camera, who)) if not is_admin() else \
            _do(_inner_parser().parse_args(step[1:]))
        if code != 0:
            return code
    if mode == "user-unit" and usb is not None:
        # USB's system part the same way: one sudo of its own, first, so a refusal changes nothing else
        step = ["_do", "usb", "--mode", "usb", "--for-user", who, *usb_inner_args(usb)]
        code = run_as_admin(step, usb_why(usb, who)) if not is_admin() else _do(_inner_parser().parse_args(step[1:]))
        if code != 0:
            return code
    if p.needs_admin(mode) and not is_admin():
        why = p.why_admin(mode, asked.port if asked else DEFAULT_PORT, headless_user)
        if asked and asked.socket:
            why.insert(-1, f"make the group {lis.SOCKET_GROUP} and add you to it (who may open "
                           f"the socket {asked.socket})")
        from rdp_kit_server import prestart

        wants = args.prestart if args.prestart is not None else not getattr(before, "prestart_off", False)
        if mode == "sesman" and wants and who != "root" and not prestart.listed(who):
            why.insert(-1, f"put you on the session manager's pre-start list {prestart.FILE} (with "
                           "--enable-udp, QUIC from the first connect after a reboot; --disable-prestart leaves it)")
        gateway_off = args.web_gateway is False or args.web_gateway is None \
            and getattr(before, "web_gateway_off", False)
        where = asked or (lis.of(before) if before else lis.Listen())
        if mode == "sesman" and gw.program_of(server.path).exists() and not gateway_off and gw.reaches(where, mode):
            why.insert(-1, f"let a browser in through SSH: the web gateway on 127.0.0.1:{gw.PORT}, for this computer only "
                           "(--disable-web-gateway leaves it out)")
        if getattr(args, "go_back", False):
            from rdp_kit_server import update

            with update.outlast():
                code = run_as_admin(inner, why)
        else:
            code = run_as_admin(inner, why)
    else:
        code = _do(_inner_parser().parse_args(inner[1:]))
    link_shown = code == direct.LINK_SHOWN
    if code != 0 and not link_shown:
        return code
    if new_desktop:
        from pathlib import Path

        from rdp_kit_server import desktop

        desktop.choose_by_install(Path.home(), new_desktop)
    record = rec.load(p.record_dir(mode))
    if record and mode == "user-unit" and args.open_firewall:
        code = _user_firewall(p, lis.of(record), record.udp, getattr(record, "quic", 0))
        if code != 0:
            return code
    say()
    where = lis.of(record) if record else (asked or lis.Listen())
    group = f" (group {lis.SOCKET_GROUP})" if where.socket else ""
    say(f"Installed: the FreeRDP shadow server {server.version} ({mode}), listening on {where.text()}{group}.")
    if record and getattr(record, "udp", False):
        say(f'It offers UDP on {where.text()} too, for clients that tick "Use UDP".')
        if where.local():
            say("UDP can't cross an SSH tunnel (ssh -L), so clients on the tunnel stay on TCP. For UDP, bind an "
                f"address they reach directly (your mesh): {TOOL} install --bind <mesh address>")
    if record and getattr(record, "quic", 0):
        one = f", the one port with TCP (forward TCP and UDP {record.quic})" if record.quic == where.port else ""
        say(f"It takes RDP over QUIC on UDP {record.quic} too, on {where.addresses()}{one}, "
            'for clients that tick "Use QUIC" '
            + (f"({qc.FIRST_NOW})." if not linux
               else "(the first connection after the server starts has to come over TCP)."
               if mode == "sesman" and not record.udp
               else "(from the first connect for users on the pre-start list; for others, the first connection after "
                    "the server starts may be TCP)."))
        if where.local():
            say("QUIC can't cross an SSH tunnel (ssh -L), so clients on the tunnel stay on TCP. For QUIC, bind an "
                f"address they reach directly (your mesh): {TOOL} install --bind <mesh address>")
    if new_desktop:
        say(desktop_line(new_desktop, True))
    if record:
        for line in p.connect_lines(record):
            say(line)
        for hint in getattr(p, "install_hints", lambda r: [])(record):
            say(f"Note: {hint.text}")
            if hint.fix:
                say(f"   -> {hint.fix}")
        getattr(p, "after_install", lambda r: None)(record)  # macOS: the permissions (C11)
    if before and record and getattr(p, "kept_check", lambda r: None)(record):
        # the product owner's end-of-update line (safe-update words)
        say(f"The previous version (FreeRDP {before.server_version}) is kept: `{TOOL} rollback` brings it back.")
    if before:
        from rdp_kit_server import notes

        notes.say_update(before.tool_version, __version__, system_name(), say)
    say(f"Check it any time: {TOOL} doctor")
    if link_shown:
        say(wt.NEXT)
    elif record:
        browser_link(p, args, record, who)
    return 0


def browser_link(p, args, record, who: str) -> None:
    """The very end of a Linux install with QUIC: the link for
    a browser when --enable-quic was typed, or what is missing for one and the one command for it."""
    if not (sys.platform.startswith("linux") and getattr(record, "quic", 0)):
        return
    lines, works = p.link_after_install(record, who, bool(quic_asked(args)))
    for line in lines:
        say(line)
    if works:
        say(wt.NEXT)


def with_missing(asked: lis.Listen | None, missing: str | None, before) -> lis.Listen | None:
    """--missing-address, kept by an update as UDP is: alone, it goes on the listener the server has;
    left out, a new --bind keeps the one the server has."""
    from dataclasses import replace

    kept = lis.of(before) if before else lis.Listen()
    if missing is not None and asked is None:
        if kept.socket:
            raise Stop(lis.MISSING_SOCKET)
        return replace(kept, missing=lis.missing_value(missing))
    if missing is None and asked and not asked.socket and before:
        return replace(asked, missing=kept.missing)
    return asked


def plan_of(p, args, mode: str, server: bundle.Server, asked: lis.Listen | None, who: str,
            headless_user: str | None):
    """The platform's plan for these switches (read-only: install's own checks)."""
    video = video_asked(args)
    if sys.platform.startswith("linux"):
        return p.plan(mode, asked.port if asked else None, server, headless_user, who, listen=asked,
                      udp=args.udp, video=video, camera=args.camera, firewall=args.open_firewall,
                      tcp_congestion=args.tcp_congestion, usb=usb_asked(args), quic=quic_asked(args),
                      web_origins=web_asked(args), web_host=web_host_asked(args), prestart=args.prestart,
                      free_memory=getattr(args, "free_memory_after", None),
                      web_gateway=getattr(args, "web_gateway", None))
    had = rec.load(p.record_dir(mode))
    port = asked.port if asked else (had.port if had else DEFAULT_PORT)
    return p.plan(mode, port, server, headless_user, who, video=video, listen=asked, udp=args.udp,
                  firewall=args.open_firewall, quic=quic_asked(args), web_origins=web_asked(args),
                  web_host=web_host_asked(args), **({"camera": args.camera} if sys.platform == "win32" else {}))


def camera_switch(p, args, mode: str, server: bundle.Server, before) -> bool | None:
    """What a user-unit install's camera step does (it needs root, so it is a step of its own):
    the asked switch; on an update with the camera on in the saved settings, the same as
    --enable-camera when its files aren't this kit's (the primer comes or goes with the server: an
    update must not leave a feature the user turned on switched off, the product owner's row of
    2026-12-05); None: no step."""
    if mode != "user-unit":
        return None
    if args.camera is not None:
        return args.camera
    from rdp_kit_server import camera as cam

    if before and getattr(before, "camera", False) and not cam.up_to_date(server.kit_release):
        return True
    return None


def nothing_changes(p, args, mode: str, server: bundle.Server, asked: lis.Listen | None, who: str,
                    headless_user: str | None) -> bool:
    """An install here would change nothing (the platform's plan says so). Only a skip is decided
    here: a refusal, or anything this check can't read, is install's own to say, so it runs as usual."""
    if not hasattr(p, "plan"):
        return False
    try:
        plan = plan_of(p, args, mode, server, asked, who, headless_user)
        # the pre-start list needs no restart, but it is root's file: the install runs, and changes only that
        return bool(getattr(plan, "unchanged", False)) and not getattr(plan, "choice_pending", False)
    except Exception:  # noqa: BLE001 - never a reason to stop: the install itself says what is wrong
        return False


def dry_run(p, args, mode: str, server: bundle.Server, asked: lis.Listen | None, who: str,
            headless_user: str | None) -> int:
    """install --dry-run: the platform's plan, printed; nothing changes, no administrator rights
    (the release manager's design, 2026-12-02: the same checks as install, then print)."""
    from rdp_kit_server import previous

    try:
        plan = plan_of(p, args, mode, server, asked, who, headless_user)
    except (Stop, lis.ListenError) as e:
        say(f"{previous.DRY_REFUSED}{e}")
        return 2
    lines = p.describe(plan)
    extra = []
    camera = camera_switch(p, args, mode, server, rec.load(p.record_dir(mode)))
    if camera is not None:
        extra.append("   the camera, with one sudo of its own: " + "; ".join(camera_why(camera, who)))
    if mode == "user-unit" and args.open_firewall:
        extra.append("   the firewall, with one sudo of its own: let the port in (firewalld or ufw)")
    usb = usb_asked(args)
    if mode == "user-unit" and usb is not None:
        extra.append("   USB, with one sudo of its own: " + "; ".join(usb_why(usb, who)))
    if extra:
        at = lines.index("6. Connected clients and sessions") - 1
        if lines[at - 1] == "   none":
            at -= 1
            lines.pop(at)
        lines[at:at] = extra
    for line in lines:
        say(line)
    # the plan's own refusal, said at its end (Linux: a drop-in whose program won't be there)
    return 2 if getattr(p, "would_refuse", lambda plan: False)(plan) else 0


def system_name() -> str:
    """linux, windows or macos: the names the release notes' update marks use."""
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def add_switches(parser: argparse.ArgumentParser, with_help: bool) -> None:
    """--enable-/--disable- for each codec and for UDP, --max-chroma, --max-bit-depth. One name
    each (the owner's rule: no aliases; --udp/--no-udp were renamed). Neither of a pair: None,
    an update keeps what it has."""
    def h(text: str) -> str | None:
        return text if with_help else argparse.SUPPRESS

    for codec in codecs.CODECS:
        pair = parser.add_mutually_exclusive_group()
        name = codecs.NAMES[codec]
        # the product owner's words (codec-switch-words v1, 9a-9c); Linux keeps H.264's line as it was
        # (its H.264 is the GPU's 4:2:0, where the GPU can)
        if codec in codecs.DEEP:
            metavar, text = "BITS:COLOUR", (f"offer {name} (on by default), up to BITS (8 or 10) and COLOUR (420 "
                                            "or 444), e.g. =10:420, =420, =8; without a value: the most this "
                                            "server can do")
        elif codec == "h264" and sys.platform.startswith("linux"):
            metavar, text = "COLOUR", f"offer {name} (on by default)"
        else:
            metavar, text = "COLOUR", (f"offer {name} (on by default), up to COLOUR (420 or 444; "
                                       f"{codecs.BY_NAME_BITS if codec in codecs.BY_NAME else '8-bit only'}); "
                                       "without a value: " + ("4:2:0 (see the hint at 444)" if codec == "h264"
                                                              else "the most this server can do"))
        pair.add_argument(f"--enable-{codec}", dest=codec, nargs="?", const="", default=None,
                          metavar=metavar, help=h(text))
        pair.add_argument(f"--disable-{codec}", dest=codec, action="store_const", const=False,
                          help=h(f"don't offer {name}"))
    # gone (20261201 to this version): given, install stops with the per-codec form (codecs.gone_switch)
    parser.add_argument("--max-chroma", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--max-bit-depth", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--tcp-congestion", choices=cc.CHOICES, default=None,
                        help=h("Linux session manager: the TCP congestion control of the clients' connections: "
                               "bbr (the default), cubic, or system (the computer's own). " + cc.TRADE_OFF))
    parser.add_argument("--free-memory-after", type=fm.minutes, default=None, metavar="<minutes>", help=h(fm.HELP))
    # gone (20261201 to 20261202.4): given, install stops with the new form (congestion.GONE)
    for gone in cc.GONE:
        parser.add_argument(gone, dest="gone_bbr", action="store_const", const=gone, default=None,
                            help=argparse.SUPPRESS)
    pair = parser.add_mutually_exclusive_group()
    pair.add_argument("--enable-camera", dest="camera", action="store_const", const=True, default=None,
                      help=h("Linux: load v4l2loopback as \"FreeRDP Camera\" now and at every start, and add "
                             "you to the group video, so a client's camera shows up here (off by default). "
                             "Windows: on by default, nothing to install (Windows 11 or Server 2025)."))
    pair.add_argument("--disable-camera", dest="camera", action="store_const", const=False,
                      help=h("take that back; on Windows, turn the server's camera off"))
    pair = parser.add_mutually_exclusive_group()
    pair.add_argument("--enable-usb", dest="usb", nargs="?", const="", default=None, metavar="VID:PID,…",
                      help=h("Linux: let connecting clients lend these USB devices to this computer (vid:pid, four "
                             "hex digits each, e.g. =0781:5581,046d:c52b; there is no \"all\"). Loads vhci-hcd now "
                             "and at every start and adds you to the group freerdp-usb. Off by default."))
    pair.add_argument("--disable-usb", dest="usb", action="store_const", const=False,
                      help=h("take that back"))
    parser.add_argument("--open-firewall", action="store_true",
                        help=h("Windows and macOS: let this server through the firewall (never done "
                               "without it; Windows: one rule for the bound address, Private and Domain "
                               "networks only; macOS: the Application Firewall allows the server); "
                               "uninstall takes it back"))
    pair = parser.add_mutually_exclusive_group()
    pair.add_argument("--enable-udp", dest="udp", action="store_const", const=True, default=None,
                      help=h("also offer RDP's UDP transport on the same address and port, to clients "
                             "that tick Use UDP (not with --socket). UDP can't cross an SSH tunnel: "
                             "bind a mesh address with --bind"))
    pair.add_argument("--disable-udp", dest="udp", action="store_const", const=False,
                      help=h("stop offering UDP (off by default); an update without either keeps "
                             "what it has"))
    pair = parser.add_mutually_exclusive_group()
    pair.add_argument("--enable-prestart", dest="prestart", action="store_const", const=True, default=None,
                      help=h("Linux session manager: put you on its pre-start list (/etc/freerdp/sesman/prestart), "
                             "so it starts your shadow server while your desktop session runs and QUIC answers on "
                             "the first connect after a reboot (needs UDP, which --enable-quic turns on). On by "
                             "default"))
    pair.add_argument("--disable-prestart", dest="prestart", action="store_const", const=False,
                      help=h("take you off it (only the line install added); an update keeps that"))
    parser.add_argument("--enable-quic", dest="quic", nargs="?", const="", default=None,
                        metavar=f"PORT|{qc.OFF_WORD}", help=h(qc.HELP))
    parser.add_argument("--web-origins", dest="web_origins", default=None, metavar="ORIGIN[,ORIGIN...]",
                        help=h(wt.HELP))
    parser.add_argument("--web-host", dest="web_host", default=None, metavar=f"NAME|{wt.AUTO}",
                        help=h(wt.HOST_HELP))
    pair = parser.add_mutually_exclusive_group()
    pair.add_argument("--enable-web-gateway", dest="web_gateway", action="store_const", const=True, default=None,
                      help=h(gw.ENABLE_HELP))
    pair.add_argument("--disable-web-gateway", dest="web_gateway", action="store_const", const=False,
                      help=h(gw.DISABLE_HELP))


# a --disable- switch that is already true on this system (the product owner's words, 17)
NOTHING_TO_DISABLE = {
    "camera-macos": "--disable-camera: nothing to turn off: this macOS build has no server camera",
    "usb": "--disable-usb: nothing to turn off: only the Linux server takes a client's USB devices",
    "prestart": "--disable-prestart: nothing to turn off: only the Linux session manager pre-starts servers",
}
PRESTART_NOT_HERE = ("--enable-prestart is for the Linux session manager (--mode sesman): here the server runs in "
                     "your own desktop session and starts with it")
# the kit README's macOS camera words (rdp-release-kit README, Camera)
MAC_NO_CAMERA = ("--enable-camera: this macOS build has no server camera: it needs the signed build, which is not "
                 "released yet. The macOS client's camera works.")


def video_asked(args) -> dict:
    """What install was asked for about the video (codecs.Video's fields), None where it keeps
    what it has; Stop for a value a codec can't take, and for the switches that are gone."""
    gone = codecs.gone_switch(args.max_chroma, args.max_bit_depth, system_name())
    if gone:
        raise gone
    return codecs.asked({c: getattr(args, c) for c in codecs.CODECS})


def video_inner_args(args) -> list[str]:
    return codecs.inner_args({c: getattr(args, c) for c in codecs.CODECS})


def web_asked(args) -> str | None:
    """--web-origins, checked and joined by commas; None when not given (an update keeps what it has)."""
    value = getattr(args, "web_origins", None)
    return None if value is None else wt.parse_origins(value)


def web_host_asked(args) -> str | None:
    """--web-host, checked ("auto" for the bind address); None when not given (an update keeps what it has)."""
    value = getattr(args, "web_host", None)
    return None if value is None else wt.parse_host(value)


def quic_asked(args) -> int | None:
    """--enable-quic's UDP port, 0 for =off, None for neither (an update keeps what it has)."""
    return None if args.quic is None else qc.parse(args.quic)


def fw_words(listen: lis.Listen, udp: bool, quic: int) -> str:
    from rdp_kit_server import firewall as fw

    return fw.quic_words(listen, udp, quic)


def _user_firewall(p, listen: lis.Listen, udp: bool, quic: int = 0) -> int:
    """--open-firewall for a user-unit install: one sudo for the firewall only; on a refusal, the
    exact commands, and nothing else changed."""
    step = ["_do", "firewall", "--mode", "firewall", *listen.inner_args(), *(["--enable-udp"] if udp else []),
            *([qc.inner_arg(quic)] if quic else [])]
    why = [f"let port {listen.port} in through the firewall that runs here (firewalld or ufw)"
           + fw_words(listen, udp, quic),
           "keep a record of it (so uninstall removes exactly that)"]
    code = run_as_admin(step, why) if not is_admin() else _do(_inner_parser().parse_args(step[1:]))
    if code != 0:
        from rdp_kit_server import firewall as fw

        commands = fw.hint(listen, udp, quic=quic)
        if commands:
            say(f"To let the port in by hand: {commands}")
    return code


def usb_asked(args) -> list[str] | None:
    """--enable-usb's list, [] for --disable-usb, None for neither (an update keeps what it has);
    Linux only: the Windows and macOS servers have no USB (the kit builds the USB server for Linux)."""
    if args.usb is None:
        return None
    if not sys.platform.startswith("linux"):
        if args.usb is False:  # already true here: said once, and the install goes on
            if not getattr(args, "usb_said", False):
                say(NOTHING_TO_DISABLE["usb"])
                args.usb_said = True
            return None
        raise Stop("--enable-usb is for Linux: a Windows or macOS server can't take a client's USB devices yet")
    from rdp_kit_server import usb

    return [] if args.usb is False else usb.allowed(args.usb)


def usb_inner_args(usb: list[str] | None) -> list[str]:
    if usb is None:
        return []
    return [f"--enable-usb={','.join(usb)}"] if usb else ["--disable-usb"]


def usb_why(usb: list[str], who: str) -> list[str]:
    """The product owner's words (C8)."""
    if usb:
        return ["load vhci-hcd (the kernel's virtual USB host) now and at every start, with a udev rule that "
                "lets the group freerdp-usb attach devices (two files in /etc)",
                "add a polkit rule, so a client's USB disk opens without an administrator's password for the user "
                "whose session lent it (a rule in /etc, its helper in /usr/local/libexec)",
                f"create the group freerdp-usb if needed and add {who} to it",
                "keep a record, so uninstall removes exactly this"]
    return ["take back what --enable-usb added (its files in /etc and /usr/local/libexec, and the group "
            "freerdp-usb)"]


def camera_why(enable: bool, who: str) -> list[str]:
    if enable:
        return ['load v4l2loopback as "FreeRDP Camera", now and at every start (two files in /etc)',
                f"add {who} to the group video (the camera device's group)",
                "keep a record of it (so uninstall removes exactly that)"]
    return ["take back what --enable-camera put here (its two files in /etc, the group video)"]


def installing_user() -> str:
    """Who install is for: the user who ran it, also under `sudo uvx rdp-kit-server install`
    (then sudo's SUDO_USER, not root: their group, their certificate's home)."""
    me = getpass.getuser()
    sudo_user = os.environ.get("SUDO_USER", "")
    if me == "root" and sudo_user and sudo_user != "root" and sys.platform != "win32":
        return sudo_user
    return me


def _desktop() -> str:
    return os.environ.get("XDG_CURRENT_DESKTOP", "")


# --- rollback ----------------------------------------------------------------------------


def cmd_rollback(args) -> int:
    """The version the last update replaced, back (and the newer one kept, so rollback again goes
    forward): Linux and Windows; macOS later (the release manager, 2026-12-02)."""
    p = plat()
    records = rec.find()
    if not records:
        say("rdp-kit-server hasn't installed anything here, so there is nothing to go back to.\nNothing was changed.")
        return 2
    if sys.platform == "darwin":
        from rdp_kit_server.previous import earlier_version

        say(f"{p.no_rollback(earlier_version(records[0]))}\nNothing was changed.")
        return 2
    record = records[0]
    back = p.back_plan(record.mode)  # every refusal, before any password is asked
    if args.dry_run:
        for line in p.describe_back(back):
            say(line)
        if getattr(back, "warning", ""):
            say(back.warning)
        if _hub().breaks(back.kept.server):
            say(_hub().breaks(back.kept.server))
        return 0
    from rdp_kit_server import previous

    inner = ["_do", "rollback", "--mode", record.mode]
    if previous.settings_back_ok(*back.reach(), args.wider):
        inner.append(previous.WIDER_SWITCH)
    if _hub().breaks(back.kept.server):
        say(_hub().breaks(back.kept.server))
    system = bool(record.path) and rec.system_dir() in (record.path.parent, *record.path.parent.parents)
    if p.needs_admin(record.mode) and system and not is_admin():
        kept = back.kept.record
        return run_as_admin(inner, [f"bring back FreeRDP {kept.server_version} (kit {kept.kit_release}) and keep "
                                    f"{record.server_version} beside it"])
    return _do(_inner_parser().parse_args(inner[1:]))


# --- status, restart -------------------------------------------------------------------------


def cmd_status(args) -> int:
    """The server at a glance, read-only, no administrator rights. Exit as an LSB status: 0 running,
    3 not running, 4 nothing installed here."""
    from rdp_kit_server import previous

    p = plat()
    records = rec.find()
    if not records:
        say(previous.STATUS_NONE)
        return 4
    from rdp_kit_server import update

    newer = update.Beside()  # asks nobody unless `update --auto on` was typed
    running, lines = p.status(records[0])
    start = p.start_line(records[0]) if hasattr(p, "start_line") else None
    if start:  # the product owner: the settings line in status too (item 9)
        from rdp_kit_server import settings

        at = next((i + 1 for i, line in enumerate(lines) if line.startswith("Video:")), len(lines))
        lines.insert(at, settings.line(start[1], settings.system_name(sys.platform)))
    for line in lines:
        say(line)
    newer.say()
    return 0 if running else 3


def cmd_update(args) -> int:
    from rdp_kit_server import update

    return update.run(args)


def cmd_link(args) -> int:
    """FreeRDP Web's ready link for this server, and each of its parts under a title (the owner, 2026-12-07: the web
    page is another system and may not know the server), read-only. Exit 0, 1 a part is missing, 4 nothing
    installed here."""
    from rdp_kit_server import previous

    p = plat()
    records = rec.find()
    if not records:
        say(previous.STATUS_NONE)
        return 4
    # Windows and macOS run it as an administrator: under sudo the link is still for the one who ran it
    me = getpass.getuser() if sys.platform.startswith("linux") else installing_user()
    lines, code = p.link(records[0], me if args.user is None else args.user)
    for line in lines:
        say(line)
    return code

def pair_ok_to_restart(p, mode: str) -> None:
    """Asked twice: as this user before anybody is asked anything, and with the administrator's eyes before the
    server is stopped (on Windows and macOS only those can see its certificate and key)."""
    if hasattr(p, "cert_folder"):
        from rdp_kit_server import certpair

        certpair.stop_restart(*p.cert_folder(mode))


def cmd_restart(args) -> int:
    """The server started again, so it reads its settings again (its own settings files too), the
    clients asked about first, then one administrator step where install needed one."""
    from rdp_kit_server import previous

    p = plat()
    records = rec.find()
    if not records:
        say(previous.RESTART_NONE)
        return 2
    record = records[0]
    pair_ok_to_restart(p, record.mode)
    previous.restarting_ok(p.restart_clients(record))  # before any password is asked
    inner = ["_do", "restart", "--mode", record.mode]
    system = bool(record.path) and rec.system_dir() in (record.path.parent, *record.path.parent.parents)
    if p.needs_admin(record.mode) and system and not is_admin():
        return run_as_admin(inner, [previous.RESTART_WHY])
    return _do(_inner_parser().parse_args(inner[1:]))


# --- allow / deny ------------------------------------------------------------------------


def cmd_access(args) -> int:
    """C10: who may open the session manager's socket (its group), with one sudo."""
    if not sys.platform.startswith("linux"):
        raise Stop(f"{args.command} is for Linux's session manager on a socket")
    record = next((r for r in rec.find() if r.mode == "sesman"), None)
    where = lis.of(record) if record else None
    if not where or not where.socket:
        say(f"{args.command} is for a session manager on a socket (install --socket). Here any account "
            f"logs in with its own password over {where.text() if where else '127.0.0.1:3388'}; nothing to change.")
        return 0
    inner = ["_do", args.command, "--mode", "sesman", "--who", args.user]
    if is_admin():
        return _do(_inner_parser().parse_args(inner[1:]))
    verb = "let" if args.command == "allow" else "stop"
    return run_as_admin(inner, [f"{verb} {args.user} open the socket {where.socket} (the group {lis.SOCKET_GROUP})"])


# --- desktop -----------------------------------------------------------------------------


def cmd_desktop(args) -> int:
    """C6: the session manager's desktop for your next new session, as yourself (no root)."""
    if not sys.platform.startswith("linux"):
        raise Stop("desktop is for Linux's session manager")
    from pathlib import Path

    from rdp_kit_server import desktop, drive
    from rdp_kit_server import linux as lx

    home = Path.home()
    now = desktop.chosen(home)
    if not args.word:
        if now in desktop.WORDS:
            say(f"Your next new session from the session manager: {desktop.NAMES[now]} ({desktop.path(home)}).")
        elif now:
            say(f"{desktop.path(home)} says {now!r}, which the session manager doesn't know: it starts GNOME. "
                f"Choose one: {TOOL} desktop {'|'.join(desktop.WORDS)}")
        else:
            say("Your next new session from the session manager: GNOME (the default). "
                f"Another: {TOOL} desktop {'|'.join(desktop.WORDS[1:])}")
        return 0
    target = desktop.choose(home, args.word)
    desktop.forget_note(home)
    say(f"Your next new session from the session manager: {desktop.NAMES[args.word]} (written to {target}).")
    ends = lx.stop_other_shadows(args.word) if any(r.mode == "sesman" for r in rec.find()) else False
    if args.word in lx.BESIDE:
        say("It starts beside a desktop you already have; that one stays as it is.")
    else:
        say("A session you already have keeps its desktop: sign out of it for the next one to be "
            f"{desktop.NAMES[args.word]}.")
    if ends:
        say(f"A connection to the other desktop ends now: connect again for {desktop.NAMES[args.word]}.")
    notes = [c for c in (desktop.readiness(args.word, drive.distro()),) if c]
    if args.word == "plasma":
        kde = lx._udmabuf(home, os.environ.get("USER") or "")
        if kde:
            notes.append(kde)
    if not any(r.mode == "sesman" for r in rec.find()):
        notes.append(Check("desktop", INFO, "the session manager isn't installed here, and only it reads this "
                           "choice", f"{TOOL} install --mode sesman (or --mode headless)"))
    for note in notes:
        say(f"Note: {note.text}")
        say(f"   -> {note.fix}")
    return 0


# --- uninstall ---------------------------------------------------------------------------


def cmd_uninstall(args) -> int:
    from rdp_kit_server import previous

    p = plat()
    records = rec.find()
    for step in (getattr(p, "CAMERA", None), getattr(p, "FIREWALL", None), getattr(p, "USB", None)):
        extra = rec.load(p.record_dir(step)) if step else None  # Linux: a user-unit install's root steps
        if extra:
            records.append(extra)
    worst, hub_gone = _hub().uninstall()
    if not records:
        if not hub_gone:
            say("rdp-kit-server installed nothing here: nothing to remove.")
        return worst
    for record in records:
        if record.mode in previous.MODE_NAMES and hasattr(p, "clients"):
            previous.removing_says(p.clients(record))
        system = bool(record.path) and rec.system_dir() in (record.path.parent, *record.path.parent.parents)
        inner = ["_do", "uninstall", "--mode", record.mode]
        if args.end_sessions:
            inner.append("--end-sessions")
        if p.needs_admin(record.mode) and system and not is_admin():
            why = [f"remove what its install put here ({record.mode}): "
                   + ", ".join(_item_text(i) for i in record.items)]
            code = run_as_admin(inner, why)
        else:
            code = _do(_inner_parser().parse_args(inner[1:]))
        worst = max(worst, code)
        if code == 0 and record.mode == "sesman":
            from pathlib import Path

            from rdp_kit_server import desktop

            gone = desktop.undo_install(Path.home())
            if gone:
                say(f"removed {gone} (install had chosen your desktop there)")
    if worst == 0:
        from rdp_kit_server import update

        update.forget()
    return worst


def _hub():
    """The session hub's commands."""
    from rdp_kit_server import hub

    return hub


def _item_text(item: dict) -> str:
    if item["kind"] == "member":
        return f"{item['user']} in the group {item['group']}"
    if item["kind"] == "group":
        return f"the group {item['name']}"
    if item["kind"] == "emptydir":
        return f"{item['path']} (if empty)"
    if item["kind"] == "prestart":
        return f"{item['user']} on the pre-start list {item['path']}"
    return item.get("path") or item.get("name") or item.get("app") or item["kind"]


# --- the part that runs with the rights ----------------------------------------------------


def _do(args) -> int:
    if args.log_to:  # Windows' elevated process: its output goes back through this file
        out = open(args.log_to, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stderr = out
    if args.bundle:
        from pathlib import Path
        bundle.SERVER = Path(args.bundle)
    p = plat()
    if args.action == "install" and args.go_back:  # `update`: the old server comes back when the new one is silent
        from rdp_kit_server import update

        args.go_back, args.log_to = False, None
        return update.guarded(p, args.mode, lambda: _do(args))
    try:
        if args.action == "camera":  # Linux, a user-unit install's --enable-/--disable-camera
            p.camera_step(bool(args.camera), args.for_user)
            return 0
        if args.action == "usb":  # Linux, a user-unit install's --enable-usb / --disable-usb
            p.usb_step(usb_asked(args) or [], args.for_user)
            return 0
        if args.action == "rollback":  # Linux and Windows
            from rdp_kit_server import previous

            back = p.back_plan(args.mode)
            if not args.wider and previous.reached_by_more(*back.reach()):  # not what was said yes to
                previous.settings_back_ok(*back.reach(), False)
            p.rollback(back)
            _hub().follow(args.mode)
            _hub().service_follows(args.mode)
            return 0
        if args.action == "restart":
            record = rec.load(p.record_dir(args.mode))
            if not record:
                from rdp_kit_server import previous

                say(previous.RESTART_NONE)
                return 2
            pair_ok_to_restart(p, record.mode)
            p.restart(record)
            return 0
        if args.action in ("allow", "deny"):  # Linux, the session manager's socket
            record = rec.load(p.record_dir(args.mode))
            (p.allow if args.action == "allow" else p.deny)(record, args.who)
            return 0
        if args.action == "firewall":  # Linux, a user-unit install's --open-firewall
            where = lis.from_options(args.bind, args.port, None) or lis.Listen()
            p.firewall_step(where, bool(args.udp), qc.resolve(quic_asked(args) or 0, where.port))
            return 0
        if args.action == "install":
            server = need_server()
            asked = lis.from_options(args.bind, args.port, args.socket, args.missing_address)
            video = video_asked(args)
            if sys.platform.startswith("linux"):  # None: an update keeps its listener
                p.install(args.mode, asked.port if asked else None, server, args.headless_user,
                          args.for_user, listen=asked, udp=args.udp, video=video, camera=args.camera,
                          firewall=args.open_firewall, tcp_congestion=args.tcp_congestion, usb=usb_asked(args),
                          quic=quic_asked(args), web_origins=web_asked(args), web_host=web_host_asked(args),
                          prestart=args.prestart, free_memory=args.free_memory_after,
                          web_gateway=args.web_gateway)
                _hub().follow(args.mode)
            else:  # an update without --port keeps the port it has, as on Linux
                had = rec.load(p.record_dir(args.mode))
                port = asked.port if asked else (had.port if had else DEFAULT_PORT)
                record = p.install(args.mode, port, server, args.headless_user, args.for_user, video=video,
                                   listen=asked, udp=args.udp, firewall=args.open_firewall,
                                   quic=quic_asked(args), web_origins=web_asked(args), web_host=web_host_asked(args),
                                   **({"camera": args.camera} if sys.platform == "win32" else {}))
                _hub().follow(args.mode)
                _hub().service_follows(args.mode)  # an update is a plain install here
                if quic_asked(args):  # with the rights to read the certificates: the link itself, now
                    lines, shown = p.link_after_install(record, args.for_user or "")
                    for line in lines:
                        say(line)
                    if shown:
                        return direct.LINK_SHOWN
            return 0
        record = rec.load(p.record_dir(args.mode))
        if not record:
            say("rdp-kit-server installed nothing here: nothing to remove.")
            return 0
        # the kept version first: it sits beside the server, in a folder install made (Windows'
        # %ProgramFiles%\rdp-kit-server, an emptydir item) that its item leaves alone while not empty
        for line in getattr(p, "remove_previous", lambda mode: [])(args.mode):
            say(line)
        failed = []
        for item in reversed(record.items):
            try:
                p.undo(item, record, args.end_sessions)
            except Exception as e:  # one item that fails keeps its place in the record
                failed.append(item)
                say(f"   could not undo {_item_text(item)}: {e}")
        if failed:
            record.items = [i for i in record.items if i in failed]
            record.save()
            say(f"rdp-kit-server: {len(failed)} of its items are still here; its record "
                f"{record.path} keeps them: run {TOOL} uninstall again")
            return 1
        # the session manager's servers made certificates in each user's home: a full uninstall takes them too
        for line in getattr(p, "sweep_stores", lambda record: [])(record):
            say(line)
        rec.remove(record)
        say(f"Removed: everything rdp-kit-server installed ({record.mode}).")
        return 0
    except (Stop, lis.ListenError) as e:
        say(f"rdp-kit-server: {e}")
        if args.action == "install":
            left = rec.load(p.record_dir(args.mode))
            if left and left.items:
                say(f"What it did put here is in its record: {TOOL} uninstall removes it.")
            elif left:
                rec.remove(left)
        return getattr(e, "code", 2)
    finally:
        if args.log_to:
            sys.stdout.flush()


def _inner_parser() -> argparse.ArgumentParser:
    inner = argparse.ArgumentParser(prog="rdp-kit-server _do", allow_abbrev=False)
    inner.add_argument("action", choices=["install", "uninstall", "camera", "firewall", "allow", "deny",
                                          "rollback", "usb", "restart"])
    inner.add_argument("--who")  # allow / deny
    inner.add_argument("--mode", required=True)
    inner.add_argument("--port", type=int)  # these three only when install was given them
    inner.add_argument("--bind")
    inner.add_argument("--socket")
    inner.add_argument("--missing-address", choices=lis.MISSING_CHOICES)
    add_switches(inner, with_help=False)  # None: keep it as it is
    inner.add_argument("--bundle")
    inner.add_argument("--headless-user")
    inner.add_argument("--for-user")
    inner.add_argument("--end-sessions", action="store_true")
    inner.add_argument("--go-back", action="store_true")
    inner.add_argument("--wider", action="store_true")  # rollback: said yes to
    inner.add_argument("--log-to")
    return inner


# --- doctor ------------------------------------------------------------------------------


def doctor_checks() -> tuple[list[Check], bundle.Server | None]:
    p = plat()
    server = bundle.bundled()
    records = rec.find()
    checks: list[Check] = []
    if not records:
        checks.append(Check("installed", OFF, "not installed", f"{TOOL} install"))
        if sys.platform != "darwin":  # a hub may stand here alone
            checks.extend(_hub()._service().checks())
        return checks, server
    from rdp_kit_server import previous, settings

    for record in records:
        # R1 (the product owner's words, item 9): how it runs in status's words
        how = previous.MODE_NAMES.get(record.mode, record.mode)
        checks.append(Check("installed", OK, f"installed: FreeRDP {record.server_version} (kit {record.kit_release}), "
                            f"{how}, {record.history()}"))
        start = p.start_line(record) if hasattr(p, "start_line") else None
        if start:  # the line the server starts with, in words (item 9)
            parsed = settings.parse(start[1])
            risky = settings.open_without_login(parsed)  # -auth where other computers reach it: warn
            h264 = p.h264_here(record) if hasattr(p, "h264_here") else None  # Linux: the GPU's or none
            checks.append(Check("settings", WARN if risky else INFO,
                                settings.words(parsed, settings.system_name(sys.platform), h264),
                                f"{TOOL} install --bind 127.0.0.1" if risky else "",
                                note=settings.RAW_HINT.format(tool=TOOL)))
        where = lis.of(record)
        checks.extend(listen_checks(where))
        checks.extend(p.doctor(record, server))
        if where.socket:
            checks.append(Check("firewall", OK, "firewall: nothing to open (the server listens on a "
                                "socket only; clients come in over SSH)"))
        elif where.local():
            checks.append(Check("firewall", OK, f"firewall: nothing to open (the server listens on "
                                f"{where.addresses()} only; clients come in over SSH)"))
        elif len(where.binds) == 1:
            # the product owner's words: TLS checks the password before any screen is shown
            checks.append(Check("firewall", WARN, f"listening on {where.text()}: other computers can "
                                "reach this server directly, without SSH; the password is the only lock",
                                f"{TOOL} install --bind 127.0.0.1 (or --socket), "
                                "then connect over SSH"))
        else:  # a list: one line per address other computers reach (the product owner's words)
            checks.extend(Check("firewall", WARN, f"{lis.bracketed(a)} is reachable by other computers on that "
                                "network, without SSH") for a in where.reachable())
    checks.extend(_hub().checks())
    return checks, server


def listen_checks(where: lis.Listen) -> list[Check]:
    """The "port" line (its id kept for --json readers): does the listener answer."""
    if not where.socket:
        local = " (this computer only)" if where.local() else ""
        if listens(where.port, host=where.probe_host()):
            return [Check("port", OK, f"listening on {where.text()}{local}")]
        return [Check("port", FIX, f"nothing listens on {where.text()}", "see the line on it running")]
    group = lis.SOCKET_GROUP
    state = lis.probe_socket(where.socket)
    if state == lis.ANSWERS:
        return [Check("port", OK, f"listening on {where.socket} (group {group})")]
    if state == lis.NOT_A_SOCKET:
        return [Check("port", FIX, f"{where.socket} is there but is not a socket: the server cannot "
                      "listen on it", f"move it away, then: sudo systemctl restart {SESMAN_UNIT}")]
    if state in (lis.MISSING, lis.REFUSED):
        return [Check("port", FIX, f"nothing listens on {where.socket}", "see the line on it running")]
    # DENIED: the socket is there, this user may not open it
    member, active = _in_group(group)
    if member and not active:
        return [Check("port", INFO, f"you were added to {group}; this login doesn't have it yet",
                      f'log in again or run "newgrp {group}"')]
    if member:
        return [Check("port", INFO, f"{where.socket} is there but does not let you in (group {group})",
                      f"sudo systemctl restart {SESMAN_UNIT}")]
    return [Check("port", INFO, f"{where.socket} is there; only root and the group {group} can open it, "
                  "and you are not in it", f"sudo usermod -aG {group} \"$USER\", then log in again")]


SESMAN_UNIT = "freerdp-shadow-sesman"


def _in_group(name: str) -> tuple[bool, bool]:
    """(this user is in the group, this login has it)."""
    import grp
    import pwd

    try:
        group = grp.getgrnam(name)
        me = pwd.getpwuid(os.getuid())
    except KeyError:
        return False, False
    member = me.pw_name in group.gr_mem or me.pw_gid == group.gr_gid
    return member, group.gr_gid in os.getgroups() or os.getgid() == group.gr_gid


MARK = {OK: "ok  ", FIX: "FIX ", WARN: "WARN", INFO: "info", OFF: "--  "}


def cmd_doctor(args) -> int:
    if getattr(args, "raw", False):  # the server's start line as it is (item 9: doctor says it in words)
        p, records = plat(), rec.find()
        lines = [s[0] for r in records if hasattr(p, "start_line") and (s := p.start_line(r))]
        for line in lines:
            say(line)
        if not records:
            from rdp_kit_server import previous

            say(previous.STATUS_NONE)
        return 0 if lines else 2
    checks, server = doctor_checks()
    installed = not any(c.id == "installed" and c.status == OFF for c in checks)
    code = 2 if not installed else (1 if any(c.status == FIX for c in checks) else 0)
    if args.json:
        print(json.dumps({"tool": __version__,
                          "bundled": asdict(server) | {"path": str(server.path)} if server else None,
                          "installed": installed, "checks": [asdict(c) for c in checks]},
                         indent=2, ensure_ascii=False))
        return code
    carries = (f"carries the server {server.version} (kit {server.kit_release})" if server
               else "carries no server for this platform")
    say(f"rdp-kit-server {__version__} doctor ({carries}); read-only, no administrator rights")
    for c in checks:
        say(f"  {MARK[c.status]}  {c.text}")
        for note in c.note.splitlines():
            say(f"        {note}")
        if c.fix and c.status != OK:
            say(f"        -> {c.fix}")
    return code


# --- main --------------------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    from rdp_kit_server import previous

    top = argparse.ArgumentParser(
        prog="rdp-kit-server", allow_abbrev=False,
        description="Install, check and remove rdp-release-kit's FreeRDP shadow server: "
                    "this computer's own screen over RDP, on 127.0.0.1:3388 by default.")
    top.add_argument("--version", action="version", version=f"rdp-kit-server {__version__}")
    sub = top.add_subparsers(dest="command", required=True)
    i = sub.add_parser("install", help="install the server the platform's way (asks for admin rights once)",
                       allow_abbrev=False)
    i.add_argument("--port", type=int, help=f"the port to listen on ({DEFAULT_PORT})")
    i.add_argument("--bind", metavar="ADDRESS[,ADDRESS…]",  # the product owner's words
                   help="where the server listens (up to 5 addresses, one port; default 127.0.0.1: this "
                        "computer only, reached over SSH)")
    i.add_argument("--missing-address", choices=lis.MISSING_CHOICES, metavar="retry|error",
                   help="Linux session manager: an address that isn't there yet at start: retry every 5 s "
                        "and serve the others meanwhile (retry, the default), or refuse to start (error)")
    i.add_argument("--socket", nargs="?", const=lis.DEFAULT_SOCKET, metavar="PATH",
                   help=f"listen on a Unix socket instead of a port (default {lis.DEFAULT_SOCKET}; "
                        f"Linux session manager; group {lis.SOCKET_GROUP})")
    i.add_argument("--mode", choices=["sesman", "user-unit", "headless"],
                   help="Linux only; install picks it by your desktop. sesman: the session manager, shares the GNOME, "
                        "KDE Plasma or sway you're logged in to, for every user. headless: the same, and starts a desktop "
                        "for you when you aren't logged in. user-unit: your own desktop only, no root; also for X11 "
                        "desktops.")
    add_switches(i, with_help=True)
    i.add_argument("--dry-run", action="store_true",
                   help="show what install would change here, and change nothing (no administrator rights)")
    # what `update` adds (and an older version's `update`, so it stays): update.guarded
    i.add_argument("--go-back", action="store_true", help=argparse.SUPPRESS)
    i.epilog = "--socket and --bind/--port can't be used together."
    i.set_defaults(run=cmd_install)
    up = sub.add_parser("update", help="get the newest version, check it and put it here; every setting stays, and the "
                        "server you have comes back by itself if the new one doesn't answer", allow_abbrev=False)
    what = up.add_mutually_exclusive_group()
    what.add_argument("--check", action="store_true",
                      help="look once, change nothing: one question to GitHub for the list of our releases")
    what.add_argument("--auto", choices=["on", "off"],
                      help="on: status looks too, once a day and only at a terminal (off as it comes)")
    up.set_defaults(run=cmd_update)
    r = sub.add_parser("rollback", help="go back to the version the last update replaced (Linux, Windows); "
                       "rollback again goes forward", allow_abbrev=False)
    r.add_argument("--dry-run", action="store_true", help="show what rollback would do, and change nothing")
    r.add_argument("--wider", action="store_true", help=previous.WIDER_HELP)
    r.set_defaults(run=cmd_rollback)
    u = sub.add_parser("uninstall", help="remove exactly what install put here")
    u.add_argument("--end-sessions", action="store_true",
                   help="Linux session manager: also end the headless GNOME sessions it started")
    u.set_defaults(run=cmd_uninstall)
    for name, text in (("allow", "Linux session manager on a socket: let another user connect"),
                       ("deny", "Linux session manager on a socket: stop a user connecting")):
        a = sub.add_parser(name, help=text, allow_abbrev=False)
        a.add_argument("user", help="the account's name on this computer")
        a.set_defaults(run=cmd_access)
    k = sub.add_parser("desktop", help="Linux session manager: the desktop of your next new session",
                       allow_abbrev=False)
    k.add_argument("word", nargs="?", choices=["gnome", "plasma", "sway", "soul"],
                   help="gnome (the default), plasma, sway or soul; without it, says which one you have")
    k.set_defaults(run=cmd_desktop)
    s = sub.add_parser("status", help="is the server running, where it listens, how many clients are connected "
                       "(read-only, no administrator rights)")
    s.set_defaults(run=cmd_status)
    ln = sub.add_parser("link", help="FreeRDP Web's ready link for this server, and its parts under titles: the "
                        "WebTransport address and certificate SHA-256s, the RDP certificate's SHA-256 (read-only)")
    ln.add_argument("--user", help="the user name the page fills in (default: yours; --user '' for none)")
    ln.set_defaults(run=cmd_link)
    rs = sub.add_parser("restart", help="start the server again so it reads its settings again (asks first if "
                        "clients are connected)")
    rs.set_defaults(run=cmd_restart)
    d = sub.add_parser("doctor", help="check it, read-only, with a fix for each problem")
    d.add_argument("--json", action="store_true")
    d.add_argument("--raw", action="store_true", help="print the line the server starts with, as it is")
    d.set_defaults(run=cmd_doctor)
    _hub().add_parser(sub)
    return top


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv[:1] == ["_do"]:
            return _do(_inner_parser().parse_args(argv[1:]))
        if argv[:1] == ["_hub"]:
            return _hub().run_inner(argv[1:])
        args = parser().parse_args(argv)
        return args.run(args)
    except Stop as e:
        say(f"rdp-kit-server: {e}")
        return e.code
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
