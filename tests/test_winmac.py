"""Windows and macOS: --bind and --enable-udp (the servers have both: /bind-address and
/multitransport), and --open-firewall, never by default (the product owner's v2, 2026-12-01).
Windows: one rule per protocol for the bound address, Private and Domain only; macOS: the
Application Firewall allows the server's program. Recorded; uninstall takes them back."""

from __future__ import annotations

import subprocess

import pytest

from rdp_kit_server import codecs, macos, windows
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server


def test_windows_server_args():
    assert windows.server_args(3388) == ["/bind-address:127.0.0.1", "/port:3388", "/gfx-av1:profile:high",
                                         "/gfx-av2:profile:high", "/gfx-hevc:i444", "/gfx-avc420", "-gfx-avc444"]
    args = windows.server_args(0, codecs.Video(hevc=False), lis.Listen("192.0.2.5", 4000), udp=True)
    assert args[:2] == ["/bind-address:192.0.2.5", "/port:4000"] and args[-1] == "/multitransport"
    assert "/gfx-hevc:off" in args


def test_windows_firewall_rules_are_private_and_domain_for_the_bound_address():
    tcp, udp = windows.firewall_commands(lis.Listen("192.0.2.5", 3388), udp=True)
    assert tcp == ["netsh", "advfirewall", "firewall", "add", "rule", "name=rdp-kit-server FreeRDPShadow",
                   "dir=in", "action=allow", "protocol=TCP", "localport=3388", "localip=192.0.2.5",
                   "profile=private,domain"]
    assert "protocol=UDP" in udp
    (only,) = windows.firewall_commands(lis.Listen("0.0.0.0", 3388), udp=False)
    assert "localip=any" in only


def test_macos_daemon_args_go_after_the_kits_own_and_win():
    assert macos.daemon_args(lis.Listen("192.0.2.5"), codecs.Video(), udp=True) == [
        "/bind-address:192.0.2.5", "/gfx-av1:profile:high", "/gfx-av2:profile:high", "/gfx-hevc:i420",
        "/gfx-avc420", "-gfx-avc444", "/multitransport"]


@pytest.fixture
def win(monkeypatch, tmp_path):
    """windows.install against folders in tmp_path: the commands recorded, not run."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "MANIFEST").write_text("FreeRDP's shadow server for Windows 20261201.1\n", encoding="utf-8")
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("SystemRoot", str(tmp_path / "win"))
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    ran = []

    def run(cmd, check=True, quiet=False, timeout=120):
        ran.append(cmd)
        code = 1 if cmd[:2] == ["sc.exe", "query"] else 0
        return subprocess.CompletedProcess(cmd, code, "", "")

    monkeypatch.setattr(windows, "run", run)
    monkeypatch.setattr(windows, "listens", lambda port, host="127.0.0.1": False)
    monkeypatch.setattr(windows, "wait_listens", lambda port, seconds, host="127.0.0.1": True)
    return type("Win", (), {"server": Server(bundle, "20261201.1", "20261201.3", "a"), "ran": ran, "tmp": tmp_path})


def test_windows_install_bind_udp_firewall_update_and_uninstall(win, capsys):
    record = windows.install("service", 3388, win.server, listen=lis.Listen("192.0.2.5"), udp=True, firewall=True)
    service = next(c for c in win.ran if c[1:2] == ["install"])
    assert service[service.index("--") + 1:][:2] == ["/bind-address:192.0.2.5", "/port:3388"]
    assert "/multitransport" in service
    adds = [c for c in win.ran if c[:5] == ["netsh", "advfirewall", "firewall", "add", "rule"]]
    assert [c[8] for c in adds] == ["protocol=TCP", "protocol=UDP"]
    assert record.udp and lis.of(record) == lis.Listen("192.0.2.5") and record.items[-1]["kind"] == "firewall"

    # an update without the flags keeps the listener, UDP and its rule (made again, for TCP and UDP)
    win.ran.clear()
    record = windows.install("service", 3388, win.server)
    assert lis.of(record) == lis.Listen("192.0.2.5") and record.udp
    assert len([c for c in win.ran if c[3:5] == ["add", "rule"]]) == 2
    assert [i["kind"] for i in record.items].count("firewall") == 1

    # uninstall's undo deletes the rules by their name
    win.ran.clear()
    windows.undo(next(i for i in record.items if i["kind"] == "firewall"), record, False)
    assert win.ran == [["netsh", "advfirewall", "firewall", "delete", "rule", "name=rdp-kit-server FreeRDPShadow"]]


def test_windows_never_opens_the_firewall_unasked_or_for_loopback(win, capsys):
    windows.install("service", 3388, win.server, listen=lis.Listen("192.0.2.5"))
    assert not any(c[3:5] == ["add", "rule"] for c in win.ran)
    record = windows.install("service", 3388, win.server, listen=lis.Listen(), firewall=True)
    assert "--open-firewall: nothing to open, the server listens on 127.0.0.1 only" in capsys.readouterr().out
    assert not any(c[3:5] == ["add", "rule"] for c in win.ran)
    assert not any(i["kind"] == "firewall" for i in record.items)
