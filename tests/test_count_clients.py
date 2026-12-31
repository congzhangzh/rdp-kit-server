"""A client counts whatever way it came, and no command calls a server in use idle (2026-12-31: `status` said
"0 clients connected" with a browser at work over WebTransport, and `restart` stopped its server as "idle",
unasked). FreeRDP's statistics socket is the only place that names a client over QUIC, and it is off unless the
unit turns it on. Where it can't be read, every command says "can't tell" and the server counts as in use."""

from __future__ import annotations

import os
import subprocess

import pytest
from test_no_op import up  # noqa: F401 - the fixture
from test_quic_clients import _client, host  # noqa: F401 - the fixture
from test_status_restart import linux_cli  # noqa: F401 - the fixture
from test_udp import SESMAN_UNIT, USER_UNIT, box, linux_only  # noqa: F401 - the fixture

from rdp_kit_server import cli, previous
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.previous import CANT_TELL, Clients

pwd = pytest.importorskip("pwd")
pytestmark = linux_only
ME = pwd.getpwuid(os.getuid()).pw_name
WAYS = {"tcp": Clients(1), "quic": Clients(1), "nobody": Clients(0), "unknown": Clients(0, unsure=True)}


# --- the count ------------------------------------------------------------------------------


def test_the_unit_turns_the_statistics_on_only_with_quic():
    from rdp_kit_server.linux import STATS_ON, with_stats

    for unit in (SESMAN_UNIT, USER_UNIT):
        on = with_stats(unit, 3388)
        assert on.count(STATS_ON) == 1 and on.index("[Service]") < on.index(STATS_ON) < on.index("ExecStart=")
        assert with_stats(on, 3388) == on and with_stats(on, 0) == unit == with_stats(unit, 0)


@pytest.mark.parametrize("option, unsure", [("/quic:sesman", True), ("/quic", True), ("/quic:3388", True),
                                            ("/quic:off", False), ("-quic", False), ("/quic-web:https://x", False)])
def test_a_server_with_quic_and_no_statistics_cant_be_told(host, option, unsure):  # noqa: F811
    folder = host.linux.PROC / "11"
    folder.mkdir(parents=True)
    (folder / "cmdline").write_bytes(b"/opt/x/freerdp-shadow-cli\0" + f"{host.sesman}\0{option}\0".encode())
    count = host.linux.quic_connected(lis.Listen())
    assert (int(count), count.unsure, bool(count)) == (0, unsure, unsure)


def _asks(host):  # noqa: F811
    """Its command line has QUIC, whatever host.add wrote."""
    line = host.linux.PROC / "11" / "cmdline"
    line.write_bytes(line.read_bytes() + b"/quic:sesman\0")


def test_statistics_that_answer_are_sure(host):  # noqa: F811
    host.add(11, host.sesman, [_client()])
    _asks(host)
    count = host.linux.quic_connected(lis.Listen())
    assert count == 1 and not count.unsure


def test_no_line_yet_is_nobody_and_a_broken_one_cant_be_told(host, monkeypatch):  # noqa: F811
    real = host.linux.stats_clients
    monkeypatch.setattr(host.linux, "stats_clients", lambda sock: real(sock, timeout=0.2))
    host.add(11, host.sesman, [], raw=b"")
    _asks(host)
    assert not host.linux.quic_connected(lis.Listen())
    monkeypatch.setattr(host.linux, "stats_clients", lambda sock: None)
    assert host.linux.quic_connected(lis.Listen()).unsure


def test_root_asks_as_the_servers_own_user(host, monkeypatch):  # noqa: F811
    """The server hangs up on everybody else, root too: root's step would never see a client."""
    host.add(11, host.sesman, [_client()])
    me, became = os.getuid(), []
    monkeypatch.setattr(host.linux.os, "geteuid", lambda: 0)
    monkeypatch.setattr(host.linux.os, "seteuid", became.append)
    assert host.linux.quic_connected(lis.Listen()) == 1
    assert became == ([me, 0] if me else [])


@pytest.mark.parametrize("relays, quic, total", [(1, 0, 1), (0, 1, 1), (1, 1, 2), (0, 0, 0)])
def test_one_server_counts_every_way_in(host, relays, quic, total):  # noqa: F811
    host.add(11, host.sesman, [_client() for _ in range(relays + quic)])
    host.relays = relays
    assert host.linux.clients_of(host.folder / "freerdp-sesman-shadow-gnome.sock") == total


# --- what every command says ----------------------------------------------------------------


@pytest.fixture(params=WAYS)
def used(request, linux_cli, monkeypatch):  # noqa: F811
    """The session manager's server, updated once, with one user's shadow server in use this way."""
    u, linux = linux_cli, linux_cli.linux
    sock = linux.RUN_USER / str(os.getuid()) / "freerdp-sesman-shadow-soul.sock"
    sock.parent.mkdir(parents=True, exist_ok=True)
    u.linux.install("sesman", None, u.server, for_user="alice")
    u.linux.install("sesman", None, u.server, for_user="alice", udp=True)  # so that rollback has a way back
    sock.write_text("", encoding="utf-8")
    way, stopped = request.param, []
    real = linux.run

    def run(cmd, **kw):
        if cmd == ["systemctl", "stop", linux.SESMAN]:
            stopped.append(1)
        if cmd[0] == "ss":  # the session manager's end of a client over TCP
            return subprocess.CompletedProcess(cmd, 0, "ESTAB 0 0 a b\n" if way == "tcp" and not stopped else "", "")
        return real(cmd, **kw)

    # the stop cuts everybody off: only a count from before it is right
    monkeypatch.setattr(linux, "run", run)
    monkeypatch.setattr(linux, "unix_connected", lambda path, table=None: int(way == "tcp" and not stopped))
    monkeypatch.setattr(linux, "_quic_of", lambda argument, table=None: Clients(0) if stopped or way == "tcp"
                        or argument.startswith("/port:") else WAYS[way])
    u.ran.clear()
    u.way = way
    u.stops = lambda: ["systemctl", "--user", f"--machine={ME}@.host", "stop",
                       "freerdp-sesman-shadow-soul.service"] in u.ran
    return u


LEAD = {"tcp": "1 client", "quic": "1 client", "unknown": CANT_TELL}


def _said(u, out: str, doing: str):
    """Said before, and the server's own line after: never "idle" when it was in use or can't be told."""
    assert u.stops()
    if u.way == "nobody":
        assert doing not in out and ("was idle: stopped" in out or "had no client: stopped" in out)
        return
    assert LEAD[u.way] in out and doing in out and "idle" not in out and "had no client" not in out
    line = (f"== Can't tell whether {ME}'s shadow server was in use: stopped" if u.way == "unknown"
            else f"== {ME}'s shadow server was in use: stopped")
    assert line in out and out.index(doing) < out.index(line)


def test_status(used, capsys):
    assert cli.main(["status"]) == 0
    assert capsys.readouterr().out.splitlines()[2] == {"nobody": "0 clients connected", "unknown": CANT_TELL}.get(
        used.way, "1 client connected")


def test_restart(used, capsys):
    assert cli.main(["restart"]) == 0
    _said(used, capsys.readouterr().out, ": restarting disconnects")


def test_update(used, capsys):
    used.linux.install("sesman", None, used.server, for_user="alice", udp=False)
    _said(used, capsys.readouterr().out, ": updating disconnects")


def test_rollback(used, capsys):
    used.linux.rollback(used.linux.back_plan("sesman"))
    _said(used, capsys.readouterr().out, "will be disconnected")


def test_uninstall(used, capsys):
    assert cli.main(["uninstall"]) == 0
    out = capsys.readouterr().out
    assert (": uninstalling disconnects" in out) == (used.way != "nobody") and "idle" not in out
    assert LEAD.get(used.way, "") in out


def test_the_dry_run_calls_only_an_unused_server_idle(used):
    text = "\n".join(used.linux.describe(used.linux.plan("sesman", None, used.server, for_user="alice", udp=False)))
    assert ("stops the idle shadow servers of" in text) == (used.way == "nobody")
    assert ("would be disconnected for a moment" in text) == (used.way != "nobody")


@pytest.mark.parametrize("command", ["restart", "update", "rollback"])
def test_no_changes_nothing(used, command, monkeypatch):
    if used.way == "nobody":
        return
    monkeypatch.setattr(previous.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(used.linux, "asks", lambda: True)
    asked = []
    monkeypatch.setattr("builtins.input", lambda text: asked.append(text) or "n")
    back = used.linux.back_plan("sesman") if command == "rollback" else None
    used.ran.clear()
    if command == "restart":
        assert cli.main(["restart"]) == 2
    else:
        with pytest.raises(cli.Stop):
            used.linux.rollback(back) if back else used.linux.install("sesman", None, used.server, for_user="alice",
                                                                       udp=False)
    assert len(asked) == 1 and asked[0].startswith(LEAD[used.way]) and not used.stops()
    assert ["systemctl", "stop", used.linux.SESMAN] not in used.ran


# --- Windows and macOS: a client over QUIC can't be counted there yet ------------------------


@pytest.mark.parametrize("system", ["windows", "macos"])
@pytest.mark.parametrize("quic, runs, unsure", [(3388, True, True), (3388, False, False), (0, True, False)])
def test_windows_and_macos_say_that_they_cant_tell(system, quic, runs, unsure, monkeypatch):
    import importlib

    p = importlib.import_module(f"rdp_kit_server.{system}")
    monkeypatch.setattr(p, "connected_count", lambda port: 1)
    monkeypatch.setattr(p, "service_state" if system == "windows" else "running",
                        (lambda: "running" if runs else "stopped") if system == "windows" else lambda: runs)
    count = p.restart_clients(rec.Record(mode="x", port=3388, server_version="1", kit_release="k", quic=quic))
    assert count == 1 and count.unsure == unsure


def test_the_words():
    assert previous.unsure_lead(Clients(3)) is None and previous.unsure_lead(3) is None
    assert previous.unsure_lead(Clients(1, True)) == "At least 1 client is connected, maybe more over QUIC"
    assert previous.unsure_lead(Clients(2, True)) == "At least 2 clients are connected, maybe more over QUIC"
    assert previous.clients_now(Clients(0, True)) == (
        "Can't tell whether clients are connected over QUIC: they would be disconnected for a moment; "
        "their sessions stay.")
