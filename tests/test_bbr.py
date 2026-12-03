"""--tcp-congestion bbr|cubic|system (the session manager's --tcp-congestion, FreeRDP 0392c5767): BBR
on the clients' connections by default (Boss Cong's UX-first rule, 2026-12-03; it replaces the
product owner's 2026-12-01 opt-in), cubic or the system's on asking; the explicit choice kept by an
update; a record from before (bbr: false) takes the new default and says so; --enable-bbr and
--disable-bbr refused with the new form; a host without the option: an explicit choice refused
before anything stops, the default the system's with a note; the user unit gets a hint."""

from __future__ import annotations

import json
import sys

import pytest
from test_udp import SESMAN_UNIT, exec_line

from rdp_kit_server import congestion as cc
from rdp_kit_server import record as rec
from rdp_kit_server.checks import INFO
from rdp_kit_server.util import Stop

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")


def test_the_option_goes_right_after_the_session_managers_path():
    line = exec_line(cc.with_cc(SESMAN_UNIT, "bbr"))
    assert line.startswith("ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --tcp-congestion bbr --bind ")
    assert cc.asked(SESMAN_UNIT.replace(exec_line(SESMAN_UNIT), line)) == "bbr"
    assert exec_line(cc.with_cc(SESMAN_UNIT, "cubic")).startswith(
        "ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --tcp-congestion cubic --bind ")
    # system: none at all; any earlier form taken out; the shadow server's part untouched
    theirs = SESMAN_UNIT.replace("--bind", "--tcp-congestion cubic --bind")
    theirs = theirs.replace("-- /gfx-av1", "-- /tcp-congestion /gfx-av1")
    off = exec_line(cc.with_cc(theirs, "system"))
    assert "--tcp-congestion" not in off.partition(" -- ")[0] and "-- /tcp-congestion /gfx-av1" in off
    assert cc.asked(SESMAN_UNIT) == "system"
    assert exec_line(cc.with_cc(cc.with_cc(SESMAN_UNIT, "bbr"), "bbr")).count("--tcp-congestion") == 1


@linux_only
def test_bbr_by_default_and_the_choice_kept(box, monkeypatch, capsys):
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_tcp_congestion", lambda path: True)
    record = linux.install("sesman", None, box.server)  # nothing asked: bbr
    assert record.bbr and record.tcp_congestion == "" and cc.asked(box.sesman_unit.read_text(encoding="utf-8")) == "bbr"
    record = linux.install("sesman", None, box.server, tcp_congestion="system")
    assert not record.bbr and record.tcp_congestion == "system"
    assert "--tcp-congestion" not in box.sesman_unit.read_text(encoding="utf-8")
    assert "== TCP congestion control: the system's now\n" in capsys.readouterr().out
    record = linux.install("sesman", None, box.server)  # an update keeps the explicit choice
    assert record.tcp_congestion == "system" and "--tcp-congestion" not in box.sesman_unit.read_text(encoding="utf-8")
    record = linux.install("sesman", None, box.server, tcp_congestion="cubic")
    assert not record.bbr and cc.asked(box.sesman_unit.read_text(encoding="utf-8")) == "cubic"
    assert "== TCP congestion control: cubic for the clients' connections now\n" in capsys.readouterr().out
    record = linux.install("sesman", None, box.server, tcp_congestion="bbr")
    assert record.bbr and record.tcp_congestion == "bbr"
    assert "== TCP congestion control: bbr for the clients' connections now\n" in capsys.readouterr().out


@linux_only
def test_a_record_from_before_takes_the_new_default_and_says_so(box, monkeypatch, capsys):
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_tcp_congestion", lambda path: True)
    linux.install("sesman", None, box.server, tcp_congestion="system")
    path = rec.path_in(box.tmp / "system")  # as 20261202.4 wrote it: bbr: false, no tcp_congestion
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["tcp_congestion"]
    path.write_text(json.dumps(data), encoding="utf-8")
    plan = linux.plan("sesman", None, box.server)
    assert "   TCP congestion control: the system's -> bbr" in linux.describe(plan)
    record = linux.install("sesman", None, box.server)
    assert record.bbr and record.tcp_congestion == ""
    assert cc.asked(box.sesman_unit.read_text(encoding="utf-8")) == "bbr"
    assert ("== TCP congestion control: bbr for the clients' connections now (--tcp-congestion system goes back)"
            in capsys.readouterr().out)


@linux_only
def test_a_host_without_the_option(box, monkeypatch, capsys):
    linux = box.linux
    monkeypatch.setattr(linux, "sesman_has_tcp_congestion", lambda path: False)
    record = linux.install("sesman", None, box.server)  # the default: the system's, said
    assert not record.bbr and "--tcp-congestion" not in box.sesman_unit.read_text(encoding="utf-8")
    assert f"== {cc.FALLBACK}\n" in capsys.readouterr().out
    linux.install("sesman", None, box.server, tcp_congestion="system")  # nothing to choose: fine
    box.ran.clear()
    for name in ("bbr", "cubic"):  # an explicit choice: refused before anything stops
        with pytest.raises(Stop, match="its --help has no --tcp-congestion"):
            linux.install("sesman", None, box.server, tcp_congestion=name)
    assert not any("stop" in cmd for cmd in box.ran)


@linux_only
def test_the_user_unit_gets_the_system_wide_hint_only_when_asked(box, capsys):
    record = box.linux.install("user-unit", None, box.server)
    assert not record.bbr and "tcp_congestion_control" not in capsys.readouterr().out
    record = box.linux.install("user-unit", None, box.server, tcp_congestion="bbr")
    assert not record.bbr and record.tcp_congestion == ""
    assert ("--tcp-congestion bbr: your own desktop's server runs without root and can't choose it for its "
            "connections; for the whole computer: sudo sysctl -w net.ipv4.tcp_congestion_control=bbr"
            ) in capsys.readouterr().out


def test_doctor_shows_the_controller(tmp_path):
    (tmp_path / "tcp_congestion_control").write_text("cubic\n", encoding="utf-8")
    (tmp_path / "tcp_available_congestion_control").write_text("reno cubic\n", encoding="utf-8")
    off = cc.doctor_check("system", "", tmp_path)  # no choice made (an old host's fallback): a plain install
    assert off.text == "TCP congestion control: the system's (cubic)"
    assert off.fix == ("for BBR on the session manager's connections, a plain install sets it: "
                       "uvx rdp-kit-server install")
    chosen = cc.doctor_check("system", "system", tmp_path)  # --tcp-congestion system chosen: an update keeps it
    assert chosen.fix == "for BBR on the session manager's connections, uvx rdp-kit-server install --tcp-congestion bbr"
    asked = cc.doctor_check("bbr", "", tmp_path)
    assert asked.status == INFO and "tcp_bbr isn't loaded: the connections get the system's (cubic)" in asked.text
    assert asked.fix.startswith("sudo modprobe tcp_bbr")
    assert cc.doctor_check("cubic", "cubic", tmp_path).text == (
        "TCP congestion control: cubic for the session manager's connections (the system's: cubic)")
    (tmp_path / "tcp_available_congestion_control").write_text("reno cubic bbr\n", encoding="utf-8")
    assert cc.doctor_check("bbr", "", tmp_path).text == (
        "TCP congestion control: bbr for the session manager's connections (the system's: cubic)")


def test_doctor_on_a_computer_whose_own_default_is_bbr(tmp_path):
    (tmp_path / "tcp_congestion_control").write_text("bbr\n", encoding="utf-8")
    (tmp_path / "tcp_available_congestion_control").write_text("reno cubic bbr\n", encoding="utf-8")
    for chosen in ("", "system"):
        own = cc.doctor_check("system", chosen, tmp_path)
        assert (own.status, own.text, own.fix) == (INFO, "TCP congestion control: BBR (the computer's own default)", "")


def test_the_option_parses_and_passes_through():
    from rdp_kit_server import cli

    for argv, want in (([], None), (["--tcp-congestion", "bbr"], "bbr"), (["--tcp-congestion", "cubic"], "cubic"),
                       (["--tcp-congestion", "system"], "system")):
        assert cli.parser().parse_args(["install", *argv]).tcp_congestion == want
        assert cli._inner_parser().parse_args(["install", "--mode", "sesman", *argv]).tcp_congestion == want
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["install", "--tcp-congestion", "reno"])


@pytest.mark.parametrize("gone, said", [("--enable-bbr", "--enable-bbr is now --tcp-congestion bbr"),
                                        ("--disable-bbr", "--disable-bbr is now --tcp-congestion system")])
def test_the_old_switches_are_refused_with_the_new_form(gone, said, monkeypatch, capsys):
    from rdp_kit_server import cli

    monkeypatch.setattr(cli, "need_server", lambda: pytest.fail("refused first, before anything"))
    assert cli.main(["install", gone]) == 2
    assert said in capsys.readouterr().out


def test_the_help_carries_the_trade_off(capsys):
    from rdp_kit_server import cli

    with pytest.raises(SystemExit):
        cli.main(["install", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert ("bbr (the default), cubic, or system (the computer's own). BBR keeps the picture smooth on a lossy "
            "link (Wi-Fi, mobile, long distance); on a slow link shared with others' downloads it takes most of "
            "it, there --tcp-congestion cubic leaves them room; system uses the computer's own setting (CUBIC on most "
            "Linux; sysctl net.ipv4.tcp_congestion_control shows it)") in text
    assert "--enable-bbr" not in text and "--disable-bbr" not in text
