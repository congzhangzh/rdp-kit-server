"""RDP's UDP transport, opt-in (the release manager, 2026-11-30): install --enable-udp puts /multitransport
in the user unit's ExecStart, or --udp in the session manager's (Boss Cong, 2026-11-30: it relays
UDP to each user's shadow server); an update keeps it, --disable-udp takes it out; a host built
without it, the session manager on a socket and the other platforms are refused; doctor says
where UDP is offered and warns when it can't reach a client (a loopback address or a socket:
SSH tunnels TCP only)."""

# ruff: noqa: E501  (the kit's unit lines below are copied as they are)
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from rdp_kit_server import bundle, cli
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.checks import OFF, OK, WARN
from rdp_kit_server.util import Stop

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")

# the kit's user unit as build/linux/ has it, the line install rewrites
USER_UNIT = """[Unit]
Description=FreeRDP shadow server (this desktop session), on 127.0.0.1:3388

[Service]
# /bind-address:127.0.0.1 /port:3388: only this computer
ExecStart=%h/.local/opt/freerdp-host/bin/freerdp-shadow-cli /bind-address:127.0.0.1 /port:3388 /sec:tls /gfx-av1 /gfx-av2
Restart=on-failure
"""
SESMAN_UNIT = """[Service]
ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --bind 127.0.0.1 --port 3388 --headless-group freerdp-headless --shadow /opt/freerdp-host/bin/freerdp-shadow-cli -- /gfx-av1 /gfx-av2
"""


def exec_line(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("ExecStart="))


# --- the unit ------------------------------------------------------------------------------


@linux_only
def test_the_user_unit_takes_udp_after_its_listener():
    from rdp_kit_server.linux import offers_udp, with_listen, with_udp

    text = with_udp(with_listen(USER_UNIT, lis.Listen("192.0.2.5", 4000)), True)
    assert "freerdp-shadow-cli /bind-address:192.0.2.5 /port:4000 /multitransport /sec:tls" in exec_line(text)
    assert "# /bind-address:127.0.0.1 /port:3388: only this computer" in text  # the comment as it was
    assert offers_udp(text) and not offers_udp(USER_UNIT)
    assert with_udp(text, True) == text  # never twice
    assert with_udp(text, False) == USER_UNIT.replace("127.0.0.1 /port:3388 /sec", "192.0.2.5 /port:4000 /sec")


@linux_only
def test_any_form_of_the_option_in_a_kit_unit():
    from rdp_kit_server.linux import offers_udp, with_udp

    for on in ("+multitransport", "/multitransport:on"):
        unit = USER_UNIT.replace("/gfx-av2", f"/gfx-av2 {on}")
        assert offers_udp(unit), on
        assert not offers_udp(with_udp(unit, False)) and "multitransport" not in exec_line(with_udp(unit, False))
        assert exec_line(with_udp(unit, True)).count("multitransport") == 1
    for off in ("-multitransport", "/multitransport:off"):
        unit = USER_UNIT.replace("/gfx-av2", f"/gfx-av2 {off}")
        assert not offers_udp(unit), off
        on = with_udp(unit, True)  # no off-form left behind to win over it
        assert offers_udp(on) and off not in on
    assert not offers_udp(USER_UNIT.replace("/gfx-av2", "/gfx-av2 /multitransport -multitransport"))


@linux_only
def test_the_session_manager_unit_takes_udp_after_its_path():
    from rdp_kit_server.linux import offers_udp, with_listen, with_udp

    text = with_udp(with_listen(SESMAN_UNIT, lis.Listen("192.0.2.5", 4000)), True)
    assert exec_line(text) == ("ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --udp --bind 192.0.2.5 "
                               "--port 4000 --headless-group freerdp-headless --shadow "
                               "/opt/freerdp-host/bin/freerdp-shadow-cli -- /gfx-av1 /gfx-av2")
    assert offers_udp(text) and not offers_udp(SESMAN_UNIT)
    assert "multitransport" not in text  # the session manager adds it for each shadow server itself
    assert with_udp(text, True) == text  # never twice
    assert with_udp(text, False) == with_listen(SESMAN_UNIT, lis.Listen("192.0.2.5", 4000))
    assert with_udp(SESMAN_UNIT, False) == SESMAN_UNIT


@linux_only
def test_the_session_manager_unit_reads_only_its_own_options():
    from rdp_kit_server.linux import offers_udp, with_udp

    # after "--" the options are the shadow server's: neither taken for the session manager's
    # nor taken out
    theirs = SESMAN_UNIT.replace("-- /gfx-av1", "-- --udp /multitransport /gfx-av1")
    assert not offers_udp(theirs)
    assert "-- --udp /multitransport /gfx-av1" in exec_line(with_udp(theirs, False))
    assert exec_line(with_udp(theirs, True)).startswith(
        "ExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --udp --bind 127.0.0.1")
    # a kit unit that has it already, elsewhere among the session manager's options
    kits = SESMAN_UNIT.replace("--headless-group", "--udp --headless-group")
    assert offers_udp(kits) and exec_line(with_udp(kits, True)).count("--udp") == 1
    assert "--udp" not in exec_line(with_udp(kits, False))


@linux_only
def test_the_session_manager_on_a_socket_has_no_udp():
    from rdp_kit_server.linux import UDP_SOCKET, with_listen, with_udp

    on_socket = with_listen(SESMAN_UNIT, lis.Listen(socket=lis.DEFAULT_SOCKET))
    with pytest.raises(Stop) as e:
        with_udp(on_socket, True)
    assert str(e.value) == UDP_SOCKET == ("--enable-udp needs a network address, and a socket (--socket) has none: "
                                          "use --bind <address> instead")
    assert with_udp(on_socket, False) == on_socket


@linux_only
def test_sesman_has_udp_reads_its_help_on_stderr(monkeypatch, tmp_path):
    from rdp_kit_server import linux

    relay = ("  --udp                    also RDP's UDP on --bind/--port, relayed to each user's\n"
             "                           shadow server (not with --socket)\n")
    for out, err, want in (("", relay, True), (relay, "", True), ("", "  --socket <path>\n", False),
                           ("", "  --udp-port <n>\n", False), ("", "", False)):
        asked = []

        def run(cmd, out=out, err=err, asked=asked, **k):
            asked.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, out, err)

        monkeypatch.setattr(linux, "run", run)
        assert linux.sesman_has_udp(tmp_path) is want, err
        assert asked == [[str(tmp_path / "bin" / "freerdp-shadow-sesman"), "--help"]]


@linux_only
def test_shadow_has_udp_reads_its_help(monkeypatch, tmp_path):
    from rdp_kit_server import linux

    for out, err, want in (("    /multitransport  [experimental] Offer clients the UDP multitransport tunnel\n", "", True),
                           ("", "    +multitransport\n", True), ("    /gfx-av1\n", "", False), ("", "", False)):
        asked = []

        def run(cmd, out=out, err=err, asked=asked, **k):
            asked.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, out, err)

        monkeypatch.setattr(linux, "run", run)
        assert linux.shadow_has_udp(tmp_path) is want
        assert asked == [[str(tmp_path / "bin" / "freerdp-shadow-cli"), "/help"]]


# --- install, update, off: Linux user unit, systemd stubbed --------------------------------


@pytest.fixture
def box(monkeypatch, tmp_path):
    """linux.install against folders in tmp_path: systemctl recorded, not run."""
    from rdp_kit_server import linux
    from rdp_kit_server.bundle import Server

    server = tmp_path / "bundle"
    (server / "bin").mkdir(parents=True)
    # the session manager a drop-in may start (must-fix A looks for it): the test's own, never this host's /opt
    (server / "bin" / "freerdp-shadow-sesman").write_text("#!/bin/sh\n", encoding="utf-8")
    (server / "MANIFEST").write_text("FreeRDP's shadow server for Linux 20261130.6\n", encoding="utf-8")
    (server / linux.USER_UNIT).write_text(USER_UNIT, encoding="utf-8")
    (server / linux.SESMAN).write_text(SESMAN_UNIT, encoding="utf-8")
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(linux, "user_opt", lambda: tmp_path / "home" / ".local" / "opt" / "freerdp-host")
    monkeypatch.setattr(linux, "user_units", lambda: tmp_path / "home" / ".config" / "systemd" / "user")
    monkeypatch.setattr(linux, "OPT", tmp_path / "opt" / "freerdp-host")
    monkeypatch.setattr(linux, "SYSTEM_UNITS", tmp_path / "units")
    monkeypatch.setattr(linux, "SESMAN_STATE", tmp_path / "var-lib" / "freerdp-shadow-sesman")
    monkeypatch.setattr(linux, "_has_systemd", lambda: True)
    monkeypatch.setattr(linux, "RUN_USER", tmp_path / "run-user")  # no user's shadow server here
    monkeypatch.setattr(linux, "_home", lambda user: None)
    monkeypatch.setattr(linux.Path, "home", staticmethod(lambda: tmp_path / "home"))
    monkeypatch.setattr(linux.os, "chown", lambda *a, **k: None)
    monkeypatch.setattr(linux, "_wait_listen", lambda listen, seconds: True)
    monkeypatch.setattr(linux, "listens", lambda port, host="127.0.0.1": False)
    monkeypatch.setattr(linux, "selinux_enabled", lambda: False)
    has_udp = [True]
    monkeypatch.setattr(linux, "shadow_has_udp", lambda path: has_udp[0])
    sesman_udp = [True]
    monkeypatch.setattr(linux, "sesman_has_udp", lambda path: sesman_udp[0])
    monkeypatch.setattr(linux, "sesman_has_socket", lambda path: True)
    # a session manager without --tcp-congestion: the default falls back to the system's, so the
    # units here have none (test_bbr.py gives it one)
    monkeypatch.setattr(linux, "sesman_has_tcp_congestion", lambda path: False)
    ran: list[list[str]] = []

    def run(cmd, check=True, timeout=120, quiet=False):
        ran.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(linux, "run", run)
    return type("Box", (), {"linux": linux, "server": Server(server, "20261130.6", "k7", "a"),
                            "ran": ran, "has_udp": has_udp, "sesman_udp": sesman_udp, "tmp": tmp_path,
                            "unit": tmp_path / "home" / ".config" / "systemd" / "user" / linux.USER_UNIT,
                            "sesman_unit": tmp_path / "units" / linux.SESMAN})


@linux_only
def test_udp_install_update_and_off(box, capsys):
    linux = box.linux
    mesh = lis.Listen("192.0.2.5")
    record = linux.install("user-unit", None, box.server, listen=mesh, udp=True)
    assert "/bind-address:192.0.2.5 /port:3388 /multitransport " in exec_line(box.unit.read_text(encoding="utf-8"))
    assert record.udp and rec.load(box.tmp / "user").udp

    # an update without --enable-udp or --disable-udp keeps it, as it keeps the listener
    record = linux.install("user-unit", None, box.server, listen=None, udp=None)
    assert linux.offers_udp(box.unit.read_text(encoding="utf-8")) and record.udp and lis.of(record) == mesh
    assert "UDP:" not in capsys.readouterr().out

    # --disable-udp takes it out; an update after that keeps it out
    record = linux.install("user-unit", None, box.server, listen=None, udp=False)
    assert "multitransport" not in box.unit.read_text(encoding="utf-8") and not record.udp
    assert "== UDP: off now" in capsys.readouterr().out
    linux.install("user-unit", None, box.server, listen=None, udp=None)
    assert not rec.load(box.tmp / "user").udp and "multitransport" not in box.unit.read_text(encoding="utf-8")

    linux.install("user-unit", None, box.server, listen=None, udp=True)
    assert "== UDP: offered now" in capsys.readouterr().out
    assert linux.offers_udp(box.unit.read_text(encoding="utf-8"))


@linux_only
def test_a_plain_install_has_no_udp(box):
    record = box.linux.install("user-unit", None, box.server, listen=None)
    assert not record.udp and "multitransport" not in box.unit.read_text(encoding="utf-8")


@linux_only
def test_an_older_record_has_no_udp(tmp_path):
    (tmp_path / "install.json").write_text(
        '{"mode": "user-unit", "port": 3388, "server_version": "1", "kit_release": "k", "items": []}',
        encoding="utf-8")
    assert rec.load(tmp_path).udp is False


@linux_only
def test_a_host_without_udp_is_refused_before_anything_changes(box):
    from rdp_kit_server.linux import UDP_MISSING

    box.has_udp[0] = False
    with pytest.raises(Stop) as e:
        box.linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5"), udp=True)
    assert str(e.value) == UDP_MISSING and "WITH_RDPEUDP_SERVER" in UDP_MISSING
    assert not box.unit.exists() and rec.load(box.tmp / "user") is None and box.ran == []
    # over an install: refused before its server is stopped
    box.has_udp[0] = True
    box.linux.install("user-unit", None, box.server, listen=None)
    box.ran.clear()
    box.has_udp[0] = False
    with pytest.raises(Stop, match="no UDP"):
        box.linux.install("user-unit", None, box.server, listen=None, udp=True)
    assert box.ran == [] and "multitransport" not in box.unit.read_text(encoding="utf-8")
    # an update that keeps UDP off never asks
    box.linux.install("user-unit", None, box.server, listen=None)


@linux_only
def test_session_manager_udp_install_update_and_off(box, capsys):
    linux = box.linux
    mesh = lis.Listen("192.0.2.5")
    record = linux.install("sesman", None, box.server, for_user="alice", listen=mesh, udp=True)
    start = exec_line(box.sesman_unit.read_text(encoding="utf-8"))
    assert "freerdp-shadow-sesman --udp --bind 192.0.2.5 --port 3388 " in start and "multitransport" not in start
    assert record.udp and rec.load(box.tmp / "system").udp

    record = linux.install("sesman", None, box.server, for_user="alice", listen=None, udp=None)
    assert linux.offers_udp(box.sesman_unit.read_text(encoding="utf-8")) and record.udp and lis.of(record) == mesh
    assert "UDP:" not in capsys.readouterr().out

    record = linux.install("sesman", None, box.server, for_user="alice", listen=None, udp=False)
    assert "--udp" not in box.sesman_unit.read_text(encoding="utf-8") and not record.udp
    assert "== UDP: off now" in capsys.readouterr().out


@linux_only
def test_session_manager_without_the_relay_is_refused_before_anything_changes(box):
    from rdp_kit_server.linux import UDP_MISSING, UDP_MISSING_SESMAN

    box.sesman_udp[0] = False
    with pytest.raises(Stop) as e:
        box.linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen("192.0.2.5"), udp=True)
    assert str(e.value) == UDP_MISSING_SESMAN and "no UDP relay" in UDP_MISSING_SESMAN
    assert not box.sesman_unit.exists() and rec.load(box.tmp / "system") is None and box.ran == []
    # the relay, but a shadow server without /multitransport to hand the tunnel to
    box.sesman_udp[0], box.has_udp[0] = True, False
    with pytest.raises(Stop) as e:
        box.linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen("192.0.2.5"), udp=True)
    assert str(e.value) == UDP_MISSING and not box.sesman_unit.exists()


@linux_only
def test_session_manager_on_a_socket_refuses_udp(box, monkeypatch):
    from rdp_kit_server.linux import UDP_SOCKET

    (box.tmp / "run").mkdir()
    sock = lis.Listen(socket=str(box.tmp / "run" / "s.socket"))  # never the host's /run
    monkeypatch.setattr(box.linux, "_add_socket_group", lambda record, user: None)  # tested elsewhere
    with pytest.raises(Stop) as e:
        box.linux.install("sesman", None, box.server, for_user="alice", listen=sock, udp=True)
    assert str(e.value) == UDP_SOCKET and not box.sesman_unit.exists()
    # an update of a socket install asked for --udp: refused before it is stopped
    box.linux.install("sesman", None, box.server, for_user="alice", listen=sock)
    box.ran.clear()
    with pytest.raises(Stop, match="needs a network address"):
        box.linux.install("sesman", None, box.server, for_user="alice", listen=None, udp=True)
    assert box.ran == [] and "--udp" not in box.sesman_unit.read_text(encoding="utf-8")
    # UDP on an address, then onto a socket: --disable-udp with it
    record = box.linux.install("sesman", None, box.server, for_user="alice", listen=lis.Listen("192.0.2.5"),
                               udp=True)
    with pytest.raises(Stop, match="needs a network address"):
        box.linux.install("sesman", None, box.server, for_user="alice", listen=sock)
    record = box.linux.install("sesman", None, box.server, for_user="alice", listen=sock, udp=False)
    assert not record.udp and "--udp" not in box.sesman_unit.read_text(encoding="utf-8")


# --- the command line ----------------------------------------------------------------------


@pytest.fixture
def bundled(monkeypatch, tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    (server / "MANIFEST").write_text("FreeRDP's shadow server for Linux 20261130.6\n", encoding="utf-8")
    monkeypatch.setattr(bundle, "SERVER", server)
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(rec, "user_dir", lambda: tmp_path / "user")
    return server


def test_the_flags_parse_to_on_off_and_keep():
    for argv, want in (([], None), (["--enable-udp"], True), (["--disable-udp"], False)):
        assert cli.parser().parse_args(["install", *argv]).udp is want
        assert cli._inner_parser().parse_args(["install", "--mode", "user-unit", *argv]).udp is want


def test_other_platforms_take_udp_bind_and_the_firewall_but_not_a_socket(bundled, monkeypatch, capsys):
    """Windows and macOS (the product owner's v2, 2026-12-01): --bind, --enable-udp and
    --open-firewall go through to the install that runs with the rights; --socket stays Linux's."""
    asked = []

    class Elsewhere:
        @staticmethod
        def needs_admin(mode):
            return True

        @staticmethod
        def why_admin(mode, port, headless_user):
            return []

        @staticmethod
        def record_dir(mode):
            return bundled.parent / "system"

    monkeypatch.setattr(cli, "plat", lambda: Elsewhere)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: asked.append(inner) or 0)
    for platform in ("win32", "darwin"):
        monkeypatch.setattr(cli.sys, "platform", platform)
        assert cli.main(["install", "--bind", "192.0.2.5", "--enable-udp", "--open-firewall"]) == 0
        inner = cli._inner_parser().parse_args(asked[-1][1:])
        assert (inner.bind, inner.udp, inner.open_firewall) == ("192.0.2.5", True, True)
        assert cli.main(["install", "--socket"]) == 2
        assert "--socket is for Linux's session manager" in capsys.readouterr().out


@linux_only
def test_the_session_manager_modes_pass_udp_on(bundled, monkeypatch, capsys):
    from rdp_kit_server import linux

    asked = []
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: asked.append(inner) or 0)
    monkeypatch.setattr(linux, "connect_lines", lambda record: [])
    for mode in ("sesman", "headless"):
        assert cli.main(["install", "--mode", mode, "--bind", "192.0.2.5", "--enable-udp"]) == 0
        args = cli._inner_parser().parse_args(asked[-1][1:])
        assert args.mode == "sesman" and args.udp is True and args.bind == "192.0.2.5"
        assert (args.headless_user is not None) == (mode == "headless")
    assert cli.main(["install", "--mode", "sesman", "--disable-udp"]) == 0
    assert cli._inner_parser().parse_args(asked[-1][1:]).udp is False


@linux_only
def test_udp_with_a_socket_is_refused_at_once(bundled, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_do", lambda args: pytest.fail("nothing runs"))
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: pytest.fail("no admin rights asked"))
    assert cli.main(["install", "--enable-udp", "--socket", "--mode", "sesman"]) == 2
    assert ("rdp-kit-server: --enable-udp needs a network address, and a socket (--socket) has none: use --bind "
            "<address> instead") in capsys.readouterr().out


@linux_only
def test_install_passes_udp_through_to_the_part_that_does_it(bundled, monkeypatch, capsys):
    got = []
    real_do = cli._do
    monkeypatch.setattr(cli, "_do", lambda args: got.append(args) or 0)
    for argv, want in (([], None), (["--enable-udp"], True), (["--disable-udp"], False)):
        assert cli.main(["install", "--mode", "user-unit", "--bind", "192.0.2.5", *argv]) == 0
        assert got[-1].udp is want and got[-1].bind == "192.0.2.5"

    class Linux:  # _do on to linux.install, with --enable-udp as it was given
        @staticmethod
        def install(mode, port, server, headless_user=None, for_user=None, listen=None, udp=None, video=None, camera=None,
                    firewall=None, tcp_congestion=None, usb=None, quic=None, web_origins=None, web_host=None, prestart=None, free_memory=None,
                    web_gateway=None):
            got.append(udp)

    monkeypatch.setattr(cli, "plat", lambda: Linux)
    base = ["install", "--mode", "user-unit", "--bundle", str(bundled)]
    for argv, want in (([], None), (["--enable-udp"], True), (["--disable-udp"], False)):
        assert real_do(cli._inner_parser().parse_args([*base, *argv])) == 0
        assert got[-1] is want


@linux_only
def test_install_says_udp_and_warns_on_loopback(bundled, monkeypatch, capsys, tmp_path):
    from rdp_kit_server import linux

    def do(args):
        record = rec.new(tmp_path / "user", mode="user-unit", port=3388, server_version="1",
                         kit_release="k", udp=bool(args.udp))
        lis.store(record, lis.from_options(args.bind, args.port, None) or lis.Listen())
        record.save()
        return 0

    monkeypatch.setattr(cli, "_do", do)
    monkeypatch.setattr(linux, "connect_lines", lambda record: [])
    assert cli.main(["install", "--mode", "user-unit", "--enable-udp"]) == 0
    out = capsys.readouterr().out
    assert 'It offers UDP on 127.0.0.1:3388 too, for clients that tick "Use UDP".' in out
    assert "UDP can't cross an SSH tunnel (ssh -L), so clients on the tunnel stay on TCP. For UDP, bind an address they reach directly (your mesh): uvx rdp-kit-server install --bind <mesh address>" in out
    assert cli.main(["install", "--mode", "user-unit", "--enable-udp", "--bind", "192.0.2.5"]) == 0
    out = capsys.readouterr().out
    assert "It offers UDP on 192.0.2.5:3388 too" in out and "SSH tunnel" not in out
    assert cli.main(["install", "--mode", "user-unit", "--disable-udp"]) == 0
    assert "UDP" not in capsys.readouterr().out


# --- doctor --------------------------------------------------------------------------------


def _record(tmp_path, udp=False, **listen) -> rec.Record:
    record = rec.new(tmp_path, mode="user-unit", port=3388, server_version="1", kit_release="k", udp=udp)
    lis.store(record, lis.Listen(**listen))
    return record


@linux_only
def test_doctor_says_where_udp_is_offered(tmp_path):
    from rdp_kit_server.linux import udp_checks, with_listen, with_udp

    mesh = lis.Listen("192.0.2.5", 4000)
    unit = with_udp(with_listen(USER_UNIT, mesh), True)
    checks = udp_checks(_record(tmp_path, udp=True, bind="192.0.2.5", port=4000), unit)
    assert [(c.id, c.status, c.text) for c in checks] == [
        ("udp", OK, 'UDP offered on 192.0.2.5:4000 (for clients that tick "Use UDP")')]


@linux_only
def test_doctor_reads_the_session_managers_udp(tmp_path):
    from rdp_kit_server.linux import udp_checks, with_listen, with_udp

    unit = with_udp(with_listen(SESMAN_UNIT, lis.Listen("192.0.2.5")), True)
    record = rec.new(tmp_path, mode="sesman", port=3388, server_version="1", kit_release="k", udp=True)
    lis.store(record, lis.Listen("192.0.2.5"))
    assert [(c.id, c.status, c.text) for c in udp_checks(record, unit)] == [
        ("udp", OK, 'UDP offered on 192.0.2.5:3388 (for clients that tick "Use UDP")')]
    assert [c.status for c in udp_checks(record, with_listen(SESMAN_UNIT, lis.Listen("192.0.2.5")))] == [OFF]
    lis.store(record, lis.Listen())  # on 127.0.0.1: the same warning as the user unit's
    checks = {c.id: c for c in udp_checks(record, with_udp(SESMAN_UNIT, True))}
    assert checks["udp"].status == OK and checks["udp-tunnel"].status == WARN


@linux_only
def test_doctor_udp_off(tmp_path):
    from rdp_kit_server.linux import udp_checks, with_listen

    checks = udp_checks(_record(tmp_path, bind="192.0.2.5"), with_listen(USER_UNIT, lis.Listen("192.0.2.5")))
    assert [(c.id, c.status, c.text) for c in checks] == [("udp", OFF, "UDP: off")]


@linux_only
def test_doctor_warns_udp_on_loopback_or_a_socket(tmp_path, monkeypatch, capsys):
    from rdp_kit_server.linux import udp_checks, with_udp

    for listen in ({}, {"bind": "::1"}, {"socket": lis.DEFAULT_SOCKET}):
        checks = {c.id: c for c in udp_checks(_record(tmp_path, udp=True, **listen), with_udp(USER_UNIT, True))}
        assert checks["udp"].status == OK, listen
        warn = checks["udp-tunnel"]
        assert warn.status == WARN
        assert warn.text == ("UDP can't cross an SSH tunnel (ssh -L), so clients on the tunnel stay on TCP. "
                             "For UDP, bind an address they reach directly (your mesh)")
        assert warn.fix == "uvx rdp-kit-server install --bind <mesh address>"
    # a warning, not a failure: doctor's code stays 0
    monkeypatch.setattr(cli, "doctor_checks", lambda: (checks.values(), None))
    assert cli.cmd_doctor(type("A", (), {"json": False})()) == 0
    out = capsys.readouterr().out
    assert "ok    UDP offered on /run/freerdp-sesman/sesman.socket" in out
    assert "WARN  UDP can't cross an SSH tunnel" in out


@linux_only
def test_doctor_believes_the_unit_and_falls_back_on_the_record(tmp_path):
    from rdp_kit_server.linux import udp_checks, with_udp

    # the unit on disk is what the server runs with, whatever the record says
    assert udp_checks(_record(tmp_path, udp=True, bind="192.0.2.5"), USER_UNIT)[0].status == OFF
    assert udp_checks(_record(tmp_path, bind="192.0.2.5"), with_udp(USER_UNIT, True))[0].status == OK
    # no unit to read: the record
    assert udp_checks(_record(tmp_path, udp=True, bind="192.0.2.5"), None)[0].status == OK
    assert udp_checks(_record(tmp_path, bind="192.0.2.5"), None)[0].status == OFF


@linux_only
def test_linux_doctor_reads_the_installed_unit(box, monkeypatch):
    linux = box.linux
    record = linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5"), udp=True)
    monkeypatch.setattr(linux.cam, "check", lambda me, tool, kit="": None)
    monkeypatch.setattr(linux, "_encoder", lambda cli, me="": None)
    monkeypatch.setattr(linux, "_ssh", lambda: None)
    monkeypatch.setattr(linux, "_xrdp", lambda: None)
    monkeypatch.setattr(linux.drive, "checks", lambda opt, home: [])
    checks = {c.id: c for c in linux.doctor(record, None) if c}
    assert checks["udp"].text == 'UDP offered on 192.0.2.5:3388 (for clients that tick "Use UDP")'
    assert "udp-tunnel" not in checks
    box.unit.write_text(USER_UNIT, encoding="utf-8")  # taken out by hand: doctor says what runs
    assert {c.id: c for c in linux.doctor(record, None) if c}["udp"].status == OFF


def test_the_record_keeps_udp(tmp_path):
    record = _record(tmp_path, udp=True)
    record.save()
    assert rec.load(tmp_path).udp is True
    assert Path(tmp_path / "install.json").read_text(encoding="utf-8").count('"udp": true') == 1
