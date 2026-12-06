"""install --enable-camera (Linux session manager, off by default): v4l2loopback as "FreeRDP
Camera" now and at every boot, the user in the group video; recorded, taken back by uninstall and
--disable-camera. doctor's camera line is info at most, with the command for each state."""

from __future__ import annotations

import subprocess

import pytest
from test_udp import linux_only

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
    monkeypatch.setattr(cam, "WP_DROPIN", etc / "wireplumber" / "wireplumber.conf.d" / "81-freerdp-camera.conf")
    monkeypatch.setattr(cam, "OLD_WP_DROPIN", etc / "wireplumber" / "wireplumber.conf.d" / "80-freerdp-camera.conf")
    monkeypatch.setattr(cam, "PROC", tmp_path / "proc")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home" / ".config"))  # never the real user's
    monkeypatch.setattr(cam, "MODPROBE_D", etc / "modprobe.d")
    monkeypatch.setattr(cam, "SYS_MODULE", tmp_path / "sys" / "module" / "v4l2loopback")
    monkeypatch.setattr(cam, "VIDEO4LINUX", tmp_path / "sys" / "class" / "video4linux")
    monkeypatch.setattr(cam, "PRIME_SCRIPT", tmp_path / "usr" / "local" / "lib" / "rdp-kit-server" / "camera-prime.py")
    monkeypatch.setattr(cam, "PRIME_RULE", etc / "udev" / "rules.d" / "72-freerdp-camera.rules")
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", None)
    monkeypatch.setattr(cam.shutil, "which", lambda name, path=None: "/usr/bin/python3")
    state = {"installed": True, "label": "FreeRDP Camera", "busy": False, "members": set(), "ran": [],
             "primer": [], "primed": None}

    def prime(device, width, height, fps):
        state["primer"].append(("prime", device, width, height, fps))
        state["primed"] = True
        return f"{device}: primed"

    def unprime(device):
        state["primer"].append(("off", device))
        state["primed"] = False
        return f"{device}: keep_format off"

    monkeypatch.setattr(cam.camera_prime, "prime", prime)
    monkeypatch.setattr(cam.camera_prime, "unprime", unprime)
    monkeypatch.setattr(cam.camera_prime, "primed", lambda device: state["primed"])

    def load(label):
        cam.SYS_MODULE.mkdir(parents=True, exist_ok=True)
        dev = cam.VIDEO4LINUX / "video0"
        dev.mkdir(parents=True, exist_ok=True)
        (dev / "name").write_text(label + "\n", encoding="utf-8")

    def run(cmd, check=True, quiet=False, timeout=120, env=None):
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


NOT_YET = ('/dev/video0 is "FreeRDP Camera" (after a restart, PipeWire apps that start before the server show it '
           "from kit (not yet released) on; until then: systemctl --user restart wireplumber)")


def _record(tmp_path):
    record = rec.new(tmp_path / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
    record.save()
    return record


def test_enable_loads_it_writes_its_files_and_adds_the_user(host, tmp_path):
    record = _record(tmp_path)
    cam.enable(record, "alice", "apt")
    assert cam.LOAD_FILE.read_text(encoding="utf-8").endswith("\nv4l2loopback\n")
    assert cam.OPTIONS_FILE.read_text(encoding="utf-8").endswith(
        '\noptions v4l2loopback exclusive_caps=1 card_label="FreeRDP Camera"\n')
    assert ["modprobe", "v4l2loopback", "exclusive_caps=1", "card_label=FreeRDP Camera"] in host["ran"]
    assert ["usermod", "-aG", "video", "alice"] in host["ran"]
    assert cam.ours() == "video0"
    kinds = [(i["kind"], i.get("path") or i.get("user")) for i in rec.load(tmp_path / "system").items]
    assert kinds == [("camera-file", str(cam.LOAD_FILE)), ("camera-file", str(cam.OPTIONS_FILE)),
                     ("camera-file", str(cam.WP_DROPIN)), ("member", "alice")]
    # again (an update): nothing twice
    cam.enable(record, "alice", "apt")
    assert len(record.items) == 4 and host["ran"].count(["usermod", "-aG", "video", "alice"]) == 1


def test_a_module_loaded_without_the_name_is_reloaded_or_waits_for_a_restart(host, tmp_path, capsys):
    host["load"]("Dummy video device (0x0000)")
    cam.enable(_record(tmp_path), None, "apt")
    assert ["modprobe", "-r", "v4l2loopback"] in host["ran"] and cam.ours() == "video0"

    cam.LOAD_FILE.unlink()
    cam.OPTIONS_FILE.unlink()
    cam.WP_DROPIN.unlink()  # another install, from scratch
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
    assert not cam.LOAD_FILE.exists() and not cam.OPTIONS_FILE.exists() and not cam.WP_DROPIN.exists()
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
    monkeypatch.setattr(cam, "wireplumber_watches_cameras", lambda: True)
    assert cam.check("alice", "apt") == cam.Check("camera", OK, NOT_YET)


def test_install_with_and_without_the_camera(box, host, capsys):
    linux = box.linux
    record = linux.install("sesman", None, box.server, for_user="alice", camera=True)
    assert record.camera and cam.OPTIONS_FILE.exists() and "alice" in host["members"]
    # an update keeps it, --disable-camera takes it back
    assert linux.install("sesman", None, box.server, for_user="alice").camera
    record = linux.install("sesman", None, box.server, for_user="alice", camera=False)
    assert not record.camera and not cam.OPTIONS_FILE.exists()
    assert not any(i["kind"] == "camera-file" for i in record.items)


def test_the_users_own_desktop_records_it_and_leaves_the_system_part_to_its_step(box, host, monkeypatch):
    """C3: a user-unit install has no root; --enable-camera's system part is its own step with one
    sudo (camera_step), before the install; the install only records the choice."""
    monkeypatch.setattr(cam, "enable", lambda *a: pytest.fail("not in the user's install"))
    record = box.linux.install("user-unit", None, box.server, camera=True)
    assert record.camera and not cam.LOAD_FILE.exists()


def test_the_camera_step_has_a_record_of_its_own(box, host, monkeypatch, tmp_path):
    linux = box.linux
    linux.camera_step(True, "alice")
    folder = linux.record_dir(linux.CAMERA)
    assert folder == tmp_path / "system" / "camera"
    record = rec.load(folder)
    assert record.camera and [i["kind"] for i in record.items] == ["camera-file"] * 3 + ["member"]
    assert cam.OPTIONS_FILE.exists() and "alice" in host["members"]
    monkeypatch.setattr(linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    linux.camera_step(False, "alice")
    assert rec.load(folder) is None and not cam.OPTIONS_FILE.exists()


def test_install_runs_the_camera_step_first_and_uninstall_takes_it_back(box, host, monkeypatch, tmp_path):
    from rdp_kit_server import bundle, cli

    monkeypatch.setattr(bundle, "SERVER", box.server.path)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: ("user-unit", False, ""))
    asked = []

    def run_as_admin(inner, why):
        asked.append((inner, why))
        return cli._do(cli._inner_parser().parse_args(inner[1:]))

    monkeypatch.setattr(cli, "run_as_admin", run_as_admin)
    monkeypatch.setattr(box.linux, "connect_lines", lambda record: [])
    monkeypatch.setattr(box.linux, "install_hints", lambda record: [])
    assert cli.main(["install", "--enable-camera"]) == 0
    step, why = asked[0]
    assert step[:3] == ["_do", "camera", "--mode"] and step[-1] == "--enable-camera"
    assert why[0] == 'load v4l2loopback as "FreeRDP Camera", now and at every start (two files in /etc)'
    assert rec.load(box.linux.record_dir(box.linux.CAMERA)) is not None and rec.load(tmp_path / "user").camera
    # the module missing (so not loaded either): the step stops, and the install doesn't run
    host["installed"] = False
    import shutil
    shutil.rmtree(cam.SYS_MODULE)
    (tmp_path / "user" / "install.json").unlink()
    assert cli.main(["install", "--enable-camera"]) == 2
    assert rec.load(tmp_path / "user") is None
    # uninstall finds the camera's record and takes it back with root rights
    host["installed"] = True
    asked.clear()
    monkeypatch.setattr(box.linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    assert cli.main(["uninstall"]) == 0
    assert any(inner[:4] == ["_do", "uninstall", "--mode", "camera"] for inner, _ in asked)
    assert rec.load(box.linux.record_dir(box.linux.CAMERA)) is None and not cam.LOAD_FILE.exists()



def test_an_update_of_a_user_unit_runs_the_camera_step_when_its_files_are_not_this_kits(box, host, monkeypatch,
                                                                                         tmp_path):
    """The product owner's row (2026-12-05, server 20261205.3): a plain update of a user unit with the camera
    on left it unprimed until `install --enable-camera` (the step ran only with a camera switch). Now an
    update runs the step itself when the saved settings have the camera on and its files aren't this kit's."""
    from test_safe_update import newer

    from rdp_kit_server import bundle, cli

    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261205.3")
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: ("user-unit", False, ""))
    asked = []

    def run_as_admin(inner, why):
        asked.append((inner, why))
        return cli._do(cli._inner_parser().parse_args(inner[1:]))

    monkeypatch.setattr(cli, "run_as_admin", run_as_admin)
    monkeypatch.setattr(box.linux, "connect_lines", lambda record: [])
    monkeypatch.setattr(box.linux, "install_hints", lambda record: [])

    def kit(version, release):
        server = newer(box, version, release)
        (server.path / "KIT_RELEASE").write_text(release + "\n", encoding="utf-8")
        monkeypatch.setattr(bundle, "SERVER", server.path)

    def camera_steps():
        return [inner for inner, _ in asked if inner[:2] == ["_do", "camera"]]

    kit("20261205.1", "20261205.2")  # a server that refuses a primed camera: no primer
    assert cli.main(["install", "--enable-camera"]) == 0
    assert rec.load(tmp_path / "user").camera and not cam.PRIME_RULE.exists()
    asked.clear()
    kit("20261205.2", "20261205.3")  # the plain update: the step again, now with the primer
    assert cli.main(["install"]) == 0
    assert [s[-1] for s in camera_steps()] == ["--enable-camera"]
    assert cam.PRIME_RULE.exists() and cam.up_to_date("20261205.3")
    assert rec.load(tmp_path / "user").camera
    asked.clear()
    assert cli.main(["install"]) == 0  # the same kit again: its files are this kit's, no step, no sudo
    assert camera_steps() == []
    asked.clear()
    kit("20261205.0", "20261205.1")  # an older kit coming back: the step takes the primer back
    assert cli.main(["install"]) == 0
    assert [s[-1] for s in camera_steps()] == ["--enable-camera"] and not cam.PRIME_RULE.exists()


def test_an_update_of_a_user_unit_with_the_camera_off_runs_no_camera_step(box, host, monkeypatch, tmp_path):
    from rdp_kit_server import bundle, cli

    monkeypatch.setattr(bundle, "SERVER", box.server.path)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: ("user-unit", False, ""))
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: pytest.fail(f"no sudo: {inner}"))
    monkeypatch.setattr(box.linux, "connect_lines", lambda record: [])
    monkeypatch.setattr(box.linux, "install_hints", lambda record: [])
    assert cli.main(["install"]) == 0
    assert cli.main(["install"]) == 0
    assert not rec.load(tmp_path / "user").camera and not cam.LOAD_FILE.exists()


def test_an_update_asking_for_a_missing_module_stops_before_the_server_does(box, host):
    linux = box.linux
    linux.install("sesman", None, box.server, for_user="alice")
    box.ran.clear()
    host["installed"] = False
    with pytest.raises(Stop, match="needs the v4l2loopback module"):
        linux.install("sesman", None, box.server, for_user="alice", camera=True)
    assert not any("stop" in cmd for cmd in box.ran)  # the session manager keeps running



def test_a_refused_camera_step_writes_nothing_not_even_its_record(box, host, tmp_path, monkeypatch):
    """CI run 46721230390: the step saved its record before its checks, so a refusal left
    /var/lib/rdp-kit-server/camera (and, after uninstall, the empty /var/lib/rdp-kit-server)."""
    linux = box.linux
    host["installed"] = False
    with pytest.raises(Stop, match="needs the v4l2loopback module"):
        linux.camera_step(True, "alice")
    assert not (tmp_path / "system").exists()
    linux.camera_step(False, "alice")  # nothing to take back: nothing made either
    assert not (tmp_path / "system").exists()
    host["installed"] = True
    linux.camera_step(True, "alice")
    monkeypatch.setattr(linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    linux.camera_step(False, "alice")
    assert not (tmp_path / "system").exists()  # the record, its folder and the empty folder above


def test_a_loaded_module_is_installed_without_asking_modinfo(host):
    """The product owner's live check of 20261202.1: install --dry-run as a user said the module
    "isn't installed" while it was loaded (modinfo is in /usr/sbin, not on a Debian user's PATH)."""
    host["installed"] = False
    host["load"]("FreeRDP Camera")
    assert cam.module_installed() and not any(cmd[0] == "modinfo" for cmd in host["ran"])


def _wireplumber(pid, maps):
    proc = cam.PROC / str(pid)
    proc.mkdir(parents=True)
    (proc / "comm").write_text("wireplumber\n", encoding="utf-8")
    (proc / "maps").write_text(maps, encoding="utf-8")


def test_wireplumber_watches_cameras_without_a_seat(host, tmp_path, capsys):
    """An RDP session of the session manager has no seat, and WirePlumber starts its camera monitor
    only for a user with an active seat: no PipeWire app saw any camera there (his host, 2026-12-05)."""
    record = _record(tmp_path)
    cam.enable(record, None, "apt")
    assert "\nwireplumber.profiles = {\n  main = {\n    monitor.camera.seat-monitoring = disabled\n  }\n}\n" in \
        cam.WP_DROPIN.read_text(encoding="utf-8")
    assert "PipeWire apps see the camera from the next sign-in" in capsys.readouterr().out  # no WirePlumber runs
    cam.enable(record, None, "apt")  # there already (an update): said once
    assert "next sign-in" not in capsys.readouterr().out


def test_pipewire_reads_the_cameras_formats_anew(host, tmp_path, capsys):
    """v4l2loopback lists no capture format while no server writes, and PipeWire kept the first list it
    read: GNOME Camera said "No Camera Found" (his host, 2026-12-06). The drop-in turns that cache off for
    "FreeRDP Camera"; an update rewrites the drop-in an older install wrote, and says when it counts."""
    record = _record(tmp_path)
    cam.enable(record, None, "apt")
    text = cam.WP_DROPIN.read_text(encoding="utf-8")
    assert text.startswith(cam.WP_SEAT_TEXT)
    assert text.endswith('monitor.v4l2.rules = [\n  {\n    matches = [ { api.v4l2.cap.card = "FreeRDP Camera" } ]\n'
                         "    actions = { update-props = { node.cache-params = false } }\n  }\n]\n")
    assert cam.up_to_date("")
    capsys.readouterr()
    cam.WP_DROPIN.write_text(cam.WP_SEAT_TEXT, encoding="utf-8")  # what an older install wrote
    assert not cam.up_to_date("")  # so an update runs the camera step
    cam.enable(record, None, "apt")
    assert cam.WP_DROPIN.read_text(encoding="utf-8") == cam.WP_TEXT and cam.up_to_date("")
    assert "PipeWire apps see the camera from the next sign-in" in capsys.readouterr().out
    assert [i["path"] for i in record.items].count(str(cam.WP_DROPIN)) >= 1


def test_an_update_moves_the_older_drop_in_to_a_name_of_its_own(host, tmp_path, monkeypatch):
    """An older install wrote 80-freerdp-camera.conf (the seat setting only); a user's own copy of that
    name hid the system's from WirePlumber (his host). The new drop-in has its own name and both
    settings; the older one, ours, goes; a user's copy of the older one stays, harmless."""
    assert cam.WP_DROPIN.name == "81-freerdp-camera.conf" and cam.OLD_WP_DROPIN.name == "80-freerdp-camera.conf"
    record = _record(tmp_path)
    cam.OLD_WP_DROPIN.parent.mkdir(parents=True)
    cam.OLD_WP_DROPIN.write_text(cam.WP_SEAT_TEXT, encoding="utf-8")
    record.items.append({"kind": "camera-file", "path": str(cam.OLD_WP_DROPIN)})
    record.save()
    assert not cam.up_to_date("")
    cam.enable(record, None, "apt")
    assert not cam.OLD_WP_DROPIN.exists() and cam.WP_DROPIN.read_text(encoding="utf-8") == cam.WP_TEXT
    paths = [i.get("path") for i in rec.load(tmp_path / "system").items]
    assert str(cam.OLD_WP_DROPIN) not in paths and str(cam.WP_DROPIN) in paths
    assert cam.up_to_date("")
    mine = tmp_path / "home" / ".config" / "wireplumber" / "wireplumber.conf.d" / "80-freerdp-camera.conf"
    mine.parent.mkdir(parents=True)
    mine.write_text(cam.WP_SEAT_TEXT, encoding="utf-8")  # his own copy of the older name: not ours to judge
    host["load"]("FreeRDP Camera")
    monkeypatch.setattr(cam.os, "access", lambda path, mode: True)
    monkeypatch.setattr(cam, "wireplumber_watches_cameras", lambda: True)
    assert "hides" not in cam.check("alice", "apt").text


def test_a_new_setting_restarts_each_signed_in_users_wireplumber(host, tmp_path, monkeypatch, capsys):
    """Restarted by the installer (the product owner, 2026-12-06: no step for the user; an update of the
    session manager's server ends the sessions anyway, a second of no sound on top costs nothing)."""
    import pwd

    monkeypatch.setattr(cam, "wireplumbers", lambda: {120: False, 1000: True, 1001: True, 1002: True, 60578: True})
    monkeypatch.setattr(cam.os, "geteuid", lambda: 0)  # as install runs
    accounts = {120: ("pipewire", "/usr/sbin/nologin"), 1000: ("alice", "/bin/bash"), 1001: ("bob", "/bin/zsh"),
                1002: ("svc", "/usr/sbin/nologin"), 60578: ("gdm-greeter", "/sbin/nologin")}
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: type("P", (), {"pw_name": accounts[uid][0],
                                                                    "pw_shell": accounts[uid][1]})())
    failing = {"bob"}

    def run(cmd, check=True, quiet=False, timeout=120, env=None):
        host["ran"].append(cmd)
        code = 1 if cmd[:2] == ["systemctl", "--user"] and cmd[3].rstrip("@") in failing else 0
        return subprocess.CompletedProcess(cmd, code, "", "")

    monkeypatch.setattr(cam, "run", run)
    record = _record(tmp_path)
    cam.enable(record, None, "apt")
    restarts = [cmd for cmd in host["ran"] if cmd[:2] == ["systemctl", "--user"]]
    assert restarts == [["systemctl", "--user", "-M", "alice@", "restart", "wireplumber"],
                        ["systemctl", "--user", "-M", "bob@", "restart", "wireplumber"]]
    # not a system account (120), one that can't sign in (svc), nor the login screen's (gdm-greeter, 60578: his
    # host's .5 install restarted it)
    out = capsys.readouterr().out
    assert "   camera: restarted WirePlumber (alice) so apps see the camera's formats\n" in out
    assert "couldn't restart bob's WirePlumber" in out and "as bob: systemctl --user restart wireplumber" in out
    cam.enable(record, None, "apt")  # the setting is there already: no second restart
    assert len([cmd for cmd in host["ran"] if cmd[:2] == ["systemctl", "--user"]]) == 2
    monkeypatch.setattr(cam.os, "geteuid", lambda: 1000)  # not root: never a user's WirePlumber
    cam.WP_DROPIN.write_text(cam.WP_SEAT_TEXT, encoding="utf-8")
    cam.enable(record, None, "apt")
    assert len([cmd for cmd in host["ran"] if cmd[:2] == ["systemctl", "--user"]]) == 2


def _pw_nodes(*props):
    import json

    return json.dumps([{"id": 40 + n, "type": "PipeWire:Interface:Node",
                        "info": {"props": {"api.v4l2.path": "/dev/video0", **p}}} for n, p in enumerate(props)])


def test_pipewire_keeps_formats_reads_the_cameras_node(host, monkeypatch):
    out = {"rc": 0, "stdout": _pw_nodes({"media.class": "Video/Device"}, {"media.class": "Video/Source"})}
    monkeypatch.setattr(cam, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, out["rc"], out["stdout"], ""))
    monkeypatch.setattr(cam.os, "getuid", lambda: 1000)
    assert cam.pipewire_keeps_formats("video0", 1000) is True  # WirePlumber without the rule: cached
    out["stdout"] = _pw_nodes({"media.class": "Video/Device"},
                              {"media.class": "Video/Source", "node.cache-params": False})
    assert cam.pipewire_keeps_formats("video0", 1000) is False  # the rule: read anew
    out["stdout"] = _pw_nodes({"media.class": "Video/Device"})
    assert cam.pipewire_keeps_formats("video0", 1000) is False  # no camera of it: another line's matter
    out["rc"] = 1
    assert cam.pipewire_keeps_formats("video0", 1000) is None


def test_doctor_says_when_pipewire_keeps_an_old_list_of_formats(host, monkeypatch, tmp_path):
    host["load"]("FreeRDP Camera")
    monkeypatch.setattr(cam.os, "access", lambda path, mode: True)
    monkeypatch.setattr(cam, "wireplumber_watches_cameras", lambda: True)
    cam.WP_DROPIN.parent.mkdir(parents=True)
    cam.WP_DROPIN.write_text(cam.WP_SEAT_TEXT, encoding="utf-8")  # an older install
    monkeypatch.setattr(cam, "pipewire_keeps_formats", lambda dev, uid: True)
    c = cam.check("alice", "apt")
    assert c.status == INFO and '"No Camera Found"' in c.text
    assert c.fix == f"{cam.TOOL} install --enable-camera, then systemctl --user restart wireplumber"
    cam.WP_DROPIN.write_text(cam.WP_TEXT, encoding="utf-8")  # updated; the running WirePlumber predates it
    assert cam.check("alice", "apt").fix == "systemctl --user restart wireplumber"
    monkeypatch.setattr(cam, "pipewire_keeps_formats", lambda dev, uid: False)
    assert cam.check("alice", "apt") == cam.Check("camera", OK, NOT_YET)
    monkeypatch.setattr(cam, "pipewire_keeps_formats", lambda dev, uid: None)  # can't tell: no line
    assert cam.check("alice", "apt").status == OK


def test_doctor_says_when_the_users_own_file_hides_ours(host, monkeypatch, tmp_path):
    """WirePlumber loads one file of a name, the user's first: his seat-only copy of the older name hid
    the kit's rule (his host, 2026-12-06; rig-cache v3). The drop-in has a name of its own now; a user's
    file of that name would hide it the same way."""
    host["load"]("FreeRDP Camera")
    monkeypatch.setattr(cam.os, "access", lambda path, mode: True)
    monkeypatch.setattr(cam, "wireplumber_watches_cameras", lambda: True)
    monkeypatch.setattr(cam, "pipewire_keeps_formats", lambda dev, uid: None)
    mine = tmp_path / "home" / ".config" / "wireplumber" / "wireplumber.conf.d" / "81-freerdp-camera.conf"
    assert cam.user_wp_dropin() == mine
    cam.WP_DROPIN.parent.mkdir(parents=True)
    cam.WP_DROPIN.write_text(cam.WP_TEXT, encoding="utf-8")
    mine.parent.mkdir(parents=True)
    mine.write_text(cam.WP_SEAT_TEXT, encoding="utf-8")
    c = cam.check("alice", "apt")
    assert c.status == INFO and "hides it from WirePlumber" in c.text
    assert c.fix == f"rm {mine} && systemctl --user restart wireplumber"
    mine.write_text(cam.WP_TEXT, encoding="utf-8")  # the same text: nothing hidden
    assert cam.check("alice", "apt").status == OK
    mine.unlink()
    assert cam.check("alice", "apt").status == OK


def test_a_wireplumber_setting_that_is_not_ours_stops_before_changing_anything(host, tmp_path):
    cam.WP_DROPIN.parent.mkdir(parents=True)
    cam.WP_DROPIN.write_text("# a person's own\n", encoding="utf-8")
    with pytest.raises(Stop, match="rdp-kit-server did not write it"):
        cam.enable(_record(tmp_path), "alice", "apt")
    assert not cam.LOAD_FILE.exists() and not cam.OPTIONS_FILE.exists()


def test_doctor_says_when_pipewire_apps_cannot_see_it(host, monkeypatch):
    host["load"]("FreeRDP Camera")
    monkeypatch.setattr(cam.os, "access", lambda path, mode: True)
    assert cam.wireplumber_watches_cameras() is None  # no WirePlumber of this user
    c = cam.check("alice", "apt")
    assert c.status == INFO and "an RDP session has none" in c.text and "GNOME Snapshot" in c.text
    assert c.fix.endswith(f"install --enable-camera (it writes {cam.WP_DROPIN})")
    _wireplumber(4242, "7f00 r-xp /usr/lib/x86_64-linux-gnu/spa-0.2/alsa/libspa-alsa.so\n")
    assert cam.wireplumber_watches_cameras() is False
    cam.WP_DROPIN.parent.mkdir(parents=True)
    cam.WP_DROPIN.write_text(cam.WP_TEXT, encoding="utf-8")
    c = cam.check("alice", "apt")  # the setting is there, the running one predates it
    assert (c.status, c.fix) == (INFO, "systemctl --user restart wireplumber") and "started before" in c.text
    (cam.PROC / "4242" / "maps").write_text("7f00 r-xp /usr/lib/x86_64-linux-gnu/spa-0.2/v4l2/libspa-v4l2.so\n",
                                            encoding="utf-8")
    assert cam.wireplumber_watches_cameras() is True
    assert cam.check("alice", "apt") == cam.Check("camera", OK, NOT_YET)
    cam.WP_DROPIN.unlink()  # a user's own setting (his host): the running monitor is what counts
    assert cam.check("alice", "apt").status == OK


# ---- primed: "FreeRDP Camera" is a camera before the server writes to it (risk 7, camera-g5) ----

def test_only_a_kit_whose_server_takes_a_primed_camera_primes_it(monkeypatch):
    assert not cam.primes("20261205.1")  # no kit yet: never
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    assert not cam.primes("20261206.1") and not cam.primes("20261130.9")  # below
    assert cam.primes("20261206.2")  # equal
    assert cam.primes("20261206.3") and cam.primes("20261207.1")  # above
    assert not cam.primes("") and not cam.primes("?") and not cam.primes("next")


def test_enable_primes_it_with_such_a_kit_once(host, tmp_path, monkeypatch, capsys):
    host["load"]("FreeRDP Camera")
    record = _record(tmp_path)
    cam.enable(record, None, "apt", "20261206.2")  # no kit takes it yet: nothing of it
    assert not cam.PRIME_RULE.exists() and not cam.PRIME_SCRIPT.exists() and host["primer"] == []
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    cam.enable(record, None, "apt", "20261206.2")
    assert cam.PRIME_SCRIPT.read_text(encoding="utf-8") == \
        cam.Path(cam.camera_prime.__file__).read_text(encoding="utf-8")
    assert cam.PRIME_RULE.read_text(encoding="utf-8").endswith(
        'ACTION=="add", SUBSYSTEM=="video4linux", ATTR{name}=="FreeRDP Camera", '
        f'RUN+="/usr/bin/python3 -I {cam.PRIME_SCRIPT} $devnode 1280 720 30"\n')
    assert ["udevadm", "control", "--reload"] in host["ran"]
    assert host["primer"] == [("prime", "/dev/video0", 1280, 720, 30)]  # now, not only at the next boot
    assert "/dev/video0: primed" in capsys.readouterr().out
    paths = [i["path"] for i in rec.load(tmp_path / "system").items if i["kind"] == "camera-file"]
    assert paths[-2:] == [str(cam.PRIME_SCRIPT), str(cam.PRIME_RULE)]
    assert cam.up_to_date("20261206.2") and not cam.up_to_date("20261206.1")
    cam.enable(record, None, "apt", "20261206.2")  # an update: the rule is there, no second prime
    assert len(host["primer"]) == 1


def test_an_older_kit_takes_it_back_and_unprimes_the_device(host, tmp_path, monkeypatch):
    """A server from before the first such kit refuses a primed camera (it wants OUTPUT)."""
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    host["load"]("FreeRDP Camera")
    record = _record(tmp_path)
    cam.enable(record, None, "apt", "20261206.2")
    cam.enable(record, None, "apt", "20261205.1")  # an older kit
    assert not cam.PRIME_RULE.exists() and not cam.PRIME_SCRIPT.exists()
    assert host["primer"][-1] == ("off", "/dev/video0") and host["primed"] is False
    assert not any(i.get("path") in (str(cam.PRIME_RULE), str(cam.PRIME_SCRIPT))
                   for i in rec.load(tmp_path / "system").items)
    assert cam.WP_DROPIN.exists() and cam.OPTIONS_FILE.exists()  # the rest stays


def test_disable_and_uninstall_unprime_it(host, tmp_path, monkeypatch):
    from rdp_kit_server import linux

    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    host["load"]("FreeRDP Camera")
    record = _record(tmp_path)
    cam.enable(record, None, "apt", "20261206.3")
    monkeypatch.setattr(linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "", ""))
    cam.disable(record, linux.undo)
    assert not cam.PRIME_RULE.exists() and not cam.PRIME_SCRIPT.exists()
    assert host["primer"][-1] == ("off", "/dev/video0")


def test_a_device_that_cant_be_primed_now_never_stops_install(host, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    host["load"]("FreeRDP Camera")

    def busy(*args):
        raise OSError(16, "Device or resource busy")

    monkeypatch.setattr(cam.camera_prime, "prime", busy)
    cam.enable(_record(tmp_path), None, "apt", "20261206.2")
    assert cam.PRIME_RULE.exists()
    assert "/dev/video0: Device or resource busy: it is primed at the next restart" in capsys.readouterr().out


def test_no_python3_no_primer(host, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    monkeypatch.setattr(cam.shutil, "which", lambda name, path=None: None)
    host["load"]("FreeRDP Camera")
    cam.enable(_record(tmp_path), None, "apt", "20261206.2")
    assert not cam.PRIME_RULE.exists() and host["primer"] == []
    assert "no /usr/bin/python3: the camera isn't primed" in capsys.readouterr().out


def test_a_prime_rule_that_is_not_ours_stops_before_changing_anything(host, tmp_path):
    cam.PRIME_RULE.parent.mkdir(parents=True)
    cam.PRIME_RULE.write_text("# a person's own\n", encoding="utf-8")
    with pytest.raises(Stop, match="rdp-kit-server did not write it"):
        cam.enable(_record(tmp_path), "alice", "apt", "20261206.2")
    assert not cam.LOAD_FILE.exists()


def test_kit_20261205_3_is_the_first_whose_server_takes_a_primed_camera(monkeypatch):
    """The gate as shipped (the host fixture sets it to None): kit 20261205.3 carries FreeRDP
    release-20261205.2, the first server that takes a primed device; older kits get no prime."""
    assert cam.FIRST_KIT_WITH_PRIMED_SINK == "20261205.3"
    assert not cam.primes("20261205.2") and not cam.primes("20261204.9") and not cam.primes("")
    assert not cam.primes("a kit") and cam.primes("20261205.3") and cam.primes("20261205.10")
    assert cam.primes("20261206.1")


def test_doctor_says_whether_it_is_a_camera_after_a_restart(host, monkeypatch, tmp_path):
    host["load"]("FreeRDP Camera")
    monkeypatch.setattr(cam.os, "access", lambda path, mode: True)
    monkeypatch.setattr(cam, "wireplumber_watches_cameras", lambda: True)
    assert cam.check("alice", "apt", "20261206.2") == cam.Check("camera", OK, NOT_YET)
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    c = cam.check("alice", "apt", "20261206.1")  # an older kit: the first one's number
    assert c.status == OK and "from kit 20261206.2 on" in c.text
    c = cam.check("alice", "apt", "20261206.2")  # such a kit, installed before the rule
    assert c.status == INFO and "isn't primed when it appears" in c.text
    assert c.fix == f"uvx rdp-kit-server install --enable-camera (it writes {cam.PRIME_RULE})"
    cam.enable(_record(tmp_path), None, "apt", "20261206.2")
    host["primed"] = False  # the rule failed, or the device came before it
    c = cam.check("alice", "apt", "20261206.2")
    assert c.status == INFO and "isn't primed now" in c.text
    assert c.fix == f"sudo /usr/bin/python3 -I {cam.PRIME_SCRIPT} /dev/video0 1280 720 30"
    host["primed"] = True
    assert cam.check("alice", "apt", "20261206.2") == cam.Check(
        "camera", OK, '/dev/video0 is "FreeRDP Camera", a camera from the start (primed)')


# ---- announced again: PipeWire looks at a camera once, when it appears (camera-g9, his host 2026-12-06) ----

def _pw_dump(*classes):
    import json

    return json.dumps([{"id": 40 + n, "type": "PipeWire:Interface:Node",
                        "info": {"props": {"api.v4l2.path": "/dev/video0", "media.class": c}}}
                       for n, c in enumerate(classes)] + [{"id": 1, "info": None}])


def test_pipewire_missed_asks_each_users_own_pipewire(host, monkeypatch):
    ran = []
    out = {"rc": 0, "stdout": _pw_dump("Video/Device")}

    def run(cmd, check=True, quiet=False, timeout=120, env=None):
        ran.append((cmd, env))
        return subprocess.CompletedProcess(cmd, out["rc"], out["stdout"], "")

    monkeypatch.setattr(cam, "run", run)
    monkeypatch.setattr(cam.os, "getuid", lambda: 0)
    import pwd
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: type("P", (), {"pw_gid": 1000})())
    assert cam.pipewire_missed("video0", 1000) is True  # a device, no camera: his host
    assert ran[-1] == (["setpriv", "--reuid=1000", "--regid=1000", "--init-groups", "pw-dump"],
                       {"XDG_RUNTIME_DIR": "/run/user/1000"})
    out["stdout"] = _pw_dump("Video/Device", "Video/Source")
    assert cam.pipewire_missed("video0", 1000) is False
    assert cam.pipewire_missed("video1", 1000) is False  # not this device: no device at all, nothing to fix
    out["stdout"] = "not json"
    assert cam.pipewire_missed("video0", 1000) is None
    out["rc"] = 1  # no PipeWire runs for it
    assert cam.pipewire_missed("video0", 1000) is None
    monkeypatch.setattr(cam.shutil, "which", lambda name, path=None: None)
    assert cam.pipewire_missed("video0", 1000) is None  # no pw-dump


def _announced(host):
    return [cmd for cmd in host["ran"] if cmd[:2] == ["udevadm", "trigger"]]


def test_an_install_announces_the_camera_again_to_a_pipewire_that_missed_it(host, tmp_path, monkeypatch, capsys):
    """Primed under a running WirePlumber that looked when it was no camera: a synthetic remove and
    add make PipeWire look again (no WirePlumber restart: no sound stops). An update heals a host
    already in that state (his, 2026-12-06: primed, and still no camera in Snapshot)."""
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    host["load"]("FreeRDP Camera")
    record = _record(tmp_path)
    missed = {"answer": True}
    monkeypatch.setattr(cam, "wireplumbers", lambda: {1000: True, 1001: False})
    asked = []
    monkeypatch.setattr(cam, "pipewire_missed", lambda dev, uid: asked.append((dev, uid)) or missed["answer"])
    cam.enable(record, None, "apt", "20261206.2")
    syspath = str((cam.VIDEO4LINUX / "video0").resolve())
    assert _announced(host) == [["udevadm", "trigger", "--settle", "--action=remove", syspath],
                                ["udevadm", "trigger", "--settle", "--action=add", syspath]]
    assert host["ran"].index(_announced(host)[0]) > host["ran"].index(["udevadm", "control", "--reload"])
    assert host["primer"] == [("prime", "/dev/video0", 1280, 720, 30)]  # primed first
    assert asked == [("video0", 1000)]  # only a WirePlumber with its camera monitor is asked
    assert "PipeWire looked at /dev/video0 before it was a camera: announcing it again" in capsys.readouterr().out
    missed["answer"] = False  # an update, PipeWire has the camera: left alone (an app may be reading it)
    cam.enable(record, None, "apt", "20261206.3")
    assert len(_announced(host)) == 2
    missed["answer"] = True  # an update on a host already primed whose PipeWire missed it
    cam.enable(record, None, "apt", "20261206.3")
    assert len(_announced(host)) == 4 and len(host["primer"]) == 1


def test_with_no_answer_only_a_device_this_step_primed_is_announced_again(host, tmp_path, monkeypatch):
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    host["load"]("FreeRDP Camera")
    record = _record(tmp_path)
    monkeypatch.setattr(cam, "pipewire_missed", lambda dev, uid: None)  # no pw-dump
    monkeypatch.setattr(cam, "wireplumbers", lambda: {})  # no WirePlumber runs: the next one sees a camera
    cam.enable(record, None, "apt", "20261206.2")
    assert _announced(host) == []
    cam.PRIME_RULE.unlink()
    host["primed"] = False
    monkeypatch.setattr(cam, "wireplumbers", lambda: {1000: True})
    cam.enable(record, None, "apt", "20261206.2")  # this step primes it: announced again
    assert len(_announced(host)) == 2
    cam.enable(record, None, "apt", "20261206.3")  # primed before this step: can't tell, left alone
    assert len(_announced(host)) == 2


def test_an_older_kit_never_announces_it_again(host, tmp_path, monkeypatch):
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    host["load"]("FreeRDP Camera")
    monkeypatch.setattr(cam, "wireplumbers", lambda: {1000: True})
    monkeypatch.setattr(cam, "pipewire_missed", lambda dev, uid: True)
    cam.enable(_record(tmp_path), None, "apt", "20261205.1")
    assert _announced(host) == []


def test_doctor_says_when_pipewire_missed_the_primed_camera(host, monkeypatch, tmp_path):
    monkeypatch.setattr(cam, "FIRST_KIT_WITH_PRIMED_SINK", "20261206.2")
    host["load"]("FreeRDP Camera")
    monkeypatch.setattr(cam.os, "access", lambda path, mode: True)
    monkeypatch.setattr(cam, "wireplumber_watches_cameras", lambda: True)
    monkeypatch.setattr(cam, "wireplumbers", lambda: {})
    cam.enable(_record(tmp_path), None, "apt", "20261206.2")
    host["primed"] = True
    monkeypatch.setattr(cam, "pipewire_missed", lambda dev, uid: True)
    c = cam.check("alice", "apt", "20261206.2")
    syspath = (cam.VIDEO4LINUX / "video0").resolve()
    assert c.status == INFO and "your PipeWire looked at it before it was a camera" in c.text
    assert c.fix == (f"sudo udevadm trigger --settle --action=remove {syspath} && "
                     f"sudo udevadm trigger --settle --action=add {syspath}")
    monkeypatch.setattr(cam, "pipewire_missed", lambda dev, uid: None)
    assert cam.check("alice", "apt", "20261206.2").status == OK


def test_a_person_is_a_login_account_below_uid_max():
    assert cam.person(1000, "/bin/bash") and cam.person(59999, "/usr/bin/fish")
    assert not cam.person(60578, "/bin/bash")  # GDM's greeter range, whatever its shell
    assert not cam.person(999, "/bin/bash") and not cam.person(0, "/bin/bash")
    assert not cam.person(1001, "/usr/sbin/nologin") and not cam.person(1001, "/bin/false")
    assert not cam.person(1001, "/sbin/nologin/")
