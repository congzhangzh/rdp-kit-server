"""Linux: the kit's systemd units, as its README and the site's "Get a server" lines do it.

- sesman (the default, the site's): the session manager as a system unit, root's,
  the server in /opt/freerdp-host; every user reaches their own GNOME session.
- user-unit (--user-unit, no root): the shadow server in your own desktop session,
  the server in ~/.local/opt/freerdp-host. Works with X11 desktops too (Xfce, MATE).
Both listen on 127.0.0.1:3388 (one or the other).
"""

from __future__ import annotations

import grp
import os
import pwd
import re
import shutil
from pathlib import Path

from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server, manifest_version
from rdp_kit_server.checks import FIX, INFO, OFF, OK, Check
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


def record_dir(mode: str) -> Path:
    return rec.system_dir() if mode == "sesman" else rec.user_dir()


def needs_admin(mode: str) -> bool:
    return mode == "sesman"


def why_admin(mode: str, port: int, headless_user: str | None) -> list[str]:
    why = [f"copy the server to {OPT}", f"add the system unit {SESMAN}"]
    if headless_user:
        why.append(f"let {headless_user} have a headless GNOME session (the group {HEADLESS})")
    return why + ["keep a record of what it added (so uninstall removes exactly that)"]

def with_port(text: str, port: int) -> str:
    text = re.sub(r"--port \d+", f"--port {port}", text)
    return re.sub(r"/port:\d+", f"/port:{port}", text)


def _systemd(scope: str) -> list[str]:
    return ["systemctl", "--user"] if scope == "user" else ["systemctl"]


def _has_systemd() -> bool:
    return Path("/run/systemd/system").is_dir()


# --- install -----------------------------------------------------------------------------


def install(mode: str, port: int, server: Server, headless_user: str | None = None,
            for_user: str | None = None) -> rec.Record:
    """Runs as root for sesman, as the user for user-unit. for_user: who asked (sudo's user)."""
    if not _has_systemd():
        raise Stop("this computer does not run systemd; the kit's server needs it on Linux")
    folder = record_dir(mode)
    old = rec.load(folder)
    other = rec.load(rec.user_dir() if mode == "sesman" else rec.system_dir())
    if other:
        raise Stop(f"rdp-kit-server already installed the server here as {other.mode}: "
                   "run rdp-kit-server uninstall first")
    if old and old.mode != mode:
        raise Stop(f"rdp-kit-server installed it as {old.mode}: run rdp-kit-server uninstall first")
    opt, units, unit, scope = ((OPT, SYSTEM_UNITS, SESMAN, "system") if mode == "sesman"
                               else (user_opt(), user_units(), USER_UNIT, "user"))
    if not old:
        for there in (opt, units / unit):
            if there.exists():
                raise Stop(f"{there} is there, but rdp-kit-server did not install it (an install by "
                           f"hand from the site?). Remove that one first: {SITE_REMOVE[mode]}")
        if listens(port):
            raise Stop(f"something already listens on 127.0.0.1:{port}. Stop it, or choose "
                       "another port: rdp-kit-server install --port <port> (never 3389)")
        record = rec.new(folder, mode=mode, port=port, server_version=server.version,
                         kit_release=server.kit_release)
        record.save()
    else:
        record = old
        say(f"== updating {old.server_version} (kit {old.kit_release}) to {server.version} "
            f"(kit {server.kit_release})")
        run([*_systemd(scope), "stop", unit], check=False)
        record.server_version, record.kit_release, record.port = (
            server.version, server.kit_release, port)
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
        state = home / ".config" / "freerdp" / "shadow"
        if not state.exists() and not any(i.get("path") == str(state) for i in record.items):
            for parent in [p for p in reversed(state.parents) if home in p.parents and not p.exists()]:
                done("emptydir", path=str(parent))
            done("state", path=str(state))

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
    done("dir", path=str(opt))

    say(f"== {units / unit}")
    if not units.exists():
        created = [p for p in reversed([units, *units.parents]) if not p.exists()]
        units.mkdir(parents=True)
        for parent in created:
            done("emptydir", path=str(parent))
    text = with_port((server.path / unit).read_text(encoding="utf-8"), port)
    (units / unit).write_text(text, encoding="utf-8")
    os.chmod(units / unit, 0o644)
    done("file", path=str(units / unit))
    done("unit", name=unit, scope=scope)

    if headless_user:
        _add_headless(record, headless_user)

    say(f"== starting {unit}")
    run([*_systemd(scope), "daemon-reload"])
    run([*_systemd(scope), "enable", "--now", unit])
    if mode == "sesman" and not wait_listens(port, 15):
        raise Stop(f"{unit} started but does not listen on 127.0.0.1:{port}: "
                   f"sudo journalctl -u {unit.removesuffix('.service')}")
    return record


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
    elif kind == "dir":
        if remove_tree(Path(item["path"])):
            say(f"== removed {item['path']}")
    elif kind in ("emptydir", "state"):
        path = Path(item["path"])
        if kind == "state" and path.exists():
            shutil.rmtree(path)
            say(f"== removed {path} (the server's own certificate)")
        try:
            path.rmdir()
        except OSError:
            pass
    elif kind == "member":
        run(["gpasswd", "-d", item["user"], item["group"]], check=False)
        say(f"== {item['user']} is out of {item['group']} again")
    elif kind == "group":
        members = _group_members(item["name"])
        if members:
            say(f"   kept the group {item['name']}: {', '.join(members)} still in it")
        else:
            run(["groupdel", item["name"]], check=False)
            say(f"== removed the group {item['name']}")
    else:
        say(f"   (unknown item {kind}: left alone)")


def _group_members(name: str) -> list[str]:
    try:
        return list(grp.getgrnam(name).gr_mem)
    except KeyError:
        return []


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
            "rdp-kit-server uninstall --end-sessions")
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

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    me = os.environ.get("USER") or ""
    if sesman:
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
                "another desktop (Xfce, MATE, KDE on X11): rdp-kit-server uninstall, then "
                "rdp-kit-server install --user-unit; no desktop session: rdp-kit-server install --headless"))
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

    checks.append(_camera(me))
    checks.append(_encoder(opt / "bin" / "freerdp-shadow-cli"))
    checks.append(_ssh())
    return checks


def _version(opt: Path, record: rec.Record, bundled: Server | None) -> Check:
    have = manifest_version(opt)
    if not have:
        return Check("version", FIX, f"{opt} has no server", "rdp-kit-server install")
    if bundled and have != bundled.version:
        return Check("version", INFO, f"a newer server comes with this rdp-kit-server: {bundled.version} "
                     f"(kit {bundled.kit_release}), installed {have}",
                     "rdp-kit-server install (it updates in place)")
    return Check("version", OK, f"the server is {have} (kit {record.kit_release})")


def _camera(me: str) -> Check:
    names = []
    for name in Path("/sys/class/video4linux").glob("video*/name"):
        try:
            names.append((name.parent.name, name.read_text(encoding="utf-8").strip()))
        except OSError:
            pass
    ours = [dev for dev, label in names if label == "FreeRDP Camera"]
    if not ours:
        loaded = Path("/sys/module/v4l2loopback").exists()
        return Check("camera", INFO,
                     "no \"FreeRDP Camera\" device: a client's camera will not show up here (optional)",
                     ("sudo modprobe -r v4l2loopback; " if loaded else
                      "install v4l2loopback (Debian, Ubuntu: sudo apt install v4l2loopback-dkms), then ")
                     + "sudo modprobe v4l2loopback exclusive_caps=1 card_label=\"FreeRDP Camera\"")
    dev = Path("/dev") / ours[0]
    if not os.access(dev, os.W_OK):
        return Check("camera", INFO, f"{dev} is \"FreeRDP Camera\" but {me or 'you'} cannot write it",
                     'sudo usermod -aG video "$USER", then log in again')
    return Check("camera", OK, f"{dev} is \"FreeRDP Camera\"")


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


def connect_lines(record: rec.Record) -> list[str]:
    from rdp_kit_server import CLIENT_HINT
    return [f"To connect from another computer: ssh -L 13388:127.0.0.1:{record.port} <user>@<this computer>,",
            f"then open 127.0.0.1:13388 in a client (e.g. {CLIENT_HINT}).",]
