"""WebTransport for the web client (webtransport.py): it follows --enable-quic on the same UDP port, no
switch of its own; --web-origins names the pages (the web client's own by default), checked; kept by an
update; never given to a server without /quic-web; behind the session manager the shadow servers are
told the port browsers reach; doctor says the pages and how long the certificates last."""

from __future__ import annotations

import json
import re
import sys

import pytest
from test_udp import SESMAN_UNIT, USER_UNIT, exec_line

from rdp_kit_server import cli
from rdp_kit_server import listen as lis
from rdp_kit_server import quic as qc
from rdp_kit_server import webtransport as wt
from rdp_kit_server.checks import OFF, OK, WARN
from rdp_kit_server.util import Stop

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")


# --- the pages -----------------------------------------------------------------------------


def test_origins_are_checked_and_joined():
    assert wt.parse_origins("https://rdp.example.org") == "https://rdp.example.org"
    assert wt.parse_origins(" https://A.example/ , https://b.example:8443,https://a.example") == \
        "https://a.example,https://b.example:8443"
    assert wt.parse_origins("http://localhost:8000,https://[2001:db8::1]") == \
        "http://localhost:8000,https://[2001:db8::1]"
    for bad in ("", ",", "rdp.example", "https://rdp.example/path", "ftp://x", "https://x:70000",
                "https://a b", "https://x;rm"):
        with pytest.raises(Stop, match="--web-origins"):
            wt.parse_origins(bad)
    with pytest.raises(Stop, match="only https pages"):
        wt.parse_origins("http://rdp.example")


def test_the_flag_parses_to_a_value_or_keep():
    for argv, want in (([], None), (["--web-origins", "https://a.example"], "https://a.example")):
        assert cli.parser().parse_args(["install", *argv]).web_origins == want
        assert cli._inner_parser().parse_args(["install", "--mode", "user-unit", *argv]).web_origins == want


def test_the_server_has_it_from_its_help():
    assert wt.server_has("  /quic-web:<origin>[,<origin>...]  [experimental] With /quic: browsers")
    assert not wt.server_has("  /quic:<port>  /quic-cc:bbr|cubic  /quic-web-port:<port>")
    assert not wt.server_has("")


# --- the unit ------------------------------------------------------------------------------


def test_the_user_unit_gets_its_pages_once():
    unit = qc.with_quic(USER_UNIT, 3388)
    on = wt.with_web(unit, 3388, "https://a.example")
    assert exec_line(on).endswith(" /quic-web:https://a.example")
    assert "/quic-web-port" not in on  # its own QUIC port is the one browsers reach
    assert wt.origins_of(on) == "https://a.example"
    assert wt.with_web(on, 3388, "https://a.example") == on  # never twice
    other = wt.with_web(on, 3388, "https://b.example")
    assert exec_line(other).count("/quic-web:") == 1 and wt.origins_of(other) == "https://b.example"
    assert wt.with_web(on, 0, "https://a.example") == unit  # QUIC off: none
    assert wt.with_web(on, 3388, "") == unit
    assert wt.origins_of(USER_UNIT) == "" and wt.origins_of(None) == ""


def test_the_session_managers_shadow_servers_are_told_the_port():
    unit = wt.with_web(SESMAN_UNIT, 3388, "https://a.example")
    line = exec_line(unit)
    head, _, tail = line.partition(" -- ")
    assert "quic-web" not in head  # the session manager's own options don't take it
    assert tail == "/gfx-av1 /gfx-av2 /quic-web:https://a.example /quic-web-port:3388"
    assert wt.with_web(unit, 3388, "https://a.example") == unit
    assert wt.with_web(unit, 0, "") == SESMAN_UNIT
    # a unit with no shadow options: a "--" made for them, and taken back cleanly, never doubled
    bare = SESMAN_UNIT.replace(" -- /gfx-av1 /gfx-av2", "")
    on = wt.with_web(bare, 4000, "https://a.example")
    assert exec_line(on).endswith(" -- /quic-web:https://a.example /quic-web-port:4000")
    off = wt.with_web(on, 0, "")
    bare_dashes = lambda line: len(re.findall(r"[ \t]--(?=[ \t]|$)", line))  # noqa: E731
    assert bare_dashes(exec_line(off)) == 1 and "quic-web" not in off
    again = wt.with_web(off, 4000, "https://a.example")
    assert bare_dashes(exec_line(again)) == 1 and exec_line(again) == exec_line(on)


# --- doctor --------------------------------------------------------------------------------


def _store(tmp_path, until, n=31):
    path = wt.stores([tmp_path])[0]
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"version": 1, "validUntil": until,
                                "hashes": [{"sha256": "ab" * 32}] * n}), encoding="utf-8")
    return path


def test_doctor_says_off_pages_and_certificates(tmp_path):
    assert [c.status for c in wt.doctor_checks(0, "", [])] == [OFF]
    assert "no /quic-web" in wt.doctor_checks(3388, "", [])[0].text
    now = 1_800_000_000
    _store(tmp_path, now + 365 * 86400)
    checks = wt.doctor_checks(3388, "https://a.example,https://b.example", wt.stores([tmp_path]), now=now)
    assert checks[0].status == OK and "UDP 3388" in checks[0].text
    assert "https://a.example, https://b.example" in checks[0].text
    assert "only https pages" in checks[0].note
    assert checks[1].status == OK and "valid until 2028-01-15, 31 hashes" in checks[1].text


def test_doctor_ended_none_and_unreadable(tmp_path):
    now = 1_800_000_000
    _store(tmp_path, now - 1)
    assert wt.doctor_checks(3388, "https://a.example", wt.stores([tmp_path]), now=now)[1].status == WARN
    nothing = wt.doctor_checks(3388, "https://a.example", wt.stores([tmp_path / "nobody"]), now=now)
    assert nothing[1].status == OK and "no certificates yet" in nothing[1].text
    broken = wt.stores([tmp_path / "broken"])[0]
    broken.parent.mkdir(parents=True)
    broken.write_text("{not json", encoding="utf-8")
    assert "no certificates yet" in wt.doctor_checks(3388, "https://a.example", [broken], now=now)[1].text


# --- install, update, off ------------------------------------------------------------------


@linux_only
def test_it_follows_quic_and_an_update_keeps_the_pages(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    monkeypatch.setattr(linux, "shadow_has_web", lambda path: True)
    mesh = lis.Listen("192.0.2.5")
    linux.install("user-unit", None, box.server, listen=mesh, quic=qc.ONE_PORT)
    assert wt.origins_of(box.unit.read_text(encoding="utf-8")) == wt.DEFAULT_ORIGINS
    linux.install("user-unit", None, box.server, listen=None, quic=qc.ONE_PORT, web_origins="https://a.example")
    assert wt.origins_of(box.unit.read_text(encoding="utf-8")) == "https://a.example"
    linux.install("user-unit", None, box.server, listen=None)  # an update keeps them
    assert wt.origins_of(box.unit.read_text(encoding="utf-8")) == "https://a.example"
    linux.install("user-unit", None, box.server, listen=None, quic=0)  # off with QUIC
    assert "quic-web" not in box.unit.read_text(encoding="utf-8")
    with pytest.raises(Stop, match="add --enable-quic"):
        linux.install("user-unit", None, box.server, listen=None, web_origins="https://a.example")


@linux_only
def test_an_older_server_gets_none_and_an_ask_is_refused(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    monkeypatch.setattr(linux, "shadow_has_web", lambda path: False)
    linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5"), quic=qc.ONE_PORT)
    text = box.unit.read_text(encoding="utf-8")
    assert qc.port_of(text) == 3388 and "quic-web" not in text  # QUIC still on
    with pytest.raises(Stop, match="no WebTransport"):
        linux.install("user-unit", None, box.server, listen=None, quic=qc.ONE_PORT, web_origins="https://a.example")


@linux_only
def test_the_session_manager_unit_gets_the_port(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    monkeypatch.setattr(linux, "shadow_has_web", lambda path: True)
    linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen("192.0.2.5"), quic=qc.ONE_PORT)
    line = exec_line(box.sesman_unit.read_text(encoding="utf-8"))
    assert line.endswith(f" /quic-web:{wt.DEFAULT_ORIGINS} /quic-web-port:3388")
