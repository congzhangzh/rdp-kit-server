"""install --enable-usb=<vid:pid>,… (Linux, off by default; the RM's brief 2026-12-02 on Boss Cong's
word): the kit README's USB steps done by the tool, as root: the group freerdp-usb and the user in
it, the udev rule, vhci-hcd now and at every boot, and the server's environment in its unit.
Recorded, shown by the dry run, taken back by --disable-usb and uninstall, kept by an update and
put back by rollback. Only listed devices: there is no "all"."""

from __future__ import annotations

import getpass
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_safe_update import newer, old_bundle, snapshot
from test_udp import linux_only

from rdp_kit_server import TOOL, cli
from rdp_kit_server import record as rec
from rdp_kit_server import usb as usbhost
from rdp_kit_server.checks import INFO, OK
from rdp_kit_server.util import Stop

pytestmark = linux_only

ENV = ["Environment=FREERDP_SHADOW_USB=on", "Environment=FREERDP_SHADOW_USB_ALLOW=0781:5581,046d:c52b"]


@pytest.fixture
def host(monkeypatch, tmp_path):
    """/etc and /sys in tmp_path: the module installed, not loaded; no group freerdp-usb yet."""
    etc = tmp_path / "etc"
    monkeypatch.setattr(usbhost, "LOAD_FILE", etc / "modules-load.d" / "freerdp-usb.conf")
    monkeypatch.setattr(usbhost, "RULE_FILE", etc / "udev" / "rules.d" / "70-freerdp-usb-host.rules")
    monkeypatch.setattr(usbhost, "HELPER_FILE", tmp_path / "usr" / "local" / "libexec" / "rdp-kit-server-usb-owner")
    monkeypatch.setattr(usbhost, "POLKIT_FILE", etc / "polkit-1" / "rules.d" / "49-rdp-kit-server-usb.rules")
    monkeypatch.setattr(usbhost, "FILES", (usbhost.LOAD_FILE, usbhost.RULE_FILE, usbhost.HELPER_FILE,
                                           usbhost.POLKIT_FILE))
    monkeypatch.setattr(usbhost, "SYS_MODULE", tmp_path / "sys" / "module" / "vhci_hcd")
    monkeypatch.setattr(usbhost, "VHCI", tmp_path / "sys" / "devices" / "platform" / "vhci_hcd.0")
    # SELinux off (Debian, Ubuntu) unless a test mounts it: tmp_path/sys/fs/selinux/enforce
    monkeypatch.setattr(usbhost, "SELINUX_FS", tmp_path / "sys" / "fs" / "selinux")
    monkeypatch.setattr(usbhost, "SELINUX_FILE", tmp_path / "usr" / "local" / "share" / "rdp-kit-server" /
                        "rdp_kit_server_usb.cil")
    monkeypatch.setattr(usbhost, "OWNERS", str(tmp_path / "run" / "freerdp-sesman" / "usb-owners"))
    state = {"installed": True, "group": False, "members": set(), "ran": [], "modules": set(), "semodule": 0}

    def run(cmd, check=True, quiet=False, timeout=120):
        state["ran"].append(cmd)
        code = 0
        if cmd[:2] == ["modinfo", "vhci-hcd"]:
            code = 0 if state["installed"] else 1
        elif cmd[:2] == ["modprobe", "vhci-hcd"]:
            usbhost.SYS_MODULE.mkdir(parents=True, exist_ok=True)
        elif cmd[0] == "groupadd":
            state["group"] = True
        elif cmd[0] == "usermod":
            state["members"].add(cmd[-1])
        elif cmd[:2] == ["semodule", "-i"]:
            code = state["semodule"]
            if code == 0:
                state["modules"].add(usbhost.SELINUX_MODULE)
        elif cmd[:2] == ["semodule", "-r"]:
            code = 0 if cmd[2] in state["modules"] else 1
            state["modules"].discard(cmd[2])
        return subprocess.CompletedProcess(cmd, code, "", "")

    monkeypatch.setattr(usbhost, "run", run)
    monkeypatch.setattr(usbhost, "group_exists", lambda: state["group"])
    monkeypatch.setattr(usbhost, "in_group", lambda user: user in state["members"])
    monkeypatch.setattr(usbhost, "selinux_type_loaded", lambda: usbhost.SELINUX_MODULE in state["modules"])
    return state


def _selinux(on=True):
    """Mount (or unmount) the fake selinuxfs."""
    enforce = usbhost.SELINUX_FS / "enforce"
    if on:
        enforce.parent.mkdir(parents=True, exist_ok=True)
        enforce.write_text("1", encoding="utf-8")
    else:
        enforce.unlink(missing_ok=True)


def _record(tmp_path):
    record = rec.new(tmp_path / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
    record.save()
    return record


# --- the list ---------------------------------------------------------------------------------


def test_the_list_is_vid_pid_lower_case_each_once_in_order():
    assert usbhost.allowed("0781:5581, 046D:C52B,0781:5581") == ["0781:5581", "046d:c52b"]


@pytest.mark.parametrize("text, said", [
    ("", "needs the devices it may take, as vid:pid (there is no \"all\")"),
    ("  ", "needs the devices it may take"),
    ("all", "all is not a device: write each as vid:pid, four hex digits each, e.g. 0781:5581"),
    ("0781:558", "0781:558 is not a device"),
    ("0781:5581:1", "0781:5581:1 is not a device"),
    ("zzzz:5581", "zzzz:5581 is not a device"),
    ("0781:5581,", "(empty) is not a device")])
def test_a_list_the_server_cant_take_is_refused_with_the_form(text, said):
    with pytest.raises(Stop) as e:
        usbhost.allowed(text)
    assert said in str(e.value)
    if not text.strip():  # the PO's D3: both clients' tools
        assert "`lsusb` (Linux) or `usbipd list` (Windows) shows them." in str(e.value)


def test_the_units_environment():
    from rdp_kit_server import linux

    unit = "[Unit]\nDescription=x\n\n[Service]\nExecStart=/opt/x -- /a\n"
    on = linux.with_usb(unit, ["0781:5581", "046d:c52b"])
    assert on == "[Unit]\nDescription=x\n\n[Service]\n" + "\n".join(ENV) + "\nExecStart=/opt/x -- /a\n"
    assert linux.with_usb(on, ["0781:5581", "046d:c52b"]) == on  # once, whatever was there
    assert linux.with_usb(on, []) == unit


# --- the system part --------------------------------------------------------------------------


def test_enable_does_the_readmes_steps_and_records_each(host, tmp_path):
    record = _record(tmp_path)
    usbhost.enable(record, "alice", "apt")
    assert usbhost.LOAD_FILE.read_text(encoding="utf-8").endswith("\nvhci-hcd\n")
    # the kit README's rule, word for word
    assert usbhost.RULE_FILE.read_text(encoding="utf-8").splitlines()[1] == (
        'ACTION=="add", SUBSYSTEM=="platform", KERNEL=="vhci_hcd.0", RUN+="/bin/sh -c \'chgrp freerdp-usb '
        '/sys%p/attach /sys%p/detach && chmod g+w /sys%p/attach /sys%p/detach\'"')
    ran = host["ran"]
    assert ["groupadd", "freerdp-usb"] in ran and ["usermod", "-aG", "freerdp-usb", "alice"] in ran
    # the rule before the module, then the add event again (the README's order)
    at = {tuple(cmd[:2]): n for n, cmd in enumerate(ran)}
    assert at[("udevadm", "control")] < at[("modprobe", "vhci-hcd")] < at[("udevadm", "trigger")]
    kinds = [(i["kind"], i.get("path") or i.get("user") or i.get("name")) for i in rec.load(tmp_path / "system").items]
    assert kinds == [("group", "freerdp-usb"), ("usb-file", str(usbhost.LOAD_FILE)),
                     ("usb-file", str(usbhost.RULE_FILE)), ("usb-file", str(usbhost.HELPER_FILE)),
                     ("usb-file", str(usbhost.POLKIT_FILE)), ("member", "alice")]
    # the helper runs (as polkitd), the rule names it
    assert usbhost.HELPER_FILE.stat().st_mode & 0o777 == 0o755
    assert usbhost.POLKIT_FILE.stat().st_mode & 0o777 == 0o644
    assert f'polkit.spawn(["{usbhost.HELPER_FILE}", device, subject.user])' in usbhost.POLKIT_FILE.read_text(
        encoding="utf-8")
    # again (an update): nothing twice, and a loaded module is not loaded again
    host["ran"].clear()
    usbhost.enable(record, "alice", "apt")
    assert len(record.items) == 6 and not any(cmd[0] in ("groupadd", "usermod", "modprobe") for cmd in host["ran"])


def test_a_module_loaded_already_counts_as_installed(host, tmp_path):
    """The CI container: no modules of the runner's kernel to modinfo, but vhci-hcd loaded on the
    runner shows in /sys."""
    host["installed"] = False
    usbhost.SYS_MODULE.mkdir(parents=True)
    usbhost.enable(_record(tmp_path), None, "apt")
    assert usbhost.RULE_FILE.exists() and not any(cmd[:1] == ["modprobe"] for cmd in host["ran"])


def test_enable_stops_before_changing_anything(host, tmp_path):
    host["installed"] = False
    with pytest.raises(Stop, match=r"needs the kernel module vhci-hcd, which isn't installed: "
                                   r"sudo apt install linux-modules-extra-\$\(uname -r\)"):
        usbhost.enable(_record(tmp_path), "alice", "apt")
    host["installed"] = True
    usbhost.RULE_FILE.parent.mkdir(parents=True)
    usbhost.RULE_FILE.write_text("someone's\n", encoding="utf-8")
    with pytest.raises(Stop, match="rdp-kit-server did not write it"):
        usbhost.enable(_record(tmp_path), "alice", "apt")
    assert usbhost.RULE_FILE.read_text(encoding="utf-8") == "someone's\n" and not usbhost.LOAD_FILE.exists()
    assert all(cmd[0] == "modinfo" for cmd in host["ran"]) and not host["group"]  # only looked


# --- install: the session manager, the user's own desktop -------------------------------------


@pytest.fixture
def usb_box(box, host, monkeypatch):
    from rdp_kit_server import linux

    monkeypatch.setattr(linux, "_group_members", lambda name: [])
    return box


def test_install_with_usb_then_an_update_keeps_it_and_disable_takes_it_back(usb_box, host):
    box = usb_box
    linux = box.linux
    record = linux.install("sesman", None, box.server, for_user="alice", usb=["0781:5581", "046d:c52b"])
    unit = box.sesman_unit.read_text(encoding="utf-8")
    assert unit.split("[Service]\n", 1)[1].split("\n")[:2] == ENV
    assert record.usb == ["0781:5581", "046d:c52b"] and usbhost.RULE_FILE.exists() and "alice" in host["members"]
    assert usbhost.POLKIT_FILE.exists() and usbhost.HELPER_FILE.exists()
    # an update keeps it, in the record and the unit
    record = linux.install("sesman", None, box.server, for_user="alice")
    assert record.usb == ["0781:5581", "046d:c52b"] and box.sesman_unit.read_text(encoding="utf-8") == unit
    # another list: only the unit changes
    record = linux.install("sesman", None, box.server, for_user="alice", usb=["1050:0407"])
    assert "Environment=FREERDP_SHADOW_USB_ALLOW=1050:0407\n" in box.sesman_unit.read_text(encoding="utf-8")
    # --disable-usb: the files, the member and the group go, and the unit's environment
    record = linux.install("sesman", None, box.server, for_user="alice", usb=[])
    assert record.usb == [] and not usbhost.RULE_FILE.exists() and not usbhost.LOAD_FILE.exists()
    assert not any(usbhost.is_ours(i) for i in record.items)
    assert "FREERDP_SHADOW_USB" not in box.sesman_unit.read_text(encoding="utf-8")
    assert ["gpasswd", "-d", "alice", "freerdp-usb"] in box.ran and ["groupdel", "freerdp-usb"] in box.ran


def test_the_session_manager_names_the_rule_and_its_fix_and_a_deleted_rule_comes_back(usb_box, host, monkeypatch):
    """FreeRDP 20261207.x's session manager tells a client once when its disk will still ask for a
    password, naming the fix when the rule's file is missing: install gives it both (an older one,
    whose --help lacks --usb-polkit-rule, gets neither); that fix must really put the rule back."""
    from test_udp import exec_line

    box = usb_box
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_usb_polkit", lambda path: True)
    linux.install("sesman", None, box.server, for_user="alice", usb=["0781:5581"])
    head = exec_line(box.sesman_unit.read_text(encoding="utf-8")).partition(" -- ")[0]
    assert head.startswith("ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --usb-polkit-rule "
                           f'{usbhost.POLKIT_FILE} --usb-polkit-fix "{TOOL} install --enable-usb=0781:5581" ')
    # the rule deleted by hand: the same install, the fix named, writes it again (not "nothing to change")
    usbhost.POLKIT_FILE.unlink()
    linux.install("sesman", None, box.server, for_user="alice", usb=["0781:5581"])
    assert usbhost.POLKIT_FILE.exists() and usbhost.files_present()
    assert exec_line(box.sesman_unit.read_text(encoding="utf-8")).count("--usb-polkit-rule") == 1
    # another list: the fix follows it, once
    linux.install("sesman", None, box.server, for_user="alice", usb=["0781:5581", "046d:c52b"])
    start = exec_line(box.sesman_unit.read_text(encoding="utf-8"))
    assert start.count("--usb-polkit-fix") == 1 and '--enable-usb=0781:5581,046d:c52b"' in start
    # --disable-usb: both options go with the rest
    linux.install("sesman", None, box.server, for_user="alice", usb=[])
    assert "--usb-polkit" not in box.sesman_unit.read_text(encoding="utf-8")
    # an older session manager: no options it would refuse to start with
    monkeypatch.setattr(linux, "sesman_has_usb_polkit", lambda path: False)
    linux.install("sesman", None, box.server, for_user="alice", usb=["0781:5581"])
    assert "--usb-polkit" not in box.sesman_unit.read_text(encoding="utf-8")


def test_the_fix_the_session_manager_names_fits_its_limit_or_is_left_out():
    six = [f"0781:55{n:02d}" for n in range(6)]
    assert usbhost.sesman_options(six).endswith(f'--enable-usb={",".join(six)}"')
    assert usbhost.sesman_options(six + ["0781:5599"]) == ""  # over 100 characters: the neutral line
    assert usbhost.sesman_options([]) == ""


def test_the_user_units_server_gets_no_session_manager_options(usb_box):
    """with_usb only touches a session manager's ExecStart (the user unit's server has none of them)."""
    from rdp_kit_server.linux import with_usb

    unit = "[Service]\nExecStart=/opt/freerdp-host/bin/freerdp-shadow-cli /port:3389\n"
    assert "--usb-polkit" not in with_usb(unit, ["0781:5581"], True)


def test_an_update_asking_for_usb_without_the_module_stops_before_the_server_does(usb_box, host):
    box = usb_box
    box.linux.install("sesman", None, box.server, for_user="alice")
    box.ran.clear()
    host["installed"] = False
    with pytest.raises(Stop, match="needs the kernel module vhci-hcd"):
        box.linux.install("sesman", None, box.server, for_user="alice", usb=["0781:5581"])
    assert not any("stop" in cmd for cmd in box.ran) and not usbhost.RULE_FILE.exists()


def test_the_users_own_desktop_writes_the_environment_and_leaves_the_system_part_to_its_step(usb_box, monkeypatch):
    box = usb_box
    monkeypatch.setattr(usbhost, "enable", lambda *a: pytest.fail("not in the user's install"))
    record = box.linux.install("user-unit", None, box.server, usb=["0781:5581"])
    assert record.usb == ["0781:5581"] and not usbhost.RULE_FILE.exists()
    assert "Environment=FREERDP_SHADOW_USB_ALLOW=0781:5581\n" in box.unit.read_text(encoding="utf-8")


def test_the_usb_step_has_a_record_of_its_own_and_a_refusal_writes_nothing(usb_box, host, tmp_path):
    linux = usb_box.linux
    host["installed"] = False
    with pytest.raises(Stop, match="needs the kernel module vhci-hcd"):
        linux.usb_step(["0781:5581"], "alice")
    assert not (tmp_path / "system").exists()
    host["installed"] = True
    linux.usb_step(["0781:5581"], "alice")
    folder = linux.record_dir(linux.USB)
    assert folder == tmp_path / "system" / "usb" and rec.load(folder).usb == ["0781:5581"]
    linux.usb_step([], "alice")
    assert rec.load(folder) is None and not usbhost.RULE_FILE.exists()


def _cli(box, monkeypatch, mode="user-unit"):
    from rdp_kit_server import bundle

    monkeypatch.setattr(bundle, "SERVER", box.server.path)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: (mode, False, ""))
    asked = []

    def run_as_admin(inner, why):
        asked.append((inner, why))
        return cli._do(cli._inner_parser().parse_args(inner[1:]))

    monkeypatch.setattr(cli, "run_as_admin", run_as_admin)
    monkeypatch.setattr(box.linux, "connect_lines", lambda record: [])
    monkeypatch.setattr(box.linux, "install_hints", lambda record: [])
    return asked


def test_install_runs_the_usb_step_first_and_uninstall_takes_it_back(usb_box, host, monkeypatch, tmp_path):
    box = usb_box
    asked = _cli(box, monkeypatch)
    assert cli.main(["install", "--enable-usb=0781:5581,046D:C52B"]) == 0
    step, why = asked[0]
    assert step == ["_do", "usb", "--mode", "usb", "--for-user", step[5], "--enable-usb=0781:5581,046d:c52b"]
    assert why[0].startswith("load vhci-hcd (the kernel's virtual USB host)")
    assert rec.load(tmp_path / "user").usb == ["0781:5581", "046d:c52b"]
    assert rec.load(box.linux.record_dir(box.linux.USB)) is not None
    asked.clear()
    monkeypatch.setattr(box.linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    assert cli.main(["uninstall"]) == 0
    assert any(inner[:4] == ["_do", "uninstall", "--mode", "usb"] for inner, _ in asked)
    assert rec.load(box.linux.record_dir(box.linux.USB)) is None and not usbhost.RULE_FILE.exists()


@pytest.mark.parametrize("argv, said", [
    (["--enable-usb"], "--enable-usb needs the devices it may take"),
    (["--enable-usb=all"], "all is not a device"),
    (["--enable-usb=0781:5581", "--dry-run"], None)])
def test_a_list_is_checked_before_anything(usb_box, monkeypatch, capsys, argv, said):
    asked = _cli(usb_box, monkeypatch)
    code = cli.main(["install", *argv])
    out = capsys.readouterr().out
    if said:
        assert code == 2 and said in out and not asked and "the FreeRDP shadow server" not in out
    else:  # the dry run: the step said, nothing done
        assert code == 0 and not asked and "USB, with one sudo of its own: load vhci-hcd" in out
        assert "+Environment=FREERDP_SHADOW_USB_ALLOW=0781:5581" in out


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_windows_and_macos_refuse_enable_usb_and_go_on_past_disable_usb(platform, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", platform)
    monkeypatch.setattr(cli, "need_server", lambda: pytest.fail("nothing else is looked at"))
    assert cli.main(["install", "--enable-usb=0781:5581"]) == 2
    assert "--enable-usb is for Linux: a Windows or macOS server can't take a client's USB devices yet" in \
        capsys.readouterr().out
    monkeypatch.setattr(cli, "need_server", lambda: None)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: (_ for _ in ()).throw(Stop("went on")))
    cli.main(["install", "--disable-usb"])
    out = capsys.readouterr().out
    assert out.count("--disable-usb: nothing to turn off: only the Linux server takes a client's USB devices") == 1
    assert "went on" in out


def test_the_dry_run_says_it_and_changes_nothing(usb_box, host):
    box = usb_box
    linux = box.linux
    linux.install("sesman", None, box.server, for_user="alice")
    before = snapshot(box.tmp)
    text = "\n".join(linux.describe(linux.plan("sesman", None, box.server, None, "alice", usb=["0781:5581"])))
    assert snapshot(box.tmp) == before and not any(cmd[0] in ("groupadd", "modprobe") for cmd in host["ran"])
    assert "+Environment=FREERDP_SHADOW_USB=on" in text and "USB devices: off → 0781:5581" in text
    assert f"USB: writes {usbhost.LOAD_FILE}, {usbhost.RULE_FILE}, {usbhost.POLKIT_FILE} and {usbhost.HELPER_FILE}, " \
           "loads vhci-hcd, creates the group freerdp-usb and adds alice to it" in text


# --- rollback ---------------------------------------------------------------------------------


def test_rollback_takes_usb_away_or_puts_it_back(usb_box, host):
    box = usb_box
    linux = box.linux
    linux.install("sesman", None, old_bundle(box), for_user="alice")
    linux.install("sesman", None, newer(box), for_user="alice", usb=["0781:5581"])
    assert usbhost.RULE_FILE.exists()
    linux.rollback(linux.back_plan("sesman"))  # back to before USB: the update's USB is undone
    assert not usbhost.RULE_FILE.exists() and "FREERDP_SHADOW_USB" not in box.sesman_unit.read_text(encoding="utf-8")
    assert not rec.load(box.tmp / "system").usb
    host["members"].clear()
    host["group"] = False
    linux.rollback(linux.back_plan("sesman"))  # forward again: USB put back with install's own steps
    assert usbhost.RULE_FILE.exists() and "alice" in host["members"] and host["group"]
    assert rec.load(box.tmp / "system").usb == ["0781:5581"]
    assert "Environment=FREERDP_SHADOW_USB_ALLOW=0781:5581" in box.sesman_unit.read_text(encoding="utf-8")


# --- doctor -----------------------------------------------------------------------------------


def test_doctor_names_each_state(host, monkeypatch):
    check = usbhost.check
    assert check([], "alice", "apt").status == INFO and check([], "alice", "apt").fix.startswith(
        "uvx rdp-kit-server install --enable-usb=")
    host["installed"] = False
    c = check(["0781:5581"], "alice", "apt")
    assert "vhci-hcd isn't installed" in c.text and c.fix == "sudo apt install linux-modules-extra-$(uname -r)"
    host["installed"] = True
    assert check(["0781:5581"], "alice", "apt").fix.startswith("sudo modprobe vhci-hcd")
    usbhost.SYS_MODULE.mkdir(parents=True)
    assert "udev rule" in check(["0781:5581"], "alice", "apt").text
    usbhost.RULE_FILE.parent.mkdir(parents=True)
    usbhost.RULE_FILE.write_text(usbhost.RULE_TEXT, encoding="utf-8")
    c = check(["0781:5581"], "alice", "apt")
    assert "its polkit rule is gone: a client's USB disk asks for an administrator's password" in c.text
    assert c.fix == "uvx rdp-kit-server install --enable-usb=0781:5581"
    for path, text, _mode in usbhost._contents()[2:]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    c = check(["0781:5581"], "alice", "apt")
    assert "alice isn't in the group freerdp-usb" in c.text
    assert c.fix == "sudo usermod -aG freerdp-usb alice, then sign out completely and back in"
    host["members"].add("alice")
    monkeypatch.setattr(usbhost, "_session_has_group", lambda: False)
    assert check(["0781:5581"], "alice", "apt").fix == "sign out completely (or restart) for it to take effect"
    monkeypatch.setattr(usbhost, "_session_has_group", lambda: True)
    c = check(["0781:5581", "046d:c52b"], "alice", "apt")
    assert c.status == OK and c.text == "USB from clients: 0781:5581, 046d:c52b"


@pytest.mark.parametrize("tool, hint", [
    ("apt", "sudo apt install linux-modules-extra-$(uname -r)"),
    ("dnf", "sudo dnf install kernel-modules-extra"),
    ("pacman", "install your kernel's extra modules package")])
def test_the_vhci_hint_follows_the_package_manager(tool, hint):
    """The product owner's D4."""
    assert usbhost.install_command(tool) == hint


def test_doctor_names_each_user_who_connected_without_the_group(host):
    """The product owner's D5: under the session manager each user who connects needs the group;
    doctor sees the ones whose shadow server runs and gives each their exact line."""
    host["members"].add("alice")
    lines = usbhost.others_missing(["0781:5581"], ["alice", "bob", "root"], "alice")
    assert [(c.text, c.fix) for c in lines] == [
        ("USB from clients is on (0781:5581), but bob isn't in the group freerdp-usb",
         "sudo usermod -aG freerdp-usb bob, then sign out completely and back in")]
    assert usbhost.others_missing([], ["bob"], "alice") == []


def test_shadow_users_are_the_ones_with_a_server_socket(usb_box, monkeypatch, tmp_path):
    import os

    linux = usb_box.linux
    me = os.getuid()
    (tmp_path / "run-user" / str(me)).mkdir(parents=True)
    (tmp_path / "run-user" / str(me) / "freerdp-sesman-shadow-gnome.sock").write_text("", encoding="utf-8")
    (tmp_path / "run-user" / "999999").mkdir()  # no socket: never connected, or its server stopped
    import pwd
    assert linux.shadow_users() == [pwd.getpwuid(me).pw_name]


# --- the polkit rule and its helper: a client's USB disk without an administrator's password ----

ME = getpass.getuser()
SDB1 = "usb5/5-1/5-1:1.0/host6/target6:0:0/6:0:0:0/block/sdb/sdb1"


@pytest.fixture
def owner_box(tmp_path):
    """A fake /sys with a stick on vhci port 1 (bus id 5-1, /dev/sdb1), a local disk (sda1), and the
    session manager's owner records; the helper written as install writes it."""
    sys = tmp_path / "sys"
    platform = sys / "devices" / "platform"
    vhci = platform / "vhci_hcd.0"
    (vhci / SDB1).mkdir(parents=True)
    (platform / "ahci.0" / "ata1/host0/target0:0:0/0:0:0:0/block/sda/sda1").mkdir(parents=True)
    (vhci / "status").write_text(
        "hub port sta spd dev      sockfd local_busid\n"
        "hs  0000 004 000 00000000 000000 0-0\n"
        "hs  0001 006 003 00050002 000007 5-1\n"
        "ss  0008 004 000 00000000 000000 0-0\n", encoding="utf-8")
    block = sys / "class" / "block"
    block.mkdir(parents=True)
    (block / "sdb1").symlink_to(vhci / SDB1)
    (block / "sda1").symlink_to(platform / "ahci.0" / "ata1/host0/target0:0:0/0:0:0:0/block/sda/sda1")
    owners = tmp_path / "usb-owners"
    owners.mkdir()
    helper = tmp_path / "rdp-kit-server-usb-owner"
    helper.write_text(usbhost.HELPER_TEXT, encoding="utf-8")
    helper.chmod(0o755)
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "RDP_KIT_USB_SYS": str(sys),
           "RDP_KIT_USB_OWNERS": str(owners), "RDP_KIT_USB_RECORD_UID": str(os.getuid())}

    def ask(device, user=ME):
        return subprocess.run([str(helper), device, user], env=env, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=20).returncode

    return {"ask": ask, "owners": owners, "vhci": vhci, "env": env, "block": block}


def _own(box, port="1", uid=None):
    (box["owners"] / f"vhci_hcd.0.{port}").write_text(f"{os.getuid() if uid is None else uid}\n", encoding="utf-8")


def test_the_helper_says_yes_only_for_the_users_own_stick(owner_box):
    ask = owner_box["ask"]
    assert ask("/dev/sdb1") == 1  # no record: the stock answer (a password)
    _own(owner_box)
    assert ask("/dev/sdb1") == 0 and ask("sdb1") == 0
    assert ask("/dev/sdb1", "root") == 1  # another user: not theirs
    assert ask("/dev/sda1") == 1  # a local disk: never
    assert ask("/dev/nosuch") == 1
    _own(owner_box, uid=0)
    assert ask("/dev/sdb1") == 1 and ask("/dev/sdb1", "root") == 0


@pytest.mark.parametrize("device, user", [("/dev/sdb1/..", ME), ("/dev/.hidden", ME), ("/dev/sdb1", "-u"),
                                          ("/dev/sdb1", "a b"), ("", ME), ("/dev/sdb1", "")])
def test_the_helper_refuses_odd_arguments(owner_box, device, user):
    _own(owner_box)
    assert owner_box["ask"](device, user) == 1


def test_the_helper_needs_the_port_in_use_and_a_plain_record_from_root(owner_box):
    ask = owner_box["ask"]
    _own(owner_box)
    status = owner_box["vhci"] / "status"
    text = status.read_text(encoding="utf-8")
    status.write_text(text.replace("hs  0001 006", "hs  0001 004"), encoding="utf-8")
    assert ask("/dev/sdb1") == 1  # the port is free: an old record
    status.write_text(text, encoding="utf-8")
    record = owner_box["owners"] / "vhci_hcd.0.1"
    record.unlink()
    elsewhere = owner_box["owners"].parent / "elsewhere"
    elsewhere.write_text(f"{os.getuid()}\n", encoding="utf-8")
    record.symlink_to(elsewhere)
    assert ask("/dev/sdb1") == 1  # a link: never followed
    record.unlink()
    _own(owner_box)
    owner_box["env"]["RDP_KIT_USB_RECORD_UID"] = "0"
    assert ask("/dev/sdb1") == 1  # a record root did not write


def test_the_helper_finds_a_stick_behind_a_hub_and_on_another_vhci(owner_box, tmp_path):
    ask = owner_box["ask"]
    vhci = owner_box["vhci"]
    (vhci / "usb5/5-1/5-1.2/5-1.2:1.0/host7/block/sdc").mkdir(parents=True)
    (owner_box["block"] / "sdc").symlink_to(vhci / "usb5/5-1/5-1.2/5-1.2:1.0/host7/block/sdc")
    _own(owner_box)
    assert ask("/dev/sdc") == 0  # the hub on port 1 is the user's: so is what hangs on it
    other = vhci.parent / "vhci_hcd.1"
    (other / "usb9/9-1/9-1:1.0/block/sdd").mkdir(parents=True)
    (owner_box["block"] / "sdd").symlink_to(other / "usb9/9-1/9-1:1.0/block/sdd")
    (vhci / "status.1").write_text("hub port sta spd dev      sockfd local_busid\n"
                                   "hs  0003 006 003 00090002 000007 9-1\n", encoding="utf-8")
    assert ask("/dev/sdd") == 1
    (owner_box["owners"] / "vhci_hcd.1.3").write_text(f"{os.getuid()}\n", encoding="utf-8")
    assert ask("/dev/sdd") == 0


NODE = shutil.which("node") or next(iter(sorted(Path.home().glob(".nvm/versions/node/*/bin/node"))), None)


@pytest.mark.skipif(not NODE, reason="no node to run the polkit rule")
@pytest.mark.parametrize("action, device, helper_ok, want", [
    ("org.freedesktop.udisks2.filesystem-mount-other-seat", "/dev/sdb1", True, "YES"),
    ("org.freedesktop.udisks2.eject-media-other-seat", "/dev/sdb", True, "YES"),
    ("org.freedesktop.udisks2.power-off-drive-other-seat", "/dev/sdb", True, "YES"),
    ("org.freedesktop.udisks2.encrypted-unlock-other-seat", "/dev/sdb1", True, "YES"),
    ("org.freedesktop.udisks2.filesystem-mount-other-seat", "/dev/sdb1", False, "NOT_HANDLED"),
    ("org.freedesktop.udisks2.filesystem-mount-other-seat", "", True, "NOT_HANDLED"),
    ("org.freedesktop.udisks2.filesystem-mount-system", "/dev/sda1", True, "NOT_HANDLED"),
    ("org.freedesktop.udisks2.modify-device-other-seat", "/dev/sdb1", True, "NOT_HANDLED"),
    ("org.freedesktop.login1.reboot", "", True, "NOT_HANDLED")])
def test_the_polkit_rule_only_grants_the_four_actions_for_the_owner(tmp_path, action, device, helper_ok, want):
    """The rule as polkitd runs it (ES5: polkit's duktape), with a stub polkit object: it grants only the
    four -other-seat actions, only when the helper agrees, and never says no."""
    script = tmp_path / "run.js"
    script.write_text(
        "var calls = [];\n"
        "var polkit = { Result: { YES: 'YES', NO: 'NO', NOT_HANDLED: 'NOT_HANDLED' },\n"
        "  addRule: function (f) { this.rule = f; },\n"
        "  spawn: function (argv) { calls.push(argv);\n"
        f"    if (!{json.dumps(helper_ok)}) throw new Error('exit 1'); return ''; }} }};\n"
        + usbhost.polkit_text(Path("/usr/local/libexec/rdp-kit-server-usb-owner")) +
        f"var details = {{ device: {json.dumps(device)} }};\n"
        f"var r = polkit.rule({{ id: {json.dumps(action)}, lookup: function (k) {{ return details[k]; }} }},\n"
        "                    { user: 'alice', local: false, active: true });\n"
        "console.log(JSON.stringify({ result: r, calls: calls }));\n", encoding="utf-8")
    out = subprocess.run([str(NODE), str(script)], capture_output=True, encoding="utf-8", errors="replace",
                         timeout=60, check=True).stdout
    got = json.loads(out)
    assert got["result"] == want
    if got["calls"]:
        assert got["calls"] == [["/usr/local/libexec/rdp-kit-server-usb-owner", device, "alice"]]


# --- SELinux (Fedora, RHEL): the owner records' own type, read by polkitd ------------------------


def test_without_selinux_nothing_of_it_is_written_or_run(host, tmp_path):
    """Debian and Ubuntu: no module file, no semodule, no restorecon (the PO's must 5)."""
    record = _record(tmp_path)
    usbhost.enable(record, "alice", "apt")
    assert not usbhost.SELINUX_FILE.exists()
    assert not any(cmd[0] in ("semodule", "restorecon") for cmd in host["ran"])
    assert str(usbhost.SELINUX_FILE) not in [i.get("path") for i in record.items]
    assert usbhost.files_present() and usbhost.check(["0781:5581"], "", "apt").text == "USB from clients: 0781:5581"


def test_with_selinux_enable_installs_the_module_labels_a_folder_made_before_and_disable_removes_it(host, tmp_path):
    _selinux()
    owners = Path(usbhost.OWNERS)
    owners.mkdir(parents=True)  # the session manager ran before the module: its folder needs the label
    record = _record(tmp_path)
    assert not usbhost.files_present()
    usbhost.enable(record, "alice", "dnf")
    assert usbhost.SELINUX_FILE.read_text(encoding="utf-8") == usbhost.SELINUX_TEXT
    assert ["semodule", "-i", str(usbhost.SELINUX_FILE)] in host["ran"]
    assert ["restorecon", "-R", str(owners)] in host["ran"]
    assert host["ran"].index(["semodule", "-i", str(usbhost.SELINUX_FILE)]) < host["ran"].index(
        ["restorecon", "-R", str(owners)])
    assert ("usb-file", str(usbhost.SELINUX_FILE)) in [(i["kind"], i.get("path")) for i in record.items]
    assert usbhost.files_present()
    # removed by hand: install with the same list puts it back (files_present says so)
    host["modules"].clear()
    assert not usbhost.files_present()
    usbhost.enable(record, "alice", "dnf")
    assert usbhost.SELINUX_MODULE in host["modules"]
    # --disable-usb (and uninstall: the same undo): the module out, then its file
    usbhost.disable(record, lambda item, r, e: usbhost.undo_file(Path(item["path"]))
                    if item["kind"] == "usb-file" else None)
    assert ["semodule", "-r", usbhost.SELINUX_MODULE] in host["ran"]
    assert not usbhost.SELINUX_FILE.exists() and not host["modules"]


def test_a_module_semodule_refuses_leaves_usb_on_and_the_doctor_says_it(host, tmp_path, capsys):
    _selinux()
    host["semodule"] = 1
    usbhost.enable(_record(tmp_path), "alice", "dnf")
    assert "semodule could not install it" in capsys.readouterr().out
    assert usbhost.RULE_FILE.exists() and not any(cmd[0] == "restorecon" for cmd in host["ran"])


def test_doctor_names_the_selinux_states(host, monkeypatch, tmp_path):
    _selinux()
    usbhost.enable(_record(tmp_path), "alice", "dnf")
    host["members"].add("alice")
    monkeypatch.setattr(usbhost, "_session_has_group", lambda: True)
    c = usbhost.check(["0781:5581"], "alice", "dnf")
    assert c.status == OK and c.text == "USB from clients: 0781:5581; SELinux: its module is loaded"
    monkeypatch.setattr(usbhost, "owners_label", lambda: "system_u:object_r:var_run_t:s0")
    c = usbhost.check(["0781:5581"], "alice", "dnf")
    assert "have the SELinux label system_u:object_r:var_run_t:s0" in c.text
    assert c.fix == f"sudo restorecon -R {usbhost.OWNERS}"
    monkeypatch.setattr(usbhost, "owners_label", lambda: f"system_u:object_r:{usbhost.SELINUX_TYPE}:s0")
    assert usbhost.check(["0781:5581"], "alice", "dnf").status == OK
    host["modules"].clear()
    c = usbhost.check(["0781:5581"], "alice", "dnf")
    assert "SELinux has no module for its owner records" in c.text
    assert c.fix == "uvx rdp-kit-server install --enable-usb=0781:5581"


def test_the_module_grants_policykit_only_reading_the_records_folder():
    """The PO's must 1: its own type, policykit_t gets search/read/open/getattr on it, nothing wider."""
    rules = [line.strip() for line in usbhost.SELINUX_TEXT.splitlines() if line.strip().startswith("(")]
    allows = [r for r in rules if r.startswith("(allow")]
    assert allows == ["(allow policykit_t rdp_kit_usb_owners_t (dir (search getattr open read)))",
                      "(allow policykit_t rdp_kit_usb_owners_t (file (getattr open read)))"]
    assert ('(typetransition unconfined_service_t var_run_t dir "usb-owners" rdp_kit_usb_owners_t)' in rules)
    assert any(r.startswith('(filecon "/run/freerdp-sesman/usb-owners(/.*)?" any') for r in rules)
    assert not any(w in usbhost.SELINUX_TEXT for w in ("permissive", "typeattributeset domain", "neverallow"))


def test_the_type_check_asks_the_kernel_through_selinuxfs(monkeypatch, tmp_path):
    """No root: a context written to selinuxfs's context node is accepted only when the policy knows it."""
    fs = tmp_path / "selinux"
    fs.mkdir()
    monkeypatch.setattr(usbhost, "SELINUX_FS", fs)
    (fs / "context").write_bytes(b"")
    assert usbhost.selinux_type_loaded()
    assert (fs / "context").read_bytes() == b"system_u:object_r:rdp_kit_usb_owners_t:s0\0"
    (fs / "context").unlink()
    (fs / "context").mkdir()  # a write that fails: the kernel's EINVAL for an unknown type
    assert not usbhost.selinux_type_loaded()


# a folder a user may not look into: only where permission bits stop stat() (not on Windows: no geteuid, and
# chmod there only sets read-only) and not as root (root may look into any folder). A decorator evaluated
# os.geteuid() at import, so on Windows the whole file failed to load (CI run 47750926555).
unreadable_folders = pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0,
                                        reason="needs permission bits that stop stat(), as a user")


@unreadable_folders
def test_doctor_does_not_call_a_rule_it_may_not_see_gone(host, monkeypatch, tmp_path):
    """Fedora: /etc/polkit-1/rules.d is 0750 root:polkitd, so a user's doctor cannot stat the rule
    (seen on a Fedora 45 VM: "its polkit rule is gone" with the rule there)."""
    _selinux()
    usbhost.enable(_record(tmp_path), "alice", "dnf")
    host["members"].add("alice")
    monkeypatch.setattr(usbhost, "_session_has_group", lambda: True)
    rules = usbhost.POLKIT_FILE.parent
    rules.chmod(0o750)
    os.chmod(rules, 0o000)  # as a user outside root:polkitd sees it
    try:
        c = usbhost.check(["0781:5581"], "alice", "dnf")
    finally:
        os.chmod(rules, 0o750)
    assert c.status == INFO and c.fix == f"sudo {TOOL} doctor"
    assert c.text == ("USB from clients: 0781:5581; SELinux: its module is loaded; its polkit rule is in "
                      f"{rules}, which only root and polkitd may read: root's doctor checks it")
    assert "gone" not in c.text
    usbhost.POLKIT_FILE.unlink()  # really gone: still said
    assert "its polkit rule is gone" in usbhost.check(["0781:5581"], "alice", "dnf").text


def _exists_as_on_python_313(self, *, follow_symlinks=True):
    """Path.exists() as Python 3.13 has it: only a missing file is False, "permission denied" raises
    (3.14 says False for both): the install must behave the same on either."""
    try:
        self.stat(follow_symlinks=follow_symlinks)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


@unreadable_folders
@pytest.mark.parametrize("python_313", [True, False])
def test_a_users_upgrade_pass_leaves_an_unreadable_polkit_folder_to_root(host, monkeypatch, tmp_path, python_313):
    """Debian and Fedora: /etc/polkit-1/rules.d is 0750 root:polkitd. The user's pass of an upgrade with
    USB on (20261207.1 on this host: PermissionError from the precheck on Python 3.13) neither crashes nor
    decides: it can't tell, so it writes the files again and the administrator's pass checks them."""
    if python_313:
        monkeypatch.setattr(Path, "exists", _exists_as_on_python_313)
    record = _record(tmp_path)
    usbhost.enable(record, "alice", "apt")
    assert usbhost.files_present()
    rules = usbhost.POLKIT_FILE.parent
    rules.chmod(0o750)
    os.chmod(rules, 0o000)  # as a user outside root:polkitd sees it
    try:
        usbhost.precheck(record.items, "apt")  # ours, unseen: no crash, no stop
        assert not usbhost.files_present()  # can't tell: written again by root
    finally:
        os.chmod(rules, 0o750)
    with pytest.raises(Stop, match="did not write it"):  # someone else's, seen: still stops
        usbhost.precheck([], "apt")


def test_the_administrators_pass_writes_no_bytecode_into_the_users_tool_folder():
    """sudo -- python -m rdp_kit_server left root's __pycache__/*.pyc in the user's uv tool folder (seen
    on a Debian host after the 20261207.1 install): the elevated run is told not to write any."""
    from rdp_kit_server.util import self_command

    cmd = self_command(["install"])
    assert cmd[:3] == [sys.executable, "-I", "-B"] and cmd[-2:] == ["rdp_kit_server", "install"]
