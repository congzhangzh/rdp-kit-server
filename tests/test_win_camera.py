"""--enable-camera / --disable-camera on every system (the release manager, 2026-12-02, from Boss
Cong's own Windows server, where `install --enable-camera` stopped the whole install). A switch is
honoured or refused: on Windows the server's camera is on by default (nothing to install; Windows
11 or Server 2025, build 22000 or later), and --disable-camera turns it off through the service's
environment (FREERDP_SHADOW_CAMERA_SINK=off), kept by update and rollback; on macOS this build has
no server camera: --enable-camera stops with the kit's reason, --disable-camera is said and the
install goes on; so is --tcp-congestion system where there is nothing to choose."""

from __future__ import annotations

import pytest
from test_safe_update import win  # noqa: F401 - the fixture

from rdp_kit_server import cli
from rdp_kit_server import record as rec


@pytest.fixture
def env(win, monkeypatch):  # noqa: F811
    """The service key's Environment, in memory; a restart recorded."""
    w = win.w
    state = {"env": [], "restarts": 0}
    monkeypatch.setattr(w, "service_environment", lambda: list(state["env"]))

    def set_off(off):
        want = [v for v in state["env"] if not v.startswith("FREERDP_SHADOW_CAMERA_SINK=")] + (
            [w.CAMERA_OFF] if off else [])
        if want != state["env"]:
            state["env"] = want
            state["restarts"] += 1

    monkeypatch.setattr(w, "set_camera_off", set_off)
    original = win.state["ran"]

    def uninstalled():  # removing the service takes its key, and its Environment value, with it
        if any(len(cmd) > 1 and cmd[1] == "uninstall" for cmd in original):
            state["env"] = []
            original.clear()
    win.env, win.uninstalled = state, uninstalled
    return win


def test_windows_disable_camera_turns_it_off_and_an_update_and_enable_follow(env):
    w, server = env.w, env.bundle("20261130.6", "k7")
    record = w.install("service", 3388, server)
    assert not record.camera_off and env.env["env"] == []
    record = w.install("service", 3388, server, camera=False)
    assert record.camera_off and env.env["env"] == [w.CAMERA_OFF]
    assert rec.load(env.tmp / "ProgramData").camera_off
    # an update reinstalls the service (its key, and the value, are new): the camera stays off
    env.uninstalled()
    record = w.install("service", 3388, env.bundle("20261202.9", "k8"))
    assert record.camera_off and env.env["env"] == [w.CAMERA_OFF]
    record = w.install("service", 3388, env.bundle("20261202.10", "k9"), camera=True)
    assert not record.camera_off


def test_windows_dry_run_says_the_camera_change(env):
    w, server = env.w, env.bundle("20261130.6", "k7")
    w.install("service", 3388, server)
    text = "\n".join(w.describe(w.plan("service", 3388, server, camera=False)))
    assert f"the server's camera: off ({w.CAMERA_OFF} in the service's environment)" in text


@pytest.mark.parametrize("build, code, said", [
    (26100, None, '--enable-camera: the camera is already on here: a client\'s camera shows up in apps on this '
                  'computer as "FreeRDP Camera"'),
    (20348, 2, "--enable-camera: this Windows (build 20348) has no virtual cameras, so a client's camera can't show "
               "up here: that needs Windows 11 or Windows Server 2025 (build 22000 or later). Leave --enable-camera "
               "out to install without it.")])
def test_windows_enable_camera_is_honoured_or_refused(build, code, said, monkeypatch, capsys):
    """The product owner's D1: Windows 11 / Server 2025 says the note and goes on; an older Windows
    refuses (exit 2), as Linux without v4l2loopback does."""
    from rdp_kit_server import windows

    monkeypatch.setattr(cli.sys, "platform", "win32")
    monkeypatch.setattr(windows, "windows_build", lambda: build)
    monkeypatch.setattr(cli, "need_server", lambda: None)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: (_ for _ in ()).throw(cli.Stop("stop here")))
    got = cli.main(["install", "--enable-camera"])
    out = capsys.readouterr().out
    assert "are for Linux" not in out and said in out
    assert ("stop here" not in out and got == 2) if code else "stop here" in out


def test_windows_doctor_names_an_off_camera_and_an_old_windows(monkeypatch):
    from rdp_kit_server import windows

    record = rec.Record(mode="service", port=3388, server_version="1", kit_release="k", camera_off=True)
    check = windows._camera(record)
    assert check.text == "the server's camera is off (install --disable-camera)"
    assert check.fix.endswith("install --enable-camera")
    record.camera_off = False
    monkeypatch.setattr(windows, "windows_build", lambda: 20348)
    assert "build 20348) has no virtual cameras" in windows._camera(record).text


@pytest.mark.parametrize("argv, code, said", [
    (["--enable-camera"], 2, "this macOS build has no server camera: it needs the signed build"),
    (["--disable-camera"], None, "--disable-camera: nothing to turn off: this macOS build has no server camera"),
    (["--tcp-congestion", "system"], None, "--tcp-congestion system: nothing to change: rdp-kit-server sets the "
                                           "TCP congestion control only for Linux's session manager")])
def test_macos_refuses_what_it_cant_and_goes_on_past_what_is_already_true(argv, code, said, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    monkeypatch.setattr(cli, "need_server", lambda: None)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: (_ for _ in ()).throw(cli.Stop("went on")))
    got = cli.main(["install", *argv])
    out = capsys.readouterr().out
    assert said in out
    if code is not None:
        assert got == code and "went on" not in out
    else:
        assert "went on" in out  # the install went on past it


@pytest.mark.parametrize("name", ["bbr", "cubic"])
def test_a_tcp_congestion_choice_elsewhere_still_stops(name, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", "win32")
    monkeypatch.setattr(cli, "need_server", lambda: None)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: (_ for _ in ()).throw(cli.Stop("went on")))
    assert cli.main(["install", "--tcp-congestion", name]) == 2
    out = capsys.readouterr().out
    assert "went on" not in out and "--tcp-congestion is for Linux's session manager" in out
