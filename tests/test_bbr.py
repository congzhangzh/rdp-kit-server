"""--enable-bbr / --disable-bbr (the product owner's decision, 2026-12-01; the session manager's
--tcp-congestion, FreeRDP 0392c5767): BBR on the clients' connections, off by default, kept by
an update; a host without the option refused before anything stops; the user unit gets a hint."""

from __future__ import annotations

import sys

import pytest
from test_udp import SESMAN_UNIT, exec_line

from rdp_kit_server import congestion as cc
from rdp_kit_server.checks import INFO
from rdp_kit_server.util import Stop

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")


def test_the_option_goes_right_after_the_session_managers_path():
    line = exec_line(cc.with_bbr(SESMAN_UNIT, True))
    assert line.startswith("ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --tcp-congestion bbr --bind ")
    assert cc.asks_bbr(SESMAN_UNIT.replace(exec_line(SESMAN_UNIT), line))
    # off: none at all (the system's); any earlier form taken out; the shadow server's part untouched
    theirs = SESMAN_UNIT.replace("--bind", "--tcp-congestion cubic --bind")
    theirs = theirs.replace("-- /gfx-av1", "-- /tcp-congestion /gfx-av1")
    off = exec_line(cc.with_bbr(theirs, False))
    assert "--tcp-congestion" not in off.partition(" -- ")[0] and "-- /tcp-congestion /gfx-av1" in off
    assert exec_line(cc.with_bbr(cc.with_bbr(SESMAN_UNIT, True), True)).count("--tcp-congestion") == 1


@linux_only
def test_install_update_and_off(box, monkeypatch, capsys):
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_tcp_congestion", lambda path: True)
    record = linux.install("sesman", None, box.server, bbr=True)
    assert record.bbr and cc.asks_bbr(box.sesman_unit.read_text(encoding="utf-8"))
    record = linux.install("sesman", None, box.server)  # an update keeps it
    assert record.bbr and cc.asks_bbr(box.sesman_unit.read_text(encoding="utf-8"))
    record = linux.install("sesman", None, box.server, bbr=False)
    assert not record.bbr and "--tcp-congestion" not in box.sesman_unit.read_text(encoding="utf-8")
    assert "== TCP congestion control: the system's now" in capsys.readouterr().out


@linux_only
def test_a_host_without_the_option_is_refused_before_anything_stops(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_tcp_congestion", lambda path: False)
    linux.install("sesman", None, box.server)  # without --enable-bbr: fine
    box.ran.clear()
    with pytest.raises(Stop, match="its --help has no --tcp-congestion"):
        linux.install("sesman", None, box.server, bbr=True)
    assert not any("stop" in cmd for cmd in box.ran)


@linux_only
def test_the_user_unit_gets_the_system_wide_hint(box, capsys):
    record = box.linux.install("user-unit", None, box.server, bbr=True)
    assert not record.bbr
    assert "sudo sysctl -w net.ipv4.tcp_congestion_control=bbr" in capsys.readouterr().out


def test_doctor_shows_the_controller(tmp_path):
    (tmp_path / "tcp_congestion_control").write_text("cubic\n", encoding="utf-8")
    (tmp_path / "tcp_available_congestion_control").write_text("reno cubic\n", encoding="utf-8")
    off = cc.doctor_check(False, tmp_path)
    assert off.text == "TCP congestion control: the system's (cubic)"
    assert off.fix.endswith("rdp-kit-server install --enable-bbr")
    asked = cc.doctor_check(True, tmp_path)
    assert asked.status == INFO and "tcp_bbr isn't loaded: the connections get the system's (cubic)" in asked.text
    assert asked.fix.startswith("sudo modprobe tcp_bbr")
    (tmp_path / "tcp_available_congestion_control").write_text("reno cubic bbr\n", encoding="utf-8")
    assert cc.doctor_check(True, tmp_path).text == (
        "TCP congestion control: bbr for the session manager's connections (the system's: cubic)")


def test_the_flags_parse_and_pass_through():
    from rdp_kit_server import cli

    for argv, want in (([], None), (["--enable-bbr"], True), (["--disable-bbr"], False)):
        assert cli.parser().parse_args(["install", *argv]).bbr is want
        assert cli._inner_parser().parse_args(["install", "--mode", "sesman", *argv]).bbr is want
