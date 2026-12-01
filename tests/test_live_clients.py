"""An update stops the server, and with the session manager that drops every connected client (its
relays are children in the unit's cgroup, sesman.c:1742; systemd's KillMode=control-group): install
counts them first, asks in a terminal ("n": nothing changes), and says it once without one."""

from __future__ import annotations

import subprocess

import pytest
from test_udp import linux_only

from rdp_kit_server import listen as lis
from rdp_kit_server.util import Stop

pytestmark = linux_only

ESTAB = "ESTAB 0 0 127.0.0.1:3388 127.0.0.1:43484\nESTAB 0 0 127.0.0.1:3388 127.0.0.1:43490\n"


def _ss(box, monkeypatch, out: str):
    real = box.linux.run

    def run(cmd, check=True, timeout=120, quiet=False):
        if cmd[0] == "ss":
            return subprocess.CompletedProcess(cmd, 0, out, "")
        return real(cmd, check=check, timeout=timeout, quiet=quiet)

    monkeypatch.setattr(box.linux, "run", run)


def test_the_count_from_tcp_and_from_a_socket(box, monkeypatch):
    linux = box.linux
    _ss(box, monkeypatch, ESTAB)
    assert linux.connected_count(lis.Listen()) == 2
    monkeypatch.setattr(linux, "unix_connected", lambda path, table=None: 1)
    assert linux.connected_count(lis.Listen(socket="/run/freerdp-sesman/sesman.socket")) == 1


def test_no_stops_the_update_before_anything_changes(box, monkeypatch, capsys):
    linux = box.linux
    linux.install("sesman", None, box.server)
    box.ran.clear()
    _ss(box, monkeypatch, ESTAB)
    monkeypatch.setattr(linux, "asks", lambda: True)
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "n")
    with pytest.raises(Stop, match="not updated: nothing changed"):
        linux.install("sesman", None, box.server)
    assert prompts == [
        "2 clients connected: updating disconnects them for a moment (their sessions stay). Go on? [Y/n] "]
    assert not any("stop" in cmd for cmd in box.ran)


def test_yes_and_no_terminal_go_on(box, monkeypatch, capsys):
    linux = box.linux
    linux.install("sesman", None, box.server)
    _ss(box, monkeypatch, ESTAB.splitlines()[0] + "\n")
    monkeypatch.setattr(linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    box.ran.clear()
    linux.install("sesman", None, box.server)
    assert any(cmd[-2:] == ["stop", linux.SESMAN] for cmd in box.ran)
    monkeypatch.setattr(linux, "asks", lambda: False)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("no terminal: never asked"))
    linux.install("sesman", None, box.server)
    assert capsys.readouterr().out.count(
        "== 1 client connected: updating disconnects it for a moment (its session stays).") == 1


def test_nobody_connected_says_nothing(box, monkeypatch, capsys):
    linux = box.linux
    linux.install("sesman", None, box.server)
    _ss(box, monkeypatch, "")
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("nothing to ask"))
    linux.install("sesman", None, box.server)
    assert "connected: updating" not in capsys.readouterr().out


def test_a_unit_that_keeps_its_relays_asks_nothing(box, monkeypatch):
    linux = box.linux
    assert linux.keeps_clients("[Service]\nKillMode=process\n")
    assert not linux.keeps_clients("[Service]\nKillMode=control-group\n") and not linux.keeps_clients("[Service]\n")
    unit = box.server.path / linux.SESMAN
    unit.write_text(unit.read_text(encoding="utf-8").replace("[Service]\n", "[Service]\nKillMode=process\n", 1),
                    encoding="utf-8")
    linux.install("sesman", None, box.server)
    _ss(box, monkeypatch, ESTAB)
    monkeypatch.setattr(linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("relays survive: nothing to ask"))
    linux.install("sesman", None, box.server)
