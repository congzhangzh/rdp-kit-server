"""A client over QUIC holds no TCP connection and no end of the shadow server's socket, so `ss` and
/proc/net/unix don't show it: status said "0 clients connected" with a session open (2026-12-16),
and an update would have restarted the server without asking. The server's statistics socket names
every client; what no other count has is the QUIC ones."""

from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path

import pytest
from test_udp import linux_only

from rdp_kit_server import listen as lis

pytestmark = linux_only


def _client(peer=None, age_ms=0):
    return {"connection_id": "1", "peer": peer, "time_ms": int(time.time() * 1000) - age_ms, "period_ms": 5000}


class Shadow:
    """A shadow server's statistics socket: one line to each reader, then it stays open."""

    def __init__(self, folder: Path, pid: int, line: bytes | None):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.bind(str(folder / f"freerdp-shadow-{pid}.stats.sock"))
        self.sock.listen(8)
        self.line, self.kept = line, []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                reader, _ = self.sock.accept()
            except OSError:
                return
            self.kept.append(reader)
            if self.line is not None:
                reader.sendall(self.line)


@pytest.fixture
def host(box, monkeypatch, tmp_path_factory):
    """Runtime folders and a /proc of our own; add(pid, argument, clients) starts a server there."""
    linux = box.linux
    base = tmp_path_factory.mktemp("q")  # short: a socket path has 107 bytes at most
    run, proc = base / "run", base / "proc"
    user = run / "1000"
    user.mkdir(parents=True)
    monkeypatch.setattr(linux, "RUN_USER", run)
    monkeypatch.setattr(linux, "PROC", proc)
    monkeypatch.setattr(linux, "unix_connected", lambda path, table=None: host_.relays)
    started = []

    class Host:
        relays = 0
        folder = user
        sesman = f"/ipc-socket:{user}/freerdp-sesman-shadow-gnome.sock"

        def add(self, pid, argument, clients, raw=None):
            (proc / str(pid)).mkdir(parents=True)
            (proc / str(pid) / "cmdline").write_bytes(b"/opt/x/freerdp-shadow-cli\0" + argument.encode() + b"\0")
            line = json.dumps({"schema": "freerdp-shadow-stats", "clients": clients}).encode() + b"\n"
            started.append(Shadow(user, pid, line if raw is None else raw))

    host_ = Host()
    host_.linux = linux
    yield host_
    for s in started:
        s.sock.close()


def test_a_quic_client_is_counted(host):
    host.add(11, host.sesman, [_client()])
    assert host.linux.quic_connected(lis.Listen()) == 1


def test_a_tcp_client_behind_the_session_manager_is_not_counted_twice(host):
    host.add(11, host.sesman, [_client(), _client()])
    host.relays = 1  # one of the two holds an end of the server's socket
    assert host.linux.quic_connected(lis.Listen()) == 1


def test_a_server_of_its_own_names_its_tcp_clients(host):
    host.add(11, "/port:3388", [_client(peer="192.0.2.7:50000"), _client()])
    assert host.linux.quic_connected(lis.Listen()) == 1


def test_another_server_of_the_same_user_is_not_ours(host):
    host.add(11, "/port:43391", [_client()])
    assert host.linux.quic_connected(lis.Listen()) == 0


def test_a_client_that_left_is_not_counted(host):
    host.add(11, host.sesman, [_client(age_ms=120_000)])
    assert host.linux.quic_connected(lis.Listen()) == 0


@pytest.mark.parametrize("raw", [b"not json\n", b"[]\n", b'{"clients": null}\n', b"{"])
def test_what_is_no_line_counts_nobody(host, raw, monkeypatch):
    host.add(11, host.sesman, [], raw=raw)
    real = host.linux.stats_clients
    monkeypatch.setattr(host.linux, "stats_clients", lambda sock: real(sock, timeout=0.2))
    assert host.linux.quic_connected(lis.Listen()) == 0


def test_a_left_over_socket_file_counts_nobody(host):
    (host.folder / "freerdp-shadow-99.stats.sock").write_text("", encoding="utf-8")
    assert host.linux.quic_connected(lis.Listen()) == 0


def test_status_and_the_question_before_an_update_count_it(host, monkeypatch):
    import subprocess

    real = host.linux.run
    monkeypatch.setattr(host.linux, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", "")
                        if cmd[0] == "ss" else real(cmd, **kw))
    host.add(11, host.sesman, [_client()])
    assert host.linux.connected_count(lis.Listen()) == 1


def test_relays_that_survive_a_restart_do_not_save_a_quic_client(host, monkeypatch, tmp_path):
    unit = tmp_path / "unit"
    unit.write_text("[Service]\nKillMode=process\n", encoding="utf-8")
    monkeypatch.setattr(host.linux, "_scope_unit", lambda record: ("system", "u", unit))
    monkeypatch.setattr(host.linux.lis, "of", lambda record: lis.Listen())
    host.add(11, host.sesman, [_client()])
    record = type("R", (), {"mode": "sesman"})()
    assert host.linux.restart_clients(record) == 1
