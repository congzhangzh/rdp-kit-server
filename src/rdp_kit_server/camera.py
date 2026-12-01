"""Linux: a client's camera as "FreeRDP Camera", a v4l2loopback device (the kit's README.txt).

install --enable-camera (off by default: a kernel module, Boss Cong's word 2026-12-01) does what
README.txt tells a person to do: loads v4l2loopback now with the camera's name, writes the two
files that load it at every boot, and adds the user to the group "video" (the device is
root:video 0660, and the shadow server runs as that user). Each is recorded; uninstall and
--disable-camera take them back. The module itself is the distribution's (never installed
here), and it stays loaded until the next restart.

Why it doesn't load by itself: v4l2loopback is a virtual device with no hardware, so udev never
asks for it, and Debian's package builds it but leaves loading it to the user.
"""

from __future__ import annotations

import os
from pathlib import Path

from rdp_kit_server.checks import INFO, OK, Check
from rdp_kit_server.util import Stop, run, say

LABEL = "FreeRDP Camera"
OPTIONS = f'exclusive_caps=1 card_label="{LABEL}"'
LOAD_FILE = Path("/etc/modules-load.d/freerdp-camera.conf")
OPTIONS_FILE = Path("/etc/modprobe.d/freerdp-camera.conf")
LOAD_TEXT = "# rdp-kit-server install --enable-camera: a client's camera as \"FreeRDP Camera\"\nv4l2loopback\n"
OPTIONS_TEXT = (f"# rdp-kit-server install --enable-camera: a client's camera as \"{LABEL}\"\n"
                f"options v4l2loopback {OPTIONS}\n")
MODPROBE_D = Path("/etc/modprobe.d")
SYS_MODULE = Path("/sys/module/v4l2loopback")
VIDEO4LINUX = Path("/sys/class/video4linux")
GROUP = "video"
LOAD_NOW = f"sudo modprobe v4l2loopback {OPTIONS}"
NOT_USER_UNIT = ("--enable-camera changes the system (a kernel module, files in /etc, the group video), "
                 "and this install runs without root. Use the session manager's install "
                 "(--mode sesman), or do it by hand: README.txt's camera part")


def install_command(tool: str) -> str:
    """The distribution's package for the module (README.txt's list)."""
    return {"apt": "sudo apt install v4l2loopback-dkms",
            "dnf": "sudo dnf install akmod-v4l2loopback (RPM Fusion free: https://rpmfusion.org/Configuration)",
            "pacman": "sudo pacman -S v4l2loopback-dkms linux-headers"}.get(
        tool, "install v4l2loopback from your distribution (README.txt's camera part)")


def module_installed() -> bool:
    return run(["modinfo", "v4l2loopback"], check=False, quiet=True).returncode == 0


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
    for path in (LOAD_FILE, OPTIONS_FILE):
        mine = any(i["kind"] == "camera-file" and i["path"] == str(path) for i in items)
        if path.exists() and not mine:
            raise Stop(f"{path} is there, but rdp-kit-server did not write it: remove it first, or leave "
                       "--enable-camera out")


def enable(record, user: str | None, tool: str) -> None:
    """--enable-camera, as root (precheck again: nothing is written when it stops)."""
    precheck(record.items, tool)
    say("== the camera (v4l2loopback as \"FreeRDP Camera\")")
    for path, text in ((LOAD_FILE, LOAD_TEXT), (OPTIONS_FILE, OPTIONS_TEXT)):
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
    if path == LOAD_FILE and loaded():
        say("   v4l2loopback stays loaded until the next restart (or: sudo modprobe -r v4l2loopback)")


def _done(record, kind: str, **what) -> None:
    if not any(i["kind"] == kind and all(i.get(k) == v for k, v in what.items()) for i in record.items):
        record.add(kind, **what)


def check(me: str, tool: str) -> Check:
    """doctor's camera line: optional, so info at most."""
    dev = ours()
    if dev:
        path = Path("/dev") / dev
        if not os.access(path, os.R_OK | os.W_OK):
            return Check("camera", INFO, f"your user can't open {path} (\"{LABEL}\"): a client's camera "
                         "won't show up here (optional)",
                         'sudo usermod -aG video "$USER", then sign out completely (or restart)')
        return Check("camera", OK, f"{path} is \"{LABEL}\"")
    enable_hint = "; at every boot: uvx rdp-kit-server install --enable-camera"
    if loaded():
        return Check("camera", INFO, f"v4l2loopback is loaded, but no device is named \"{LABEL}\" "
                     "(card_label): a client's camera won't show up here (optional)",
                     f"sudo modprobe -r v4l2loopback && {LOAD_NOW}{enable_hint}")
    if module_installed():
        return Check("camera", INFO, "v4l2loopback is installed but not loaded: a client's camera won't "
                     "show up here (optional)", f"{LOAD_NOW}{enable_hint}")
    return Check("camera", INFO, f"no \"{LABEL}\" device: a client's camera won't show up here (optional)",
                 f"{install_command(tool)}, then {LOAD_NOW}{enable_hint}")
