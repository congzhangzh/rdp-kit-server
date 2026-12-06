"""Linux: a client's camera as "FreeRDP Camera", a v4l2loopback device (the kit's README.txt).

install --enable-camera (off by default: a kernel module, Boss Cong's word 2026-12-01) does what
README.txt tells a person to do: loads v4l2loopback now with the camera's name, writes the two
files that load it at every boot, a WirePlumber setting that lets PipeWire see it in an RDP
session, and adds the user to the group "video" (the device is root:video 0660, and the shadow
server runs as that user). Each is recorded; uninstall and
--disable-camera take them back. The module itself is the distribution's (never installed
here), and it stays loaded until the next restart.

Why it doesn't load by itself: v4l2loopback is a virtual device with no hardware, so udev never
asks for it, and Debian's package builds it but leaves loading it to the user.

Why the WirePlumber setting: apps that find cameras through PipeWire (GNOME Snapshot, browsers
through the camera portal) see only what WirePlumber's camera monitor adds, and WirePlumber
starts that monitor only for a user with an active seat ("seat-monitoring"; its logind module
calls a user with no active seat "online"). A session of the session manager has no seat, so no
camera at all showed up there, the server never saw an app read "FreeRDP Camera", and never asked
a client for a frame (his host, 2026-12-05: "0 client frames"). With the monitor on without a
seat, the same host read 84 frames from a Windows client's camera through PipeWire.

Why it is primed (a udev rule and camera_prime.py): with exclusive_caps=1 the device offers capture
only while a writer (the server) is attached, and PipeWire looks at a camera once, when it appears.
After a restart, WirePlumber (started at boot with lingering, or at sign-in) looks before the server
starts, sees an output, and no PipeWire app ever shows the camera. Primed (the server's format and
v4l2loopback's keep_format) it offers capture from the start; Chrome, which reads the device itself,
sees it as before. A server from before kit FIRST_KIT_WITH_PRIMED_SINK refuses a primed device, so
the camera is primed only with a kit from then on, and un-primed when an older one comes back.

Why the WirePlumber setting also turns off PipeWire's format cache for it: primed, the device is a
camera, but v4l2loopback (0.15.4, check_buffer_capability) lists its capture formats only while a
writer streams to it, and PipeWire keeps the first full list of formats it reads from a node
(impl-node.c, node.cache-params, on by default) until that node goes. So one look while no server
wrote (after a restart, before the server started; during a server update; pw-dump) left the
camera with no formats for good, and GNOME Camera, which takes only a camera whose formats it can
show, said "No Camera Found" (his host, 2026-12-06: the provider's 'FreeRDP Camera' with empty
caps, while the device itself listed YUYV 1280x720 at 30 fps). Uncached, every look reads the
device as it is then: with the server running, its formats.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from rdp_kit_server import TOOL, camera_prime
from rdp_kit_server.checks import INFO, OK, Check
from rdp_kit_server.util import Stop, run, say

LABEL = "FreeRDP Camera"
OPTIONS = f'exclusive_caps=1 card_label="{LABEL}"'
LOAD_FILE = Path("/etc/modules-load.d/freerdp-camera.conf")
OPTIONS_FILE = Path("/etc/modprobe.d/freerdp-camera.conf")
LOAD_TEXT = "# rdp-kit-server install --enable-camera: a client's camera as \"FreeRDP Camera\"\nv4l2loopback\n"
OPTIONS_TEXT = (f"# rdp-kit-server install --enable-camera: a client's camera as \"{LABEL}\"\n"
                f"options v4l2loopback {OPTIONS}\n")
# a name of its own since the format rule (81): a user's own copy of the older file (80, the seat setting only;
# his host had one by hand) has its name and WirePlumber loads one file of a name, the user's first
WP_DROPIN = Path("/etc/wireplumber/wireplumber.conf.d/81-freerdp-camera.conf")
OLD_WP_DROPIN = WP_DROPIN.with_name("80-freerdp-camera.conf")
WP_SEAT_TEXT = ("# rdp-kit-server install --enable-camera: WirePlumber's camera monitor runs without an active\n"
                "# seat too, so \"FreeRDP Camera\" shows up in PipeWire apps in an RDP session (which has no seat)\n"
                "wireplumber.profiles = {\n  main = {\n    monitor.camera.seat-monitoring = disabled\n  }\n}\n")
WP_TEXT = (WP_SEAT_TEXT +  # an older install wrote only this part, as OLD_WP_DROPIN
           "# and PipeWire reads its formats anew each time: it lists none while no server writes to it (a\n"
           "# restart, a server update), and a list kept from then left apps with no camera for good\n"
           "monitor.v4l2.rules = [\n  {\n"
           f"    matches = [ {{ api.v4l2.cap.card = \"{LABEL}\" }} ]\n"
           "    actions = { update-props = { node.cache-params = false } }\n  }\n]\n")
WP_RESTART = "systemctl --user restart wireplumber"


def user_wp_dropin() -> Path:
    """This user's own WirePlumber file of the same name: WirePlumber loads one file of a name, the
    user's before the system's, so it hides ours (his host, 2026-12-06: a seat-only copy named like the
    older drop-in kept the format cache on; rig-cache v3)."""
    config = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(config) / "wireplumber" / "wireplumber.conf.d" / WP_DROPIN.name
MODPROBE_D = Path("/etc/modprobe.d")
SYS_MODULE = Path("/sys/module/v4l2loopback")
VIDEO4LINUX = Path("/sys/class/video4linux")
PROC = Path("/proc")
GROUP = "video"
LOAD_NOW = f"sudo modprobe v4l2loopback {OPTIONS}"
# the first kit whose server takes a primed camera: kit 20261205.3, whose server is FreeRDP
# release-20261205.2 (b156e51b, with 9c7f5db47 "camera: take a v4l2loopback device primed with
# keep_format", the pick of 88fba028e); an older kit's server refuses a primed device. None would
# mean: no kit yet, never primed. The release manager sets it.
FIRST_KIT_WITH_PRIMED_SINK: str | None = "20261205.3"
PRIME_SIZE = (1280, 720, 30)  # the server's camera by default (FreeRDP shadow_camera.c:69-71)
PRIME_SCRIPT = Path("/usr/local/lib/rdp-kit-server/camera-prime.py")
PRIME_RULE = Path("/etc/udev/rules.d/72-freerdp-camera.rules")
PYTHON = "/usr/bin/python3"  # udev runs the primer with the system's python3 (standard library only)


PRIME_RULE_TEXT = ("# rdp-kit-server install --enable-camera: \"FreeRDP Camera\" is a camera from the start,\n"
                   "# before the server writes to it, so that PipeWire apps see it after a restart too\n")


def prime_rule_text(python: str) -> str:
    """Short and failure-safe: udev runs it after the device exists; a failure is only logged."""
    w, h, fps = PRIME_SIZE
    return (PRIME_RULE_TEXT +
            f'ACTION=="add", SUBSYSTEM=="video4linux", ATTR{{name}}=="{LABEL}", '
            f'RUN+="{python} -I {PRIME_SCRIPT} $devnode {w} {h} {fps}"\n')


def _release(text: str) -> tuple[int, int] | None:
    """YYYYMMDD.N as numbers, None for anything else."""
    day, _, n = text.strip().partition(".")
    return (int(day), int(n)) if day.isdigit() and n.isdigit() else None


def primes(kit: str) -> bool:
    """Whether the server of this kit takes a primed camera."""
    first = _release(FIRST_KIT_WITH_PRIMED_SINK) if FIRST_KIT_WITH_PRIMED_SINK else None
    mine = _release(kit or "")
    return bool(first and mine and mine >= first)


def _prime_now(*args: str) -> None:
    """The device as it is now (the rule acts only when it appears); never stops install."""
    dev = ours()
    if not dev:
        return
    try:
        line = (camera_prime.unprime(f"/dev/{dev}") if args == ("off",)
                else camera_prime.prime(f"/dev/{dev}", *PRIME_SIZE))
        say(f"   {line}")
    except OSError as e:
        say(f"   /dev/{dev}: {e.strerror}: it is {'un' if args == ('off',) else ''}primed at the next restart")


def install_command(tool: str) -> str:
    """The distribution's package for the module (README.txt's list)."""
    return {"apt": "sudo apt install v4l2loopback-dkms",
            "dnf": "sudo dnf install akmod-v4l2loopback (RPM Fusion free: https://rpmfusion.org/Configuration)",
            "pacman": "sudo pacman -S v4l2loopback-dkms linux-headers"}.get(
        tool, "install v4l2loopback from your distribution (README.txt's camera part)")


def module_installed() -> bool:
    """Loaded already (/sys), or modinfo finds it (run looks in sbin too: a user's PATH on Debian has
    no /usr/sbin, the product owner's live check of 20261202.1)."""
    return loaded() or run(["modinfo", "v4l2loopback"], check=False, quiet=True).returncode == 0


def loaded() -> bool:
    return SYS_MODULE.exists()


def devices() -> list[tuple[str, str]]:
    """(videoN, its name) of every video device."""
    found = []
    for name in sorted(VIDEO4LINUX.glob("video*/name")):
        try:
            found.append((name.parent.name, name.read_text(encoding="utf-8").strip()))
        except OSError:
            pass
    return found


def ours() -> str | None:
    """The device named "FreeRDP Camera" (videoN), if there is one."""
    return next((dev for dev, label in devices() if label == LABEL), None)


def other_options() -> list[Path]:
    """Other files in /etc/modprobe.d with options for v4l2loopback (OBS's, a person's): two sets of
    options for one module would fight, so --enable-camera stops and names them."""
    found = []
    for path in sorted(MODPROBE_D.glob("*.conf")):
        if path == OPTIONS_FILE:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if any(line.split()[:2] == ["options", "v4l2loopback"] for line in text.splitlines() if line.strip()):
            found.append(path)
    return found


def in_group(user: str) -> bool:
    import grp
    import pwd

    try:
        group = grp.getgrnam(GROUP)
        return user in group.gr_mem or pwd.getpwnam(user).pw_gid == group.gr_gid
    except KeyError:
        return False


def precheck(items: list[dict], tool: str) -> None:
    """What would stop --enable-camera, asked before install stops or changes anything: the module
    isn't installed, another file sets its options, or a file of ours is someone else's."""
    if not module_installed():
        raise Stop(f"--enable-camera needs the v4l2loopback module, which isn't installed: {install_command(tool)}")
    others = other_options()
    if others:
        raise Stop(f"{', '.join(map(str, others))} already sets options for v4l2loopback; two sets would "
                   f"fight. Add card_label=\"{LABEL}\" there by hand, or remove it, then run install again")
    for path in (LOAD_FILE, OPTIONS_FILE, WP_DROPIN, PRIME_SCRIPT, PRIME_RULE):
        mine = any(i["kind"] == "camera-file" and i["path"] == str(path) for i in items)
        if path.exists() and not mine:
            raise Stop(f"{path} is there, but rdp-kit-server did not write it: remove it first, or leave "
                       "--enable-camera out")


def enable(record, user: str | None, tool: str, kit: str = "") -> None:
    """--enable-camera, as root (precheck again: nothing is written when it stops). kit: the kit
    release of the server it is for (primed only when that server takes it)."""
    precheck(record.items, tool)
    say("== the camera (v4l2loopback as \"FreeRDP Camera\")")
    wireplumber_new = not WP_DROPIN.exists() or WP_DROPIN.read_text(encoding="utf-8") != WP_TEXT
    for item in [i for i in record.items if i["kind"] == "camera-file" and i["path"] == str(OLD_WP_DROPIN)]:
        undo_file(OLD_WP_DROPIN)  # the older drop-in: its setting is in the new one
        record.items.remove(item)
    for path, text in ((LOAD_FILE, LOAD_TEXT), (OPTIONS_FILE, OPTIONS_TEXT), (WP_DROPIN, WP_TEXT)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.chmod(path, 0o644)
        _done(record, "camera-file", path=str(path))
    if not ours():
        if loaded():  # loaded without the name: only a reload gives it one
            if run(["modprobe", "-r", "v4l2loopback"], check=False).returncode != 0:
                say("   v4l2loopback is in use (another app's camera?): \"FreeRDP Camera\" comes at the "
                    "next restart")
        if not loaded():
            run(["modprobe", "v4l2loopback", "exclusive_caps=1", f"card_label={LABEL}"], check=False)
    if user and user != "root" and not in_group(user):
        run(["usermod", "-aG", GROUP, user])
        _done(record, "member", user=user, group=GROUP)
        say(f"== added {user} to the group {GROUP}: sign out completely (or restart) for it to count")
    _prime(record, kit)
    if wireplumber_new:  # a running WirePlumber reads its settings only when it starts
        restart_wireplumbers()


UID_MIN, UID_MAX = 1000, 60000  # people's accounts (login.defs); above: the login screen's (GDM's gdm-greeter,
# 60578 on his host) and other dynamic system users


def person(uid: int, shell: str) -> bool:
    """A person's account, whose apps may want the camera: not a system one, not the login screen's (his
    host, 2026-12-06: install restarted gdm-greeter's WirePlumber too), not one that can't sign in."""
    return UID_MIN <= uid < UID_MAX and not shell.rstrip("/").endswith(("/nologin", "/false"))


def restart_wireplumbers() -> None:
    """Restarts each signed-in user's WirePlumber (through that user's own service manager), so the
    new setting counts now, not from the next sign-in: sound stops for about a second, which an
    install or update of the session manager's server, which ends the sessions anyway, can afford.
    A new WirePlumber looks at the camera afresh (no announcing again). Where it can't, it says the
    command; doctor says it again while PipeWire keeps the camera's formats."""
    import pwd

    if os.geteuid() != 0:  # install runs as root; anything else (a test, a check) never restarts a user's
        say(f"   PipeWire apps see the camera from the next sign-in (or now, as that user: {WP_RESTART})")
        return
    users = []
    for uid in sorted(wireplumbers()):
        try:
            entry = pwd.getpwuid(uid)
        except KeyError:
            continue
        if person(uid, entry.pw_shell):
            users.append(entry.pw_name)
    if not users:
        say("   PipeWire apps see the camera from the next sign-in")
        return
    for name in users:
        done = run(["systemctl", "--user", "-M", f"{name}@", "restart", "wireplumber"], check=False, quiet=True,
                   timeout=30)
        if done.returncode == 0:
            say(f"   camera: restarted WirePlumber ({name}) so apps see the camera's formats")
        else:
            say(f"   camera: couldn't restart {name}'s WirePlumber: PipeWire apps see the camera's formats from "
                f"the next sign-in, or now, as {name}: {WP_RESTART}")


def up_to_date(kit: str) -> bool:
    """Its files are as --enable-camera writes them for this kit's server (a no-op install)."""
    return WP_DROPIN.exists() and WP_DROPIN.read_text(encoding="utf-8") == WP_TEXT \
        and PRIME_RULE.exists() == primes(kit)


def _prime(record, kit: str) -> None:
    """The primer and its udev rule for a server that takes a primed camera; taken back (and the
    device un-primed) for one that doesn't, an older one coming back."""
    files = [i for i in record.items if i["kind"] == "camera-file" and i["path"] in (str(PRIME_SCRIPT),
                                                                                     str(PRIME_RULE))]
    if not primes(kit):
        for item in reversed(files):
            undo_file(Path(item["path"]))
            record.items.remove(item)
        if files:
            record.save()
        return
    python = shutil.which("python3", path="/usr/bin:/bin") or ""
    if not python:
        say(f"   no {PYTHON}: the camera isn't primed, so after a restart PipeWire apps show it only once "
            "WirePlumber restarts (systemctl --user restart wireplumber)")
        return
    new = not PRIME_RULE.exists()
    for path, text in ((PRIME_SCRIPT, Path(camera_prime.__file__).read_text(encoding="utf-8")),
                       (PRIME_RULE, prime_rule_text(python))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.chmod(path, 0o644)
        _done(record, "camera-file", path=str(path))
    run(["udevadm", "control", "--reload"], check=False)
    dev = ours()
    was_primed = camera_prime.primed(f"/dev/{dev}") if dev else None
    if new:
        _prime_now()
    _announce_if_missed(was_primed)


def disable(record, undo) -> None:
    """--disable-camera: take back what --enable-camera put here (its files, the group)."""
    mine = [i for i in record.items if i["kind"] == "camera-file"
            or (i["kind"] == "member" and i.get("group") == GROUP)]
    for item in reversed(mine):
        undo(item, record, False)
        record.items.remove(item)
    record.save()


def undo_file(path: Path) -> None:
    if path.exists():
        say(f"== removing {path}")
        path.unlink()
    if path == PRIME_RULE:  # an older server refuses a primed camera (it stays primed until a restart)
        run(["udevadm", "control", "--reload"], check=False)
        _prime_now("off")
    if path == LOAD_FILE and loaded():
        say("   v4l2loopback stays loaded until the next restart (or: sudo modprobe -r v4l2loopback)")


def _done(record, kind: str, **what) -> None:
    if not any(i["kind"] == kind and all(i.get(k) == v for k, v in what.items()) for i in record.items):
        record.add(kind, **what)


def wireplumbers() -> dict[int, bool]:
    """The users whose WirePlumber runs: uid -> whether it has its camera monitor (it loads
    libspa-v4l2 for it). Root sees every user's; a user only its own (another's maps are closed)."""
    found: dict[int, bool] = {}
    for proc in PROC.glob("[0-9]*"):
        try:
            uid = proc.stat().st_uid
            if (proc / "comm").read_text(encoding="utf-8").strip() != "wireplumber":
                continue
            maps = (proc / "maps").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found[uid] = found.get(uid, False) or "libspa-v4l2" in maps
    return found


def wireplumber_watches_cameras() -> bool | None:
    """Whether this user's running WirePlumber has its camera monitor; None when no WirePlumber of
    this user runs or /proc can't tell."""
    return wireplumbers().get(os.getuid())


def _pipewire_nodes(dev: str, uid: int) -> list[dict] | None:
    """The props of each node this user's PipeWire has of /dev/<dev> (pw-dump); None when it can't
    tell (no PipeWire of this user, no pw-dump)."""
    if not shutil.which("pw-dump"):
        return None
    cmd = ["pw-dump"]
    env = None
    if uid != os.getuid() or not os.environ.get("XDG_RUNTIME_DIR"):
        env = {"XDG_RUNTIME_DIR": f"/run/user/{uid}"}
    if uid != os.getuid():
        import pwd

        try:
            gid = pwd.getpwuid(uid).pw_gid
        except KeyError:
            return None
        cmd = ["setpriv", f"--reuid={uid}", f"--regid={gid}", "--init-groups", *cmd]
    done = run(cmd, check=False, quiet=True, timeout=10, env=env)
    if done.returncode != 0:
        return None
    try:
        objects = json.loads(done.stdout)
    except ValueError:
        return None
    nodes = []
    for obj in objects if isinstance(objects, list) else []:
        props = ((obj if isinstance(obj, dict) else {}).get("info") or {}).get("props") or {}
        if props.get("api.v4l2.path") == f"/dev/{dev}":
            nodes.append(props)
    return nodes


def pipewire_missed(dev: str, uid: int) -> bool | None:
    """Whether this user's PipeWire has the device but no camera of it. PipeWire decides once, when
    the device appears, whether it is a camera (spa v4l2-device.c emit_info: a node only when it
    offers capture), and looks again only when the device goes and comes back, or the user's access
    to it does: priming it and the server writing to it never count. So a WirePlumber that started
    while the device was no camera (unprimed, no server writing) shows no camera until it restarts
    (his host, 2026-12-06: Device "FreeRDP Camera" with no Source from a WirePlumber start 22 hours
    before, when no server ran and no primer was installed yet). None when it can't tell (no
    PipeWire of this user, no pw-dump)."""
    nodes = _pipewire_nodes(dev, uid)
    if nodes is None:
        return None
    classes = {props.get("media.class") for props in nodes}
    return "Video/Device" in classes and "Video/Source" not in classes


def pipewire_keeps_formats(dev: str, uid: int) -> bool | None:
    """Whether this user's PipeWire has the camera with its format cache on: it keeps the first list
    of formats it read, and one read while no server wrote is empty for good (GNOME Camera: "No
    Camera Found"). The WirePlumber setting turns the cache off, for a camera that appears after
    WirePlumber read it. None when it can't tell; False when there is no camera of it."""
    nodes = _pipewire_nodes(dev, uid)
    if nodes is None:
        return None
    sources = [props for props in nodes if props.get("media.class") == "Video/Source"]
    return bool(sources) and any(props.get("node.cache-params") not in (False, "false") for props in sources)


def announce_again(dev: str) -> None:
    """The device goes and comes back for udev (a synthetic remove, then add): every PipeWire drops
    it and looks at it again, and finds a camera now. The kernel's device, its /dev node and the
    server's open writer stay; the add runs the primer rule again (a no-op on a primed device). No
    WirePlumber restart, so no sound stops (a restart cuts it for about a second)."""
    syspath = str((VIDEO4LINUX / dev).resolve())
    for action in ("remove", "add"):
        run(["udevadm", "trigger", "--settle", f"--action={action}", syspath], check=False)


def _announce_if_missed(was_primed: bool | None) -> None:
    """After priming: a running PipeWire that looked at the device before it was a camera gets it
    again (only then: an app reading the camera would lose it for a moment). When no PipeWire can
    tell (no pw-dump), a device this step turned into a camera is announced again."""
    dev = ours()
    if not dev:
        return
    answers = [pipewire_missed(dev, uid) for uid, v4l2 in sorted(wireplumbers().items()) if v4l2]
    if True in answers or (answers and all(a is None for a in answers) and was_primed is not True):
        say(f"   PipeWire looked at /dev/{dev} before it was a camera: announcing it again, apps see it now")
        announce_again(dev)


def _primed_check(path: Path, kit: str) -> Check:
    """After a restart: is it a camera before the server writes to it (primed)?"""
    if not primes(kit):
        first = FIRST_KIT_WITH_PRIMED_SINK or "(not yet released)"
        return Check("camera", OK, f"{path} is \"{LABEL}\" (after a restart, PipeWire apps that start before "
                     f"the server show it from kit {first} on; until then: {WP_RESTART})")
    w, h, fps = PRIME_SIZE
    now = f"sudo {PYTHON} -I {PRIME_SCRIPT} {path} {w} {h} {fps}"
    if not PRIME_RULE.exists():
        return Check("camera", INFO, f"{path} is \"{LABEL}\", but it isn't primed when it appears: after a "
                     "restart, PipeWire apps that start before the server won't show it (optional)",
                     f"{TOOL} install --enable-camera (it writes {PRIME_RULE})")
    if camera_prime.primed(str(path)) is False:
        return Check("camera", INFO, f"{path} is \"{LABEL}\", but it isn't primed now (it was there before "
                     "the rule, or the rule failed: journalctl -b -u systemd-udevd): PipeWire apps that look "
                     "before the server starts won't show it (optional)", now)
    if pipewire_missed(path.name, os.getuid()):
        syspath = (VIDEO4LINUX / path.name).resolve()
        return Check("camera", INFO, f"{path} is \"{LABEL}\", primed, but your PipeWire looked at it before it "
                     "was a camera and doesn't look again: PipeWire apps (GNOME Snapshot, browsers through the "
                     "camera portal) don't show it (optional)",
                     f"sudo udevadm trigger --settle --action=remove {syspath} && "
                     f"sudo udevadm trigger --settle --action=add {syspath}")
    return Check("camera", OK, f"{path} is \"{LABEL}\", a camera from the start (primed)")


def check(me: str, tool: str, kit: str = "") -> Check:
    """doctor's camera line: optional, so info at most. kit: the installed server's kit release."""
    dev = ours()
    if dev:
        path = Path("/dev") / dev
        if not os.access(path, os.R_OK | os.W_OK):
            return Check("camera", INFO, f"your user can't open {path} (\"{LABEL}\"): a client's camera "
                         "won't show up here (optional)",
                         'sudo usermod -aG video "$USER", then sign out completely (or restart)')
        if not WP_DROPIN.exists() and wireplumber_watches_cameras() is not True:
            return Check("camera", INFO, f"{path} is \"{LABEL}\", but WirePlumber watches cameras only for a "
                         "user with an active seat, and an RDP session has none: apps that find cameras through "
                         "PipeWire (GNOME Snapshot, browsers through the camera portal) won't show it (optional)",
                         f"{TOOL} install --enable-camera (it writes {WP_DROPIN})")
        if wireplumber_watches_cameras() is False:
            return Check("camera", INFO, f"{path} is \"{LABEL}\", but your WirePlumber started before its camera "
                         "setting: PipeWire apps won't show it until it restarts (optional)", WP_RESTART)
        mine = user_wp_dropin()
        if WP_DROPIN.exists() and mine.exists() and mine.read_text(encoding="utf-8", errors="replace") != WP_TEXT:
            return Check("camera", INFO, f"{path} is \"{LABEL}\", but your own {mine} has the name of "
                         f"{WP_DROPIN} and hides it from WirePlumber: PipeWire apps (GNOME Camera) may find no "
                         "camera (optional)", f"rm {mine} && {WP_RESTART}")
        if pipewire_keeps_formats(dev, os.getuid()):
            ours_now = WP_DROPIN.exists() and WP_DROPIN.read_text(encoding="utf-8") == WP_TEXT
            return Check("camera", INFO, f"{path} is \"{LABEL}\", but your PipeWire keeps the first list of its "
                         "formats, empty if it looked while no server wrote to it: GNOME Camera may say \"No "
                         "Camera Found\" (optional)",
                         WP_RESTART if ours_now else f"{TOOL} install --enable-camera, then {WP_RESTART}")
        return _primed_check(path, kit)
    enable_hint = f"; at every boot: {TOOL} install --enable-camera"
    if loaded():
        return Check("camera", INFO, f"v4l2loopback is loaded, but no device is named \"{LABEL}\" "
                     "(card_label): a client's camera won't show up here (optional)",
                     f"sudo modprobe -r v4l2loopback && {LOAD_NOW}{enable_hint}")
    if module_installed():
        return Check("camera", INFO, "v4l2loopback is installed but not loaded: a client's camera won't "
                     "show up here (optional)", f"{LOAD_NOW}{enable_hint}")
    return Check("camera", INFO, f"no \"{LABEL}\" device: a client's camera won't show up here (optional)",
                 f"{install_command(tool)}, then {LOAD_NOW}{enable_hint}")
