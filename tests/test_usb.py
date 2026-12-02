"""install --enable-usb=<vid:pid>,… (Linux, off by default; the RM's brief 2026-12-02 on Boss Cong's
word): the kit README's USB steps done by the tool, as root: the group freerdp-usb and the user in
it, the udev rule, vhci-hcd now and at every boot, and the server's environment in its unit.
Recorded, shown by the dry run, taken back by --disable-usb and uninstall, kept by an update and
put back by rollback. Only listed devices: there is no "all"."""

from __future__ import annotations

import subprocess

import pytest
from test_safe_update import newer, old_bundle, snapshot
from test_udp import linux_only

from rdp_kit_server import cli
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
    monkeypatch.setattr(usbhost, "FILES", (usbhost.LOAD_FILE, usbhost.RULE_FILE))
    monkeypatch.setattr(usbhost, "SYS_MODULE", tmp_path / "sys" / "module" / "vhci_hcd")
    monkeypatch.setattr(usbhost, "VHCI", tmp_path / "sys" / "devices" / "platform" / "vhci_hcd.0")
    state = {"installed": True, "group": False, "members": set(), "ran": []}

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
        return subprocess.CompletedProcess(cmd, code, "", "")

    monkeypatch.setattr(usbhost, "run", run)
    monkeypatch.setattr(usbhost, "group_exists", lambda: state["group"])
    monkeypatch.setattr(usbhost, "in_group", lambda user: user in state["members"])
    return state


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
                     ("usb-file", str(usbhost.RULE_FILE)), ("member", "alice")]
    # again (an update): nothing twice, and a loaded module is not loaded again
    host["ran"].clear()
    usbhost.enable(record, "alice", "apt")
    assert len(record.items) == 4 and not any(cmd[0] in ("groupadd", "usermod", "modprobe") for cmd in host["ran"])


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
    assert f"USB: writes {usbhost.LOAD_FILE} and {usbhost.RULE_FILE}, loads vhci-hcd, creates the group freerdp-usb " \
           "and adds alice to it" in text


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
    (tmp_path / "run-user" / str(me) / linux.SHADOW_SOCKET).write_text("", encoding="utf-8")
    (tmp_path / "run-user" / "999999").mkdir()  # no socket: never connected, or its server stopped
    import pwd
    assert linux.shadow_users() == [pwd.getpwuid(me).pw_name]
