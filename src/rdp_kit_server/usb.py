"""Linux: a client's USB devices plugged into this computer (MS-RDPEUSB, the kernel's vhci-hcd).

install --enable-usb=<vid:pid>,… (off by default: a kernel module, the RM's brief 2026-12-02 on
Boss Cong's word "yes, add --enable-usb to the installer") does what the kit README's "USB on the
Linux server" tells a person to do, as root:
- the group freerdp-usb, and the server's user in it (the server attaches a device by writing to
  vhci-hcd's attach file, which the udev rule gives to that group);
- the udev rule that does that, and a file that loads vhci-hcd at every boot; vhci-hcd loaded now;
- FREERDP_SHADOW_USB=on and FREERDP_SHADOW_USB_ALLOW=<the list> in the unit's environment (linux.py
  with_usb): the session manager passes FREERDP_SHADOW_* on to each user's server (FreeRDP's
  sesman_env.c), and the user unit runs the server itself.
Only the listed devices are taken: the server has no "all" (FreeRDP server/shadow/usb). Each step is
recorded; uninstall and --disable-usb take them back. The module is the distribution's (never
installed here: Ubuntu keeps it in linux-modules-extra), and it stays loaded until the next restart.
The kit's Linux host is built with WITH_SHADOW_USB=ON (rdp-release-kit build-sdl3-client.sh, checked
in its CMake cache); Windows and macOS hosts have no USB server, so it is Linux's only.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from rdp_kit_server import TOOL
from rdp_kit_server.checks import INFO, OK, Check
from rdp_kit_server.util import Stop, run, say

GROUP = "freerdp-usb"
MODULE = "vhci-hcd"
LOAD_FILE = Path("/etc/modules-load.d/freerdp-usb.conf")
LOAD_TEXT = "# rdp-kit-server install --enable-usb: a client's USB devices (the kernel's virtual USB host)\nvhci-hcd\n"
RULE_FILE = Path("/etc/udev/rules.d/70-freerdp-usb-host.rules")
# the kit README's rule: vhci-hcd's attach and detach files to the group, writable by it
RULE_TEXT = ("# rdp-kit-server install --enable-usb: the group freerdp-usb may attach a client's USB device\n"
             'ACTION=="add", SUBSYSTEM=="platform", KERNEL=="vhci_hcd.0", RUN+="/bin/sh -c '
             "'chgrp freerdp-usb /sys%p/attach /sys%p/detach && chmod g+w /sys%p/attach /sys%p/detach'\"\n")
SYS_MODULE = Path("/sys/module/vhci_hcd")
VHCI = Path("/sys/devices/platform/vhci_hcd.0")
FILES = (LOAD_FILE, RULE_FILE)
DEVICE = re.compile(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}")


# --- the list ---------------------------------------------------------------------------------

def allowed(text: str) -> list[str]:
    """--enable-usb's value as the server's list: each vid:pid (four hex digits each), lower case,
    once, in the order given. Stop with the form that works (there is no "all")."""
    if not text.strip():  # the product owner's words (installer-usb-camera-words.v1, C2, C3)
        raise Stop("--enable-usb needs the devices it may take, as vid:pid (there is no \"all\"), e.g. "
                   "--enable-usb=0781:5581,046d:c52b. On the client computer, `lsusb` (Linux) or `usbipd list` "
                   "(Windows) shows them.")
    out = []
    for part in (p.strip() for p in text.split(",")):
        if not DEVICE.fullmatch(part):
            raise Stop(f"--enable-usb: {part or '(empty)'} is not a device: write each as vid:pid, four hex digits "
                       "each, e.g. 0781:5581")
        if part.lower() not in out:
            out.append(part.lower())
    return out


def env_lines(allow: list[str]) -> list[str]:
    """The unit's environment for this list (none when USB is off)."""
    if not allow:
        return []
    return ["Environment=FREERDP_SHADOW_USB=on", f"Environment=FREERDP_SHADOW_USB_ALLOW={','.join(allow)}"]


# --- the system ---------------------------------------------------------------------------------

def loaded() -> bool:
    return SYS_MODULE.exists()


def module_installed() -> bool:
    """The module is here: loaded already, or modinfo finds it."""
    return loaded() or run(["modinfo", MODULE], check=False, quiet=True).returncode == 0


def install_command(tool: str) -> str:
    """Where the distribution keeps vhci-hcd, by package manager (the product owner's D4; the kit
    README: Ubuntu's linux-modules-extra)."""
    return {"apt": "sudo apt install linux-modules-extra-$(uname -r)",
            "dnf": "sudo dnf install kernel-modules-extra"}.get(
        tool, "install your kernel's extra modules package")


def precheck(items: list[dict], tool: str) -> None:
    """What would stop --enable-usb, asked before install stops or changes anything."""
    if not module_installed():
        raise Stop(f"--enable-usb needs the kernel module vhci-hcd, which isn't installed: {install_command(tool)}")
    for path in FILES:
        mine = any(i["kind"] == "usb-file" and i["path"] == str(path) for i in items)
        if path.exists() and not mine:
            raise Stop(f"{path} is there, but rdp-kit-server did not write it: remove it first, or leave "
                       "--enable-usb out")


def group_exists() -> bool:
    import grp

    try:
        grp.getgrnam(GROUP)
        return True
    except KeyError:
        return False


def in_group(user: str) -> bool:
    import grp
    import pwd

    try:
        group = grp.getgrnam(GROUP)
        return user in group.gr_mem or pwd.getpwnam(user).pw_gid == group.gr_gid
    except KeyError:
        return False


def enable(record, user: str | None, tool: str) -> None:
    """--enable-usb's system part, as root (precheck again: nothing is written when it stops)."""
    precheck(record.items, tool)
    say("== USB: clients can lend their devices through the kernel's virtual USB host (vhci-hcd)")
    if not group_exists():
        run(["groupadd", GROUP])
        _done(record, "group", name=GROUP)
    for path, text in ((LOAD_FILE, LOAD_TEXT), (RULE_FILE, RULE_TEXT)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.chmod(path, 0o644)
        _done(record, "usb-file", path=str(path))
    if user and user != "root" and not in_group(user):
        run(["usermod", "-aG", GROUP, user])
        _done(record, "member", user=user, group=GROUP)
        say(f"== added {user} to the group {GROUP}: sign out completely (or restart) for it to take effect")
    # the rule first, then the module: loading it is the "add" event the rule acts on; a module that
    # was loaded already gets the event again (the kit README's three commands)
    run(["udevadm", "control", "--reload"], check=False)
    if not loaded():
        run(["modprobe", MODULE], check=False)
    run(["udevadm", "trigger", "--subsystem-match=platform", "--sysname-match=vhci_hcd.0", "--action=add"],
        check=False)


def disable(record, undo) -> None:
    """--disable-usb: take back what --enable-usb put here (its files, the member, the group)."""
    mine = [i for i in record.items if is_ours(i)]
    for item in reversed(mine):
        undo(item, record, False)
        record.items.remove(item)
    record.save()


def is_ours(item: dict) -> bool:
    return (item["kind"] == "usb-file" or (item["kind"] in ("member",) and item.get("group") == GROUP)
            or (item["kind"] == "group" and item.get("name") == GROUP))


def undo_file(path: Path) -> None:
    if path.exists():
        say(f"== removing {path}")
        path.unlink()
    if path == RULE_FILE:
        run(["udevadm", "control", "--reload"], check=False)
    if path == LOAD_FILE and loaded():
        say("   vhci-hcd stays loaded until the next restart (to unload it now: sudo modprobe -r vhci-hcd)")


def _done(record, kind: str, **what) -> None:
    if not any(i["kind"] == kind and all(i.get(k) == v for k, v in what.items()) for i in record.items):
        record.add(kind, **what)


# --- doctor -------------------------------------------------------------------------------------

def _attach_ours() -> bool | None:
    """vhci-hcd's attach file belongs to the group and it may write it (None: no such file)."""
    import grp

    attach = VHCI / "attach"
    try:
        st = attach.stat()
        return st.st_gid == grp.getgrnam(GROUP).gr_gid and bool(st.st_mode & 0o020)
    except (OSError, KeyError):
        return None


def check(allow: list[str], me: str, tool: str) -> Check:
    """doctor's USB line: off (info), or on with its list and what is missing, each with its fix
    (the product owner's words, C11)."""
    if not allow:
        return Check("usb", INFO, "USB from clients: off (optional)",
                     f"{TOOL} install --enable-usb=<vid:pid>,… (`lsusb` or `usbipd list` on the client shows them)")
    devices = ", ".join(allow)
    if not module_installed():
        return Check("usb", INFO, f"USB from clients is on ({devices}), but the kernel module vhci-hcd isn't "
                     "installed: no device can be attached", install_command(tool))
    if not loaded():
        return Check("usb", INFO, f"USB from clients is on ({devices}), but vhci-hcd isn't loaded",
                     "sudo modprobe vhci-hcd (it loads by itself at the next start)")
    if not RULE_FILE.exists():
        return Check("usb", INFO, f"USB from clients is on ({devices}), but the udev rule {RULE_FILE} is gone",
                     f"{TOOL} install --enable-usb={','.join(allow)}")
    if _attach_ours() is False:
        return Check("usb", INFO, f"USB from clients is on ({devices}), but the group {GROUP} can't attach "
                     f"devices yet ({VHCI / 'attach'})",
                     "sudo udevadm trigger --subsystem-match=platform --sysname-match=vhci_hcd.0 --action=add")
    if me and me != "root" and not in_group(me):
        return Check("usb", INFO, f"USB from clients is on ({devices}), but {me} isn't in the group {GROUP}",
                     member_fix(me))
    if me and me != "root" and not _session_has_group():
        return Check("usb", INFO, f"USB from clients is on ({devices}); {me} joined the group {GROUP} "
                     "after signing in", "sign out completely (or restart) for it to take effect")
    return Check("usb", OK, f"USB from clients: {devices}")


def member_fix(user: str) -> str:
    return f"sudo usermod -aG {GROUP} {user}, then sign out completely and back in"


def others_missing(allow: list[str], users: list[str], me: str) -> list[Check]:
    """The session manager: each user who connected (their shadow server is there) must be in the
    group too; install added only the one who installed (the product owner's D5)."""
    if not allow:
        return []
    return [Check("usb-user", INFO, f"USB from clients is on ({', '.join(allow)}), but {user} isn't in the "
                  f"group {GROUP}", member_fix(user))
            for user in users if user not in (me, "root") and not in_group(user)]


def _session_has_group() -> bool:
    """This process already has the group (a group added later counts from the next sign-in)."""
    import grp

    try:
        return grp.getgrnam(GROUP).gr_gid in os.getgroups()
    except KeyError:
        return False
