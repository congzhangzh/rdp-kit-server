"""install --enable-camera (Linux session manager, off by default): v4l2loopback as "FreeRDP
Camera" now and at every boot, the user in the group video; recorded, taken back by uninstall and
--disable-camera. doctor's camera line is info at most, with the command for each state."""

from __future__ import annotations

import subprocess

import pytest
from test_udp import box, linux_only  # noqa: F401  (box: a fixture)

from rdp_kit_server import camera as cam
from rdp_kit_server import record as rec
from rdp_kit_server.checks import INFO, OK
from rdp_kit_server.util import Stop

pytestmark = linux_only


@pytest.fixture
def host(monkeypatch, tmp_path):
    """/etc, /sys and the commands in tmp_path: the module installed, not loaded; alice not in video."""
    etc = tmp_path / "etc"
    monkeypatch.setattr(cam, "LOAD_FILE", etc / "modules-load.d" / "freerdp-camera.conf")
    monkeypatch.setattr(cam, "OPTIONS_FILE", etc / "modprobe.d" / "freerdp-camera.conf")
    monkeypatch.setattr(cam, "MODPROBE_D", etc / "modprobe.d")
    monkeypatch.setattr(cam, "SYS_MODULE", tmp_path / "sys" / "module" / "v4l2loopback")
    monkeypatch.setattr(cam, "VIDEO4LINUX", tmp_path / "sys" / "class" / "video4linux")
    state = {"installed": True, "label": "FreeRDP Camera", "busy": False, "members": set(), "ran": []}

    def load(label):
        cam.SYS_MODULE.mkdir(parents=True, exist_ok=True)
        dev = cam.VIDEO4LINUX / "video0"
        dev.mkdir(parents=True, exist_ok=True)
        (dev / "name").write_text(label + "\n", encoding="utf-8")

    def run(cmd, check=True, quiet=False, timeout=120):
        state["ran"].append(cmd)
        code = 0
        if cmd[:2] == ["modinfo", "v4l2loopback"]:
            code = 0 if state["installed"] else 1
        elif cmd[:3] == ["modprobe", "-r", "v4l2loopback"]:
            if state["busy"]:
                code = 1
            else:
                import shutil
                shutil.rmtree(cam.SYS_MODULE.parent.parent)
        elif cmd[:2] == ["modprobe", "v4l2loopback"]:
            load(cmd[3].split("=", 1)[1])
        elif cmd[0] == "usermod":
            state["members"].add(cmd[-1])
        return subprocess.CompletedProcess(cmd, code, "", "")

    monkeypatch.setattr(cam, "run", run)
    monkeypatch.setattr(cam, "in_group", lambda user: user in state["members"])
    state["load"] = load
    return state


def _record(tmp_path):
    record = rec.new(tmp_path / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
    record.save()
    return record


def test_enable_loads_it_writes_both_files_and_adds_the_user(host, tmp_path):
    record = _record(tmp_path)
    cam.enable(record, "alice", "apt")
    assert cam.LOAD_FILE.read_text(encoding="utf-8").endswith("\nv4l2loopback\n")
    assert cam.OPTIONS_FILE.read_text(encoding="utf-8").endswith(
        '\noptions v4l2loopback exclusive_caps=1 card_label="FreeRDP Camera"\n')
    assert ["modprobe", "v4l2loopback", "exclusive_caps=1", "card_label=FreeRDP Camera"] in host["ran"]
    assert ["usermod", "-aG", "video", "alice"] in host["ran"]
    assert cam.ours() == "video0"
    kinds = [(i["kind"], i.get("path") or i.get("user")) for i in rec.load(tmp_path / "system").items]
    assert kinds == [("camera-file", str(cam.LOAD_FILE)), ("camera-file", str(cam.OPTIONS_FILE)), ("member", "alice")]
    # again (an update): nothing twice
    cam.enable(record, "alice", "apt")
    assert len(record.items) == 3 and host["ran"].count(["usermod", "-aG", "video", "alice"]) == 1


def test_a_module_loaded_without_the_name_is_reloaded_or_waits_for_a_restart(host, tmp_path, capsys):
    host["load"]("Dummy video device (0x0000)")
    cam.enable(_record(tmp_path), None, "apt")
    assert ["modprobe", "-r", "v4l2loopback"] in host["ran"] and cam.ours() == "video0"

    cam.LOAD_FILE.unlink()
    cam.OPTIONS_FILE.unlink()  # another install, from scratch
    host["load"]("OBS Virtual Camera")
    host["busy"] = True
    cam.enable(_record(tmp_path / "b"), None, "apt")
    assert "in use (another app's camera?)" in capsys.readouterr().out


def test_enable_stops_before_changing_anything(host, tmp_path):
    host["installed"] = False
    with pytest.raises(Stop, match="isn't installed: sudo apt install v4l2loopback-dkms"):
        cam.enable(_record(tmp_path), "alice", "apt")
    host["installed"] = True
    obs = cam.MODPROBE_D / "v4l2loopback.conf"
    obs.parent.mkdir(parents=True)
    obs.write_text("options v4l2loopback devices=1 card_label=OBS\n", encoding="utf-8")
    with pytest.raises(Stop, match="already sets options for v4l2loopback"):
        cam.enable(_record(tmp_path), "alice", "apt")
    obs.unlink()
    cam.LOAD_FILE.parent.mkdir(parents=True)
    cam.LOAD_FILE.write_text("v4l2loopback\n", encoding="utf-8")  # someone's own
    with pytest.raises(Stop, match="rdp-kit-server did not write it"):
        cam.enable(_record(tmp_path), "alice", "apt")
    assert not cam.OPTIONS_FILE.exists() and host["ran"][-1][0] == "modinfo"


def test_disable_takes_back_only_its_own(host, tmp_path):
    from rdp_kit_server import linux

    record = _record(tmp_path)
    record.add("dir", path="/opt/freerdp-host")
    cam.enable(record, "alice", "apt")
    ran = []
    monkeypatch_run = linux.run
    linux.run = lambda cmd, **k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
    try:
        cam.disable(record, linux.undo)
    finally:
        linux.run = monkeypatch_run
    assert not cam.LOAD_FILE.exists() and not cam.OPTIONS_FILE.exists()
    assert ["gpasswd", "-d", "alice", "video"] in ran
    assert [i["kind"] for i in rec.load(tmp_path / "system").items] == ["dir"]


def test_doctor_names_each_state(host, monkeypatch):
    assert cam.check("alice", "apt") == cam.Check(
        "camera", INFO, "v4l2loopback is installed but not loaded: a client's camera won't show up here (optional)",
        'sudo modprobe v4l2loopback exclusive_caps=1 card_label="FreeRDP Camera"; at every boot: '
        "uvx rdp-kit-server install --enable-camera")
    host["installed"] = False
    assert cam.check("alice", "dnf").fix.startswith("sudo dnf install akmod-v4l2loopback")
    host["load"]("Dummy video device (0x0000)")
    assert "no device is named \"FreeRDP Camera\" (card_label)" in cam.check("alice", "apt").text
    host["load"]("FreeRDP Camera")
    monkeypatch.setattr(cam.os, "access", lambda path, mode: False)
    c = cam.check("alice", "apt")
    assert (c.status, c.fix) == (INFO, 'sudo usermod -aG video "$USER", then sign out completely (or restart)')
    assert "your user can't open /dev/video0 (\"FreeRDP Camera\")" in c.text
    monkeypatch.setattr(cam.os, "access", lambda path, mode: True)
    assert cam.check("alice", "apt") == cam.Check("camera", OK, '/dev/video0 is "FreeRDP Camera"')


def test_install_with_and_without_the_camera(box, host, capsys):
    linux = box.linux
    record = linux.install("sesman", None, box.server, for_user="alice", camera=True)
    assert record.camera and cam.OPTIONS_FILE.exists() and "alice" in host["members"]
    # an update keeps it, --disable-camera takes it back
    assert linux.install("sesman", None, box.server, for_user="alice").camera
    record = linux.install("sesman", None, box.server, for_user="alice", camera=False)
    assert not record.camera and not cam.OPTIONS_FILE.exists()
    assert not any(i["kind"] == "camera-file" for i in record.items)


def test_the_users_own_desktop_refuses_it_before_anything_changes(box, host):
    with pytest.raises(Stop, match="this install runs without root"):
        box.linux.install("user-unit", None, box.server, camera=True)
    assert box.ran == [] and not cam.LOAD_FILE.exists()


def test_an_update_asking_for_a_missing_module_stops_before_the_server_does(box, host):
    linux = box.linux
    linux.install("sesman", None, box.server, for_user="alice")
    box.ran.clear()
    host["installed"] = False
    with pytest.raises(Stop, match="needs the v4l2loopback module"):
        linux.install("sesman", None, box.server, for_user="alice", camera=True)
    assert not any("stop" in cmd for cmd in box.ran)  # the session manager keeps running
