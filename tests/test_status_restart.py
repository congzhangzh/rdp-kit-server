"""status and restart (Boss Cong, 2026-12-02: "could the tool provide restart and status commands?
First, they're easy to use; second, even if the server is the same, the parameters may differ"):
install changes nothing when nothing changed, but the server also reads settings install doesn't
own (~/.config/freerdp/shadow/shadow.conf) only at its start. status: read-only, no rights, exit 0
running / 3 not running / 4 nothing installed. restart: connected clients asked about first, then
the platform's own restart with rights where install needed them, and the server listening again."""

from __future__ import annotations

import os
import signal
import subprocess

import pytest
from test_no_op import up  # noqa: F401 - the fixture (box, systemctl is-active answering)
from test_safe_update import win  # noqa: F401 - the fixture
from test_udp import box, linux_only  # noqa: F401 - the fixture

from rdp_kit_server import cli, previous
from rdp_kit_server import record as rec


@pytest.fixture
def linux_cli(up, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cli, "plat", lambda: up.linux)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(previous.sys.stdin, "isatty", lambda: False, raising=False)
    asked = []

    def run_as_admin(inner, why):
        asked.append((inner, why))
        return cli._do(cli._inner_parser().parse_args(inner[1:]))

    monkeypatch.setattr(cli, "run_as_admin", run_as_admin)
    up.asked = asked
    return up


@linux_only
def test_status_says_it_at_a_glance_and_exits_as_lsb(linux_cli, capsys):
    u = linux_cli
    assert cli.main(["status"]) == 4
    assert capsys.readouterr().out.strip() == previous.STATUS_NONE
    u.linux.install("user-unit", None, u.server, udp=True)
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "FreeRDP Shadow server 20261130.6 (kit k7), for your own desktop: running"
    assert lines[1] == "listening on 127.0.0.1:3388 (TCP and UDP)" and lines[2] == "0 clients connected"
    assert lines[3].startswith("Video: ")
    u.state["active"] = False
    assert cli.main(["status"]) == 3
    out = capsys.readouterr().out
    assert ": stopped" in out
    assert "To start it: uvx rdp-kit-server restart. To see why it stopped: uvx rdp-kit-server doctor" in out
    assert not any(cmd[:1] == ["systemctl"] and ({"restart", "stop", "start"} & set(cmd)) for cmd in u.ran)


@linux_only
def test_restart_of_the_users_own_desktop_needs_no_rights(linux_cli, capsys):
    u = linux_cli
    u.linux.install("user-unit", None, u.server)
    u.ran.clear()
    capsys.readouterr()
    assert cli.main(["restart"]) == 0
    assert ["systemctl", "--user", "restart", "freerdp-shadow.service"] in u.ran and not u.asked
    assert "Restarted: the server is running again, listening on 127.0.0.1:3388." in capsys.readouterr().out


SESMAN = "freerdp-shadow-sesman.service"


def _while_stopped(ran):
    """The users' idle servers stop between the session manager's stop and its start: it gives QUIC to the one
    that runs at its start, and looks again only 10 s later."""
    return ran.index(["systemctl", "stop", SESMAN]) < ran.index(["idle"]) < ran.index(["systemctl", "start", SESMAN])


def _update(u):
    u.linux.install("sesman", None, u.server, for_user="alice", udp=True)


def _rollback(u):
    u.linux.rollback(u.linux.back_plan("sesman"))


def _restart(u):
    u.linux.restart(rec.load(u.tmp / "system"))


@pytest.fixture(params=[_update, _rollback, _restart])
def again(request, linux_cli):
    """What stops the session manager and starts it again, after an install and an update."""
    u = linux_cli
    u.linux.install("sesman", None, u.server, for_user="alice")
    if request.param is not _update:
        _update(u)
    u.ran.clear()
    return lambda: request.param(u)


@linux_only
def test_idle_users_stop_before_the_session_manager_starts(linux_cli, again, monkeypatch):
    u = linux_cli
    monkeypatch.setattr(u.linux, "stop_idle_shadows",
                        lambda table=None, why="update", clients=None: u.ran.append(["idle"]))
    again()
    assert _while_stopped(u.ran)


@linux_only
def test_the_server_starts_again_when_the_step_between_fails(linux_cli, again, monkeypatch):
    u = linux_cli

    def fails(table=None, why="update", clients=None):
        u.ran.append(["idle"])
        raise OSError("the terminal is gone")

    monkeypatch.setattr(u.linux, "stop_idle_shadows", fails)
    with pytest.raises(OSError):
        again()
    assert _while_stopped(u.ran)


@linux_only
@pytest.mark.parametrize("name", ["SIGINT", "SIGQUIT", "SIGHUP", "SIGTERM"])
def test_no_signal_comes_between_the_stop_and_the_start(linux_cli, again, monkeypatch, name):
    u, number = linux_cli, getattr(signal, name)
    before = signal.getsignal(number)

    def closed(table=None, why="update", clients=None):
        os.kill(os.getpid(), number)  # a Ctrl-C, a closed terminal
        # what systemctl gets from us: ignored there too
        assert subprocess.run(["sh", "-c", f"kill -{name[3:]} $$; echo alive"], capture_output=True,
                              encoding="utf-8").stdout == "alive\n"
        u.ran.append(["idle"])

    monkeypatch.setattr(u.linux, "stop_idle_shadows", closed)
    again()
    assert _while_stopped(u.ran) and signal.getsignal(number) == before


@linux_only
def test_restart_of_the_session_manager_asks_for_rights_once_and_restarts_idle_users(linux_cli, monkeypatch):
    u = linux_cli
    u.linux.install("sesman", None, u.server, for_user="alice")
    stopped = []
    monkeypatch.setattr(u.linux, "stop_idle_shadows",
                        lambda table=None, why="update", clients=None: (stopped.append(why), u.ran.append(["idle"])))
    u.ran.clear()
    assert cli.main(["restart"]) == 0
    assert u.asked and u.asked[0][0] == ["_do", "restart", "--mode", "sesman"]
    assert stopped == ["restart"] and _while_stopped(u.ran)


@linux_only
@pytest.mark.parametrize("answer, code", [("n", 2), ("", 0)])
def test_restart_asks_about_connected_clients_before_any_password(linux_cli, monkeypatch, capsys, answer, code):
    u = linux_cli
    u.linux.install("sesman", None, u.server, for_user="alice")
    monkeypatch.setattr(u.linux, "restart_clients", lambda record: 1)
    monkeypatch.setattr(previous.sys.stdin, "isatty", lambda: True, raising=False)
    asked = []
    monkeypatch.setattr("builtins.input", lambda text: asked.append(text) or answer)
    u.ran.clear()
    assert cli.main(["restart"]) == code
    assert asked == ["1 client is connected: restarting disconnects it for a moment; its session stays. "
                     "Restart? [Y/n] "]
    if code:
        assert previous.RESTART_NO in capsys.readouterr().out and not u.asked and not u.ran
    else:
        assert u.asked


@linux_only
def test_the_session_manager_keeps_its_clients_through_a_restart_with_killmode_process(linux_cli, monkeypatch):
    u = linux_cli
    u.linux.install("sesman", None, u.server, for_user="alice")
    record = rec.load(u.tmp / "system")
    monkeypatch.setattr(u.linux, "connected_count", lambda listen: 2)
    assert u.linux.restart_clients(record) == 2  # KillMode=control-group: the relays go too
    u.sesman_unit.write_text(u.sesman_unit.read_text(encoding="utf-8").replace(
        "[Service]\n", "[Service]\nKillMode=process\n"), encoding="utf-8")
    assert u.linux.restart_clients(record) == 0  # the relays survive: nobody to ask


def test_nothing_installed_nothing_to_restart(monkeypatch, capsys):
    monkeypatch.setattr(cli.rec, "find", lambda: [])
    assert cli.main(["restart"]) == 2
    assert capsys.readouterr().out.strip() == previous.RESTART_NONE


def test_windows_restarts_its_service_and_says_its_status(win, monkeypatch, capsys):  # noqa: F811
    w = win.w
    record = w.install("service", 3388, win.bundle("20261130.6", "k7"))
    monkeypatch.setattr(w, "service_state", lambda: "running")
    monkeypatch.setattr(w, "listens", lambda port, host="127.0.0.1": True)
    running, lines = w.status(record)
    assert running and lines[0] == "FreeRDP Shadow server 20261130.6 (kit k7), as a Windows service: running"
    win.state["ran"].clear()
    w.restart(record)
    assert win.state["ran"] == [["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                 "Restart-Service -Name FreeRDPShadow -Force"]]
    monkeypatch.setattr(w, "service_state", lambda: "stopped")
    assert not w.status(record)[0]


def test_macos_restarts_its_daemon_with_kickstart(monkeypatch):
    from rdp_kit_server import macos

    record = rec.Record(mode="daemon", port=3388, server_version="1", kit_release="k")
    ran = []
    monkeypatch.setattr(macos, "run", lambda cmd, **k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(macos, "wait_listens", lambda port, seconds, host="127.0.0.1": True)
    macos.restart(record)
    assert ran == [["launchctl", "print", f"system/{macos.DAEMON}"],
                   ["launchctl", "kickstart", "-k", f"system/{macos.DAEMON}"]]
    monkeypatch.setattr(macos, "running", lambda: True)
    monkeypatch.setattr(macos, "listens", lambda port, host="127.0.0.1": True)
    monkeypatch.setattr(macos, "connected_count", lambda port: 1)
    running, lines = macos.status(record)
    assert running and lines[0].endswith("as a LaunchDaemon: running") and lines[2] == "1 client connected"


def test_macos_restart_loads_a_daemon_that_isnt_loaded(monkeypatch, tmp_path):
    """doctor's fix for "the server isn't loaded" is restart (item 9): it bootstraps the plist first."""
    from rdp_kit_server import macos

    plist = tmp_path / "daemon.plist"
    plist.write_text("<plist/>", encoding="utf-8")
    monkeypatch.setattr(macos, "DAEMON_PLIST", plist)
    record = rec.Record(mode="daemon", port=3388, server_version="1", kit_release="k")
    ran = []

    def run(cmd, **k):
        ran.append(cmd)
        return subprocess.CompletedProcess(cmd, 113 if cmd[1] == "print" else 0, "", "")

    monkeypatch.setattr(macos, "run", run)
    monkeypatch.setattr(macos, "wait_listens", lambda port, seconds, host="127.0.0.1": True)
    macos.restart(record)
    assert ran[1:] == [["launchctl", "bootstrap", "system", str(plist)],
                       ["launchctl", "kickstart", "-k", f"system/{macos.DAEMON}"]]
