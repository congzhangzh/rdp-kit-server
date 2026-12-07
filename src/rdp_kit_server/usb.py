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
- a polkit rule and its helper, so a USB disk a client lent opens without an administrator's
  password for the user whose session lent it (POLKIT_FILE below says why it asked one).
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
# A session from a client has no seat, and udisks asks for an administrator's password ("-other-seat"
# actions, allow_active=auth_admin_keep) for every disk not on a seat where the user has an active
# session: a client's own USB stick too (udisks udiskslinuxfilesystem.c mount, udisksdaemonutil.c
# on_user_seat = sd_uid_is_on_seat(uid, TRUE, the drive's seat), seat0 for every device).
# FreeRDP's session manager, which plugs each client device into vhci-hcd, records the port's owner
# (/run/freerdp-sesman/usb-owners/<vhci>.<port> = uid, root's); the rule asks the helper whether the
# disk sits on such a port for the asking user, and says yes for those four actions only. It never
# says no: other users, local disks and other actions keep the system's own answer. No fake seat.
HELPER_FILE = Path("/usr/local/libexec/rdp-kit-server-usb-owner")
POLKIT_FILE = Path("/etc/polkit-1/rules.d/49-rdp-kit-server-usb.rules")
OWNERS = "/run/freerdp-sesman/usb-owners"
ACTIONS = ("org.freedesktop.udisks2.filesystem-mount-other-seat",
           "org.freedesktop.udisks2.eject-media-other-seat",
           "org.freedesktop.udisks2.power-off-drive-other-seat",
           "org.freedesktop.udisks2.encrypted-unlock-other-seat")


def polkit_text(helper: Path) -> str:
    ids = ",\n               ".join(f'"{a}"' for a in ACTIONS)
    return f"""// Written by rdp-kit-server's install --enable-usb: a USB disk a client lent opens without an
// administrator's password for the user whose session lent it. A session from a client has no seat, so udisks asks
// for one ("-other-seat") for every disk; FreeRDP's session manager records who each device it
// plugged in belongs to, and the helper checks that record. This rule only grants: every other
// user and every other disk keeps the system's own answer.
polkit.addRule(function(action, subject) {{
    var ids = [{ids}];
    if (ids.indexOf(action.id) < 0)
        return polkit.Result.NOT_HANDLED;
    var device = action.lookup("device");
    if (!device)
        return polkit.Result.NOT_HANDLED;
    try {{
        polkit.spawn(["{helper}", device, subject.user]);
        return polkit.Result.YES;
    }} catch (error) {{
        return polkit.Result.NOT_HANDLED;
    }}
}});
"""


HELPER_TEXT = r"""#!/bin/sh
# rdp-kit-server install --enable-usb: asked by the polkit rule 49-rdp-kit-server-usb.rules.
# rdp-kit-server-usb-owner <device> <user>: exit 0 when <device> (/dev/sdb1) is a disk of a client's
# USB device that FreeRDP's session manager plugged into vhci-hcd for <user>, else 1.
# Reads only /sys and the session manager's owner records (root's files, "<uid>" each);
# RDP_KIT_USB_SYS, RDP_KIT_USB_OWNERS and RDP_KIT_USB_RECORD_UID are for tests.
set -u
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
sys=${RDP_KIT_USB_SYS:-/sys}
owners=${RDP_KIT_USB_OWNERS:-@OWNERS@}
record_uid=${RDP_KIT_USB_RECORD_UID:-0}
[ $# -eq 2 ] || exit 1
name=${1##*/}
case $name in ''|.*|*[!A-Za-z0-9_.-]*) exit 1 ;; esac
case $2 in ''|-*|*[!A-Za-z0-9_.@-]*) exit 1 ;; esac
# /sys/devices/platform/vhci_hcd.<n>/usb<b>/<busid>/... : the device plugged into a vhci port
path=$(readlink -f "$sys/class/block/$name") || exit 1
rest=${path#"$sys/devices/platform/"}
[ "$rest" != "$path" ] || exit 1
vhci=${rest%%/*}
case $vhci in vhci_hcd.[0-9]|vhci_hcd.[0-9][0-9]) ;; *) exit 1 ;; esac
rest=${rest#*/}
case $rest in usb[0-9]*/*) ;; *) exit 1 ;; esac
rest=${rest#*/}
busid=${rest%%/*}
case $busid in [0-9]*-[0-9]*) ;; *) exit 1 ;; esac
case $busid in *[!0-9.-]*) exit 1 ;; esac
# every vhci-hcd's status is in vhci_hcd.0: status for .0, status.<n> for the others
n=${vhci#vhci_hcd.}
status=$sys/devices/platform/vhci_hcd.0/status
[ "$n" = 0 ] || status=$status.$n
# "hs  0001 006 002 00010002 000003 5-1": port, 006 = in use, ..., the device's bus id
port=$(awk -v b="$busid" '$3 == "006" && $7 == b { print $2 + 0; exit }' "$status") || exit 1
[ -n "$port" ] || exit 1
file=$owners/$vhci.$port
[ -f "$file" ] && [ ! -L "$file" ] || exit 1
[ "$(stat -c %u "$file")" = "$record_uid" ] || exit 1
uid=$(head -n 1 "$file")
case $uid in ''|*[!0-9]*) exit 1 ;; esac
want=$(id -u -- "$2" 2>/dev/null) || exit 1
[ "$uid" = "$want" ] || exit 1
exit 0
""".replace("@OWNERS@", OWNERS)
SYS_MODULE = Path("/sys/module/vhci_hcd")
VHCI = Path("/sys/devices/platform/vhci_hcd.0")
FILES = (LOAD_FILE, RULE_FILE, HELPER_FILE, POLKIT_FILE)


# The session manager (FreeRDP 20261207.x) asks polkit, once a client's disk shows, whether its user
# would still be asked for an administrator's password, and tells the client once: with these two
# options it names the fix when this rule's file is missing (else a neutral line, as without them).
SESMAN_RULE_OPTION = "--usb-polkit-rule"
SESMAN_FIX_OPTION = "--usb-polkit-fix"
SESMAN_FIX_MAX = 100  # the session manager's limit: a longer fix gives the neutral line
SESMAN_OPTIONS = re.compile(r'[ \t]--usb-polkit-(?:rule|fix)[ \t]+(?:"[^"]*"|\S+)')


def sesman_options(allow: list[str]) -> str:
    """The session manager's options for this list: the rule's path and the command that puts it
    back (the doctor's fix); none when USB is off or the command is too long for it."""
    fix = f"{TOOL} install --enable-usb={','.join(allow)}"
    if not allow or len(fix) > SESMAN_FIX_MAX:
        return ""
    return f' {SESMAN_RULE_OPTION} {POLKIT_FILE} {SESMAN_FIX_OPTION} "{fix}"'


def files_present() -> bool:
    """Every file --enable-usb writes is there: else an install with the same list writes them again
    (the fix the doctor and the session manager name)."""
    return all(path.exists() for path in FILES)


def _contents() -> list[tuple[Path, str, int]]:
    """What enable writes: each file, its text and its mode (the helper runs as polkitd)."""
    return [(LOAD_FILE, LOAD_TEXT, 0o644), (RULE_FILE, RULE_TEXT, 0o644), (HELPER_FILE, HELPER_TEXT, 0o755),
            (POLKIT_FILE, polkit_text(HELPER_FILE), 0o644)]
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
    for path, text, mode in _contents():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        os.chmod(path, mode)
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
    if not (POLKIT_FILE.exists() and HELPER_FILE.exists()):
        return Check("usb", INFO, f"USB from clients is on ({devices}), but its polkit rule is gone: a client's "
                     "USB disk asks for an administrator's password", f"{TOOL} install --enable-usb={','.join(allow)}")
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
