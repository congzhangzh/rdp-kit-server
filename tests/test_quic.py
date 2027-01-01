"""install --enable-quic[=<port>|off] (quic.py): RDP over QUIC, our own transport, off by default. One
port for all: without a port it is the TCP port's UDP, the bare form (the session manager's --quic, the
user unit's /quic), no other port; =<port> puts it on that port instead. Kept by an update, which
moves the old default 3387 to the one port; taken back with =off;
refused with --socket and on a host without it, before anything changes; doctor says the UDP port and
the firewall's commands; --open-firewall lets that UDP port in too."""

from __future__ import annotations

import sys

import pytest
from test_udp import SESMAN_UNIT, USER_UNIT, exec_line

from rdp_kit_server import cli
from rdp_kit_server import firewall as fw
from rdp_kit_server import listen as lis
from rdp_kit_server import quic as qc
from rdp_kit_server import record as rec
from rdp_kit_server.checks import OFF, OK, WARN
from rdp_kit_server.util import Stop

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")


# --- the value -----------------------------------------------------------------------------


def test_the_value_is_a_port_or_off():
    assert qc.parse("") == qc.ONE_PORT and qc.parse("4000") == 4000 and qc.parse("off") == 0
    assert qc.parse("OFF") == 0 and qc.parse("3387") == 3387
    for bad in ("0", "70000", "x", "-1", "3387,3388"):
        with pytest.raises(Stop, match="a UDP port"):
            qc.parse(bad)
    assert qc.inner_arg(3387) == "--enable-quic=3387" and qc.inner_arg(0) == "--enable-quic=off"
    assert qc.inner_arg(qc.ONE_PORT) == "--enable-quic"
    assert qc.resolve(qc.ONE_PORT, 3389) == 3389 and qc.resolve(4000, 3389) == 4000 and qc.resolve(0, 3389) == 0


def test_the_flag_parses_to_a_value_or_keep():
    for argv, want in (([], None), (["--enable-quic"], ""), (["--enable-quic=4000"], "4000"),
                       (["--enable-quic=off"], "off")):
        assert cli.parser().parse_args(["install", *argv]).quic == want
        assert cli._inner_parser().parse_args(["install", "--mode", "user-unit", *argv]).quic == want


# --- the unit ------------------------------------------------------------------------------


@linux_only  # with_listen is linux.py's, which imports grp
def test_the_user_unit_takes_quic_after_its_listener():
    from rdp_kit_server.linux import with_listen

    text = qc.with_quic(with_listen(USER_UNIT, lis.Listen("192.0.2.5", 4000)), 3387)
    assert "/bind-address:192.0.2.5 /port:4000 /quic:3387 /sec:tls" in exec_line(text)
    assert qc.port_of(text) == 3387
    assert qc.with_quic(text, 3387) == text  # never twice
    assert exec_line(qc.with_quic(text, 4444)).count("/quic:") == 1 and qc.port_of(qc.with_quic(text, 4444)) == 4444
    assert qc.with_quic(text, 0) == with_listen(USER_UNIT, lis.Listen("192.0.2.5", 4000))
    assert qc.port_of(USER_UNIT) == 0
    # the one port: the bare form, which the server reads as its TCP port's UDP
    one = qc.with_quic(with_listen(USER_UNIT, lis.Listen("192.0.2.5", 4000)), 4000)
    assert "/bind-address:192.0.2.5 /port:4000 /quic /sec:tls" in exec_line(one) and qc.port_of(one) == 4000
    assert qc.with_quic(with_listen(USER_UNIT, lis.Listen("192.0.2.5", 4000)), qc.ONE_PORT) == one
    assert qc.with_quic(one, 4000) == one  # never twice


def test_any_form_of_the_shadow_option_and_not_its_cousins():
    # bare: the unit's TCP port (USER_UNIT listens on 3388)
    for form, port in ((" /quic", 3388), (" +quic", 3388), (" /quic:4000", 4000), (" -quic", 0), (" /quic:off", 0)):
        unit = USER_UNIT.replace(" /sec:tls", form + " /quic-cc:bbr /sec:tls")
        assert qc.port_of(unit) == port, form
        off = exec_line(qc.with_quic(unit, 0))
        assert "/quic-cc:bbr" in off and qc.port_of(off) == 0  # /quic-cc is the shadow server's own, kept
        on = qc.with_quic(unit, 3387)  # no off-form left behind to win over it
        assert qc.port_of(on) == 3387 and "-quic" not in exec_line(on).replace("/quic-cc", "")


@linux_only  # with_listen is linux.py's, which imports grp
def test_the_session_manager_unit_takes_quic_after_its_path():
    from rdp_kit_server.linux import with_listen

    text = qc.with_quic(with_listen(SESMAN_UNIT, lis.Listen("192.0.2.5")), 3387)
    assert exec_line(text).startswith("ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --quic=3387 --bind ")
    assert qc.port_of(text) == 3387 and qc.with_quic(text, 3387) == text
    assert qc.with_quic(text, 0) == with_listen(SESMAN_UNIT, lis.Listen("192.0.2.5"))
    # the shadow server's options after "--" are not the session manager's: untouched, unread
    theirs = SESMAN_UNIT.replace("-- /gfx-av1", "-- /quic:9 /gfx-av1")
    assert qc.port_of(theirs) == 0 and "-- /quic:9 /gfx-av1" in exec_line(qc.with_quic(theirs, 3387))
    assert "-- /quic:9 /gfx-av1" in exec_line(qc.with_quic(theirs, 0))
    # the one port: bare --quic, read back as its --port
    one = qc.with_quic(with_listen(SESMAN_UNIT, lis.Listen("192.0.2.5")), 3388)
    assert exec_line(one).startswith("ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --quic --bind ")
    assert qc.port_of(one) == 3388 and qc.with_quic(one, qc.ONE_PORT) == one


def test_the_session_manager_on_a_socket_has_no_quic():
    on_socket = SESMAN_UNIT.replace("--bind 127.0.0.1 --port 3388", "--socket /run/freerdp-sesman/sesman.socket")
    with pytest.raises(Stop) as e:
        qc.with_quic(on_socket, 3387)
    assert str(e.value) == qc.SOCKET
    assert qc.with_quic(on_socket, 0) == on_socket


def test_the_server_has_quic_from_its_help():
    shadow = "    /quic[:<port>]  [experimental] Also listen for RDP over QUIC\n    /quic-cc:bbr|cubic|reno\n"
    sesman = "  --quic[=<port>]          each user's shadow server also listens for RDP over QUIC\n"
    assert qc.server_has(shadow, False)
    assert qc.server_has(shadow, True, sesman)
    assert not qc.server_has(shadow, True, "  --udp   also RDP's UDP\n")  # an older session manager
    assert not qc.server_has("    /multitransport\n", False)  # FreeRDP without WITH_QUIC
    assert not qc.server_has("    /quic-address:<a>\n", False)  # a cousin is not the option


# --- install, update, off ------------------------------------------------------------------


@linux_only
def test_quic_install_update_and_off(box, monkeypatch, capsys):
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    mesh = lis.Listen("192.0.2.5")
    record = linux.install("user-unit", None, box.server, listen=mesh, quic=qc.ONE_PORT)
    assert "/bind-address:192.0.2.5 /port:3388 /quic " in exec_line(box.unit.read_text(encoding="utf-8"))
    assert record.quic == 3388 and rec.load(box.tmp / "user").quic == 3388

    # an update without --enable-quic keeps it
    record = linux.install("user-unit", None, box.server, listen=None)
    assert qc.port_of(box.unit.read_text(encoding="utf-8")) == 3388 and record.quic == 3388
    assert "QUIC:" not in capsys.readouterr().out

    record = linux.install("user-unit", None, box.server, listen=None, quic=4000)
    assert qc.port_of(box.unit.read_text(encoding="utf-8")) == 4000
    assert "== QUIC: on UDP 4000 now" in capsys.readouterr().out

    # =off takes it out; an update after that keeps it out
    record = linux.install("user-unit", None, box.server, listen=None, quic=0)
    assert "quic" not in box.unit.read_text(encoding="utf-8") and record.quic == 0
    assert "== QUIC: off now" in capsys.readouterr().out
    linux.install("user-unit", None, box.server, listen=None)
    assert rec.load(box.tmp / "user").quic == 0


@linux_only
def test_an_update_moves_the_old_default_to_the_one_port(box, monkeypatch, capsys):
    """An install before one port has /quic:3387 (the default then): an update without --enable-quic
    makes it bare /quic, the TCP port's UDP, so the clients' /quic finds it. 3387 asked for again by
    name stays."""
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5"), quic=3387)
    assert "/port:3388 /quic:3387 " in exec_line(box.unit.read_text(encoding="utf-8"))
    capsys.readouterr()
    record = linux.install("user-unit", None, box.server, listen=None)
    assert "/port:3388 /quic " in exec_line(box.unit.read_text(encoding="utf-8")) and record.quic == 3388
    assert "== QUIC: on UDP 3388 now, the one port with TCP\n" in capsys.readouterr().out
    record = linux.install("user-unit", None, box.server, listen=None, quic=3387)
    assert "/port:3388 /quic:3387 " in exec_line(box.unit.read_text(encoding="utf-8")) and record.quic == 3387
    # another port of one's own is kept
    linux.install("user-unit", None, box.server, listen=None, quic=4000)
    assert linux.install("user-unit", None, box.server, listen=None).quic == 4000
    # the one port follows the TCP port when an update moves it
    linux.install("user-unit", None, box.server, listen=None, quic=qc.ONE_PORT)
    record = linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5", 4100))
    assert "/port:4100 /quic " in exec_line(box.unit.read_text(encoding="utf-8")) and record.quic == 4100


@linux_only
def test_an_update_moves_the_session_managers_old_default_too(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen("192.0.2.5"), quic=3387)
    assert "freerdp-shadow-sesman --quic=3387 " in exec_line(box.sesman_unit.read_text(encoding="utf-8"))
    record = linux.install("sesman", None, box.server, for_user="alice", listen=None)
    assert "freerdp-shadow-sesman --quic --bind " in exec_line(box.sesman_unit.read_text(encoding="utf-8"))
    assert record.quic == 3388


@linux_only
def test_session_manager_quic_install_and_off(box, monkeypatch, capsys):
    linux = box.linux
    asked = []
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: asked.append(sesman) or True)
    record = linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen("192.0.2.5"), quic=3387)
    start = exec_line(box.sesman_unit.read_text(encoding="utf-8"))
    assert "freerdp-shadow-sesman --quic=3387 --bind 192.0.2.5 " in start
    assert record.quic == 3387 and asked == [True]
    record = linux.install("sesman", None, box.server, for_user="alice", listen=None, quic=0)
    assert "--quic" not in box.sesman_unit.read_text(encoding="utf-8") and record.quic == 0
    assert "== QUIC: off now" in capsys.readouterr().out


@linux_only
def test_a_plain_install_and_an_older_record_have_no_quic(box, tmp_path):
    record = box.linux.install("user-unit", None, box.server, listen=None)
    assert record.quic == 0 and "quic" not in box.unit.read_text(encoding="utf-8")
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "install.json").write_text(
        '{"mode": "user-unit", "port": 3388, "server_version": "1", "kit_release": "k", "items": []}',
        encoding="utf-8")
    assert rec.load(tmp_path / "old").quic == 0


@linux_only
def test_a_host_without_quic_is_refused_before_anything_changes(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: False)
    with pytest.raises(Stop) as e:
        linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5"), quic=3387)
    assert str(e.value) == qc.MISSING and "WITH_QUIC" in qc.MISSING
    assert not box.unit.exists() and rec.load(box.tmp / "user") is None and box.ran == []
    # over an install: refused before its server is stopped; an update that keeps QUIC off never asks
    linux.install("user-unit", None, box.server, listen=None)
    box.ran.clear()
    with pytest.raises(Stop, match="no QUIC"):
        linux.install("user-unit", None, box.server, listen=None, quic=3387)
    assert box.ran == [] and "quic" not in box.unit.read_text(encoding="utf-8")


@linux_only
def test_session_manager_on_a_socket_refuses_quic(box, monkeypatch):
    monkeypatch.setattr(box.linux, "server_has_quic", lambda path, sesman: True)
    with pytest.raises(Stop) as e:
        box.linux.install("sesman", None, box.server, for_user="alice",
                          listen=lis.Listen(socket="/run/freerdp-sesman/sesman.socket"), quic=3387)
    assert str(e.value) == qc.SOCKET and not box.sesman_unit.exists()


@linux_only
def test_install_passes_quic_through_to_the_part_that_does_it(bundled, monkeypatch):
    got = []
    real_do = cli._do
    monkeypatch.setattr(cli, "_do", lambda args: got.append(args) or 0)
    for argv, want in (([], None), (["--enable-quic"], ""), (["--enable-quic=4000"], "4000"),
                       (["--enable-quic=off"], "off")):
        assert cli.main(["install", "--mode", "user-unit", "--bind", "192.0.2.5", *argv]) == 0
        assert got[-1].quic == want

    class Linux:  # _do on to linux.install, with the port as it was given
        @staticmethod
        def install(mode, port, server, headless_user=None, for_user=None, listen=None, udp=None, video=None,
                    camera=None, firewall=None, tcp_congestion=None, usb=None, quic=None, web_origins=None,
                    web_host=None, prestart=None, free_memory=None,
                    web_gateway=None):
            got.append(quic)

    monkeypatch.setattr(cli, "plat", lambda: Linux)
    base = ["install", "--mode", "user-unit", "--bundle", str(bundled)]
    for argv, want in (([], None), (["--enable-quic=3387"], 3387), (["--enable-quic"], qc.ONE_PORT),
                       (["--enable-quic=off"], 0)):
        assert real_do(cli._inner_parser().parse_args([*base, *argv])) == 0
        assert got[-1] == want


@linux_only
def test_quic_with_a_socket_is_refused_at_once(bundled, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_do", lambda args: pytest.fail("nothing runs"))
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: pytest.fail("no admin rights asked"))
    assert cli.main(["install", "--enable-quic", "--socket", "--mode", "sesman"]) == 2
    assert f"rdp-kit-server: {qc.SOCKET}" in capsys.readouterr().out


# --- doctor and the firewall ---------------------------------------------------------------


def test_doctor_says_the_port_and_where():
    assert [(c.id, c.status, c.text) for c in qc.doctor_checks(lis.Listen(), 0)] == [("quic", OFF, "QUIC: off")]
    mesh = lis.Listen("192.0.2.5")
    checks = qc.doctor_checks(mesh, 3387, "sudo ufw allow proto udp to 192.0.2.5 port 3387")
    assert [(c.id, c.status) for c in checks] == [("quic", OK)]
    assert checks[0].text.startswith("QUIC on UDP 3387, on 192.0.2.5, its own port, not the TCP one: "
                                     "clients ask with /quic:3387 (")
    assert checks[0].note == "if a firewall runs, let UDP 3387 in: sudo ufw allow proto udp to 192.0.2.5 port 3387"
    two = qc.doctor_checks(lis.Listen("192.0.2.5,192.0.2.6"), 3387)  # the addresses, in words, no TCP port
    assert two[0].text.startswith("QUIC on UDP 3387, on 192.0.2.5 and 192.0.2.6, ")
    one = qc.doctor_checks(mesh, 3388)  # the one port
    assert one[0].text.startswith("QUIC on UDP 3388, on 192.0.2.5, the one port with TCP: forward TCP and UDP "
                                  "3388 (")
    local = qc.doctor_checks(lis.Listen(), 3387)
    assert [(c.id, c.status) for c in local] == [("quic", OK), ("quic-tunnel", WARN)] and local[0].note == ""


def test_the_firewall_lets_quics_udp_port_in():
    mesh = lis.Listen("192.0.2.5")
    opens, closes = fw.commands("ufw", mesh, False, quic=3387)
    assert ["ufw", "allow", "proto", "udp", "to", "192.0.2.5", "port", "3387"] in opens
    assert ["ufw", "delete", "allow", "proto", "udp", "to", "192.0.2.5", "port", "3387"] in closes
    assert ["ufw", "allow", "proto", "tcp", "to", "192.0.2.5", "port", "3388"] in opens
    opens, closes = fw.commands("firewalld", mesh, True, "public", quic=3387)
    assert ["firewall-cmd", "--zone=public", "--permanent", "--add-port=3387/udp"] in opens
    assert ["firewall-cmd", "--zone=public", "--permanent", "--remove-port=3387/udp"] in closes
    assert ["firewall-cmd", "--zone=public", "--permanent", "--add-port=3388/udp"] in opens  # --enable-udp's own
    assert fw.commands("ufw", mesh, False) == fw.commands("ufw", mesh, False, quic=0)  # without QUIC: as before
    assert fw.quic_hint(mesh, 3387, kind="ufw") == "sudo ufw allow proto udp to 192.0.2.5 port 3387"
    assert fw.quic_hint(lis.Listen(), 3387, kind="ufw") is None  # loopback: nothing to open
    # the one port: its UDP once (with --enable-udp's own), nothing else
    opens, closes = fw.commands("ufw", mesh, True, quic=3388)
    udp = [c for c in opens if "udp" in c]
    assert udp == [["ufw", "allow", "proto", "udp", "to", "192.0.2.5", "port", "3388"]]
    assert fw.quic_hint(mesh, 3388, kind="ufw") == "sudo ufw allow proto udp to 192.0.2.5 port 3388"
    assert fw.quic_words(mesh, True, 3388) == ", QUIC on that UDP too"
    assert fw.quic_words(mesh, False, 3388) == ", and UDP 3388 for QUIC"
    assert fw.quic_words(mesh, False, 4000) == ", and UDP 4000 for QUIC" and fw.quic_words(mesh, True, 0) == ""


def test_doctor_first_connect_follows_the_pre_start_list():
    """Boss Cong's PO, 2026-12-12: "the first connection may be TCP" is false for a pre-started user."""
    mesh = lis.Listen("192.0.2.5")
    pre = qc.doctor_checks(mesh, 3388, prestarted=True)[0].text
    assert "pre-started, so QUIC from the first connect" in pre and "may be TCP" not in pre
    other = qc.doctor_checks(mesh, 3388, prestarted=False)[0].text
    assert "until the server is pre-started, the first connection after a start may be TCP" in other
    assert "the first connection after a start may be TCP" in qc.doctor_checks(mesh, 3388)[0].text
