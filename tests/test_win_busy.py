"""A server folder Windows won't let go of yet (CI run 46919521780, windows-11-arm: an update raised
PermissionError [WinError 5] renaming C:\\Program Files\\rdp-kit-server\\server to server.previous,
right after `freerdp-shadow-service uninstall`; the service was gone, the notes already named the
new version, so rollback then refused "The kept version no longer matches this server").

Windows refuses to rename a folder while a file in it is open. The service reports STOPPED from its
own service_main (shadow_service.c) a moment before its process ends, and `uninstall` waits only for
STOPPED; a virus scanner may still read files install copied a moment ago. So: wait for the service's
process to end, try a rename that is refused again for a while, write the notes only once the server
is kept, and if it still can't move, put the service back as it was and say so."""

from __future__ import annotations

import os
import subprocess

import pytest
from test_safe_update import win  # noqa: F401 - the fixture

from rdp_kit_server import previous, util


def test_a_step_windows_refuses_is_tried_again_until_free(monkeypatch):
    monkeypatch.setattr(util.sys, "platform", "win32")
    monkeypatch.setattr(util.time, "sleep", lambda s: None)
    tries = []

    def step():
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError(13, "Access is denied")
        return "moved"

    assert util.when_free(step) == "moved" and len(tries) == 3


def test_only_access_denied_on_windows_is_tried_again(monkeypatch):
    calls = []

    def denied():
        calls.append(1)
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(util.sys, "platform", "linux")
    with pytest.raises(PermissionError):
        util.when_free(denied)
    assert len(calls) == 1  # elsewhere a refusal is real: no waiting
    monkeypatch.setattr(util.sys, "platform", "win32")
    with pytest.raises(FileNotFoundError):
        util.when_free(lambda: (_ for _ in ()).throw(FileNotFoundError("gone")))
    monkeypatch.setattr(util.time, "sleep", lambda s: None)
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(util.time, "monotonic", lambda: next(clock))
    calls.clear()
    with pytest.raises(PermissionError):  # it outlasts the wait: raised as it is
        util.when_free(denied, seconds=30)
    assert 1 < len(calls) < 10


def test_the_service_is_removed_and_its_process_waited_for(win, monkeypatch):  # noqa: F811
    w = win.w
    asked = []
    monkeypatch.setattr(w, "service_pid", lambda: 4242)
    monkeypatch.setattr(w, "wait_gone", lambda pid, seconds=15: asked.append(pid) or True)
    w.remove_service("C:/x/freerdp-shadow-service.exe")
    assert win.state["ran"][-1] == ["C:/x/freerdp-shadow-service.exe", "uninstall"] and asked == [4242]


def test_sc_queryex_gives_the_services_process(monkeypatch):
    from rdp_kit_server import windows

    text = ("SERVICE_NAME: FreeRDPShadow\n        TYPE               : 10  WIN32_OWN_PROCESS\n"
            "        STATE              : 4  RUNNING\n        PID                : 5168\n"
            "        FLAGS              :\n")
    monkeypatch.setattr(windows, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, text, ""))
    assert windows.service_pid() == 5168
    monkeypatch.setattr(windows, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 1060, "", ""))
    assert windows.service_pid() == 0


def test_an_update_whose_folder_stays_in_use_puts_the_server_back_as_it_was(win, monkeypatch):  # noqa: F811
    w = win.w
    old, new = win.bundle("20261202.1", "20261202.1"), win.bundle("20261202.9", "20261202.4")
    w.install("service", 3388, old, video={}, listen=None)
    record_before = (win.tmp / "ProgramData" / "install.json").read_bytes()
    command_before = win.state["command"]
    real = os.replace

    def busy(source, target):
        if str(source).endswith("server") and str(target).endswith("server.previous"):
            raise PermissionError(13, "Access is denied", str(source))
        return real(source, target)

    monkeypatch.setattr(previous, "replace", busy)
    with pytest.raises(previous.Stop) as e:
        w.install("service", 3388, new, video={"hevc": False})
    said = str(e.value)
    assert "The update stopped before changing anything" in said and "FreeRDP 20261202.1" in said
    assert win.state["command"] == command_before  # the service is back, its command line as it was
    assert (w.server_dir() / "freerdp-shadow-service.exe").read_text(encoding="utf-8") == "20261202.1"
    assert (win.tmp / "ProgramData" / "install.json").read_bytes() == record_before
    assert not (win.tmp / "ProgramData" / "previous").exists()  # no notes naming a version that isn't kept
    assert not (win.tmp / "ProgramData" / "previous.new").exists()
    monkeypatch.setattr(previous, "replace", real)  # free again: the same install goes on
    w.install("service", 3388, new, video={"hevc": False})
    assert (w.server_dir() / "freerdp-shadow-service.exe").read_text(encoding="utf-8") == "20261202.9"
    assert w.back_plan("service").kept.record.server_version == "20261202.1"


@pytest.mark.parametrize("programs, tail", [
    (["MsMpEng.exe (PID 3120)"], ", by: MsMpEng.exe (PID 3120). The server is running as before, FreeRDP 20261202.1. "
                                 "Close that program, then run the same install again."),
    ([], ". The server is running as before, FreeRDP 20261202.1. Close what uses the folder, then run the same "
         "install again.")])
def test_the_folder_in_use_line_names_the_program_when_windows_can(programs, tail):
    """The product owner's words; the programs from Windows' Restart Manager, or the general form."""
    from pathlib import PureWindowsPath

    from rdp_kit_server import windows

    folder = PureWindowsPath(r"C:\Program Files\rdp-kit-server\server")
    line = windows.in_use(folder, PermissionError(13, "Access is denied"), "20261202.1", programs)
    assert line == ("The update stopped before changing anything: C:\\Program Files\\rdp-kit-server\\server is "
                    "still in use (Access is denied)" + tail)


def test_when_the_restart_manager_cant_say_the_line_goes_without_names(tmp_path, monkeypatch):
    from rdp_kit_server import windows

    (tmp_path / "freerdp-shadow-service.exe").write_text("", encoding="utf-8")
    monkeypatch.setattr(windows.sys, "platform", "win32")
    monkeypatch.setattr(windows, "_rm_list", lambda files: (_ for _ in ()).throw(OSError("no rstrtmgr")))
    assert windows.holders(tmp_path) == []
    seen = []
    monkeypatch.setattr(windows, "_rm_list", lambda files: seen.extend(files) or ["MsMpEng.exe (PID 3120)"])
    assert windows.holders(tmp_path) == ["MsMpEng.exe (PID 3120)"]
    assert seen == [str(tmp_path / "freerdp-shadow-service.exe")]  # every file of the folder is asked about
