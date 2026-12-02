"""install --bind a,b,… (plan-sesman-multi-bind step c; Boss Cong's yes, 2026-12-02): up to 5
addresses on one port, the session manager's --bind list or the shadow's /bind-address list; the
firewall and the warning per address; --missing-address (the session manager only); doctor and
status name every address and say which one still waits. The product owner's words
(rdp-product-plan drafts/installer-bind-list-words.v1.md). Example addresses 192.0.2.x and
2001:db8:: only."""

# ruff: noqa: E501  (the units' lines are copied as they are)
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from test_record_and_cli import nowhere  # noqa: F401 - the fixture
from test_udp import SESMAN_UNIT, USER_UNIT, exec_line

from rdp_kit_server import bundle, cli, firewall, previous, settings, util
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.checks import WARN
from rdp_kit_server.util import Stop

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
TWO = lis.Listen("127.0.0.1,192.0.2.20", 3388)
THREE = lis.Listen("127.0.0.1,192.0.2.20,2001:db8::20", 3388)


# --- the list and its refusals -----------------------------------------------------------------


def test_a_list_is_kept_canonical_in_one_string():
    assert lis.check_bind("127.0.0.1, 192.0.2.20,[2001:db8::20]") == "127.0.0.1,192.0.2.20,2001:db8::20"
    assert lis.from_options("127.0.0.1,192.0.2.20", None, None) == TWO
    assert THREE.binds == ("127.0.0.1", "192.0.2.20", "2001:db8::20")


@pytest.mark.parametrize("bind, said", [
    ("127.0.0.1,192.0.2.1,192.0.2.2,192.0.2.3,192.0.2.4,192.0.2.5",
     "--bind: at most 5 addresses (the server opens one socket per address)"),
    ("192.0.2.20,127.0.0.1,192.0.2.20", "--bind: 192.0.2.20 is listed twice"),
    ("192.0.2.20,[2001:db8::1],2001:db8::1", "--bind: 2001:db8::1 is listed twice"),
    ("0.0.0.0,192.0.2.20", "--bind: 0.0.0.0 already means every address: give it alone, or list the addresses you want"),
    ("127.0.0.1,::", "--bind: :: already means every address: give it alone, or list the addresses you want"),
    ("127.0.0.1,mesh.example", "--bind: mesh.example is not an IP address (IPv6 may be written with or without brackets)"),
    ("localhost", "--bind: localhost is not an IP address (IPv6 may be written with or without brackets)"),
    ("127.0.0.1,", "--bind: 127.0.0.1, is not an IP address (IPv6 may be written with or without brackets)")])
def test_the_four_refusals_in_the_product_owners_words(bind, said):
    with pytest.raises(lis.ListenError) as e:
        lis.from_options(bind, None, None)
    assert str(e.value) == said


def test_one_address_is_as_it_always_was():
    one = lis.Listen("192.0.2.5", 4000)
    assert (one.text(), one.addresses(), one.server_list(), one.ssh_target()) == \
        ("192.0.2.5:4000", "192.0.2.5", "192.0.2.5", "192.0.2.5:4000")
    assert one.inner_args() == ["--bind", "192.0.2.5", "--port", "4000"]
    six = lis.Listen("::1", 4000)
    assert (six.text(), six.server_list(), six.ssh_target()) == ("[::1]:4000", "::1", "[::1]:4000")


def test_a_list_is_said_and_written_in_each_form():
    assert TWO.text() == "127.0.0.1:3388 and 192.0.2.20:3388"  # the session manager's own form
    assert THREE.addresses() == "127.0.0.1, 192.0.2.20 and [2001:db8::20]"  # the product owner's joining
    assert THREE.server_list() == "127.0.0.1,192.0.2.20,[2001:db8::20]"  # FreeRDP's list form
    assert THREE.reachable() == ("192.0.2.20", "2001:db8::20") and not TWO.local()
    assert lis.Listen("127.0.0.1,::1").local() and lis.Listen("127.0.0.1,::1").reachable() == ()
    # probes and the SSH target take a loopback address first, wherever it is in the list
    mesh_first = lis.Listen("192.0.2.20,::1", 3388)
    assert mesh_first.probe_host() == "::1,192.0.2.20" and mesh_first.ssh_target() == "[::1]:3388"


def test_listens_asks_each_address_until_one_answers(monkeypatch):
    asked = []

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def connect(where, timeout):
        asked.append(where[0])
        if where[0] != "192.0.2.20":
            raise OSError("refused")
        return Conn()

    monkeypatch.setattr(util.socket, "create_connection", connect)
    assert util.listens(3388, "127.0.0.1,192.0.2.20") and asked == ["127.0.0.1", "192.0.2.20"]
    asked.clear()
    assert not util.listens(3388, "127.0.0.1") and asked == ["127.0.0.1"]


def test_the_record_keeps_the_list_and_the_switch(tmp_path):
    record = rec.new(tmp_path, mode="sesman", server_version="x", kit_release="y", port=3388)
    lis.store(record, lis.Listen("127.0.0.1,192.0.2.20", 3388, missing="error"))
    record.save()
    again = rec.load(tmp_path)
    assert (again.bind, again.missing_address) == ("127.0.0.1,192.0.2.20", "error")
    assert lis.of(again) == lis.Listen("127.0.0.1,192.0.2.20", 3388, missing="error")
    lis.store(again, lis.Listen(socket=lis.DEFAULT_SOCKET))
    assert again.missing_address == ""


# --- --missing-address -------------------------------------------------------------------------


def test_the_switch_goes_to_the_session_manager_only_when_it_isnt_the_default():
    assert lis.from_options("127.0.0.1,192.0.2.20", None, None, "retry").missing == ""
    error = lis.from_options("127.0.0.1,192.0.2.20", None, None, "error")
    assert error.inner_args() == ["--bind", "127.0.0.1,192.0.2.20", "--port", "3388", "--missing-address", "error"]
    with pytest.raises(lis.ListenError) as e:
        lis.from_options(None, None, lis.DEFAULT_SOCKET, "error")
    assert str(e.value) == lis.MISSING_SOCKET


def test_an_update_keeps_the_switch_as_it_keeps_udp():
    before = SimpleNamespace(socket="", bind="127.0.0.1,192.0.2.20", port=3388, missing_address="error")
    # alone: on the listener the server has
    assert cli.with_missing(None, "retry", before) == lis.Listen("127.0.0.1,192.0.2.20", 3388)
    # left out with a new --bind: the one it has
    assert cli.with_missing(lis.Listen("192.0.2.30", 3388), None, before).missing == "error"
    assert cli.with_missing(None, None, before) is None  # nothing asked: the update keeps everything
    on_socket = SimpleNamespace(socket=lis.DEFAULT_SOCKET, bind="", port=3388, missing_address="")
    with pytest.raises(Stop) as e:
        cli.with_missing(None, "error", on_socket)
    assert str(e.value) == ("--missing-address works with --bind addresses; a socket (--socket) is a file that is "
                            "always there: leave --missing-address out")


@pytest.mark.skipif(not sys.platform.startswith(("linux", "win32", "darwin")), reason="no platform module")
def test_the_switch_is_refused_off_the_linux_session_manager(nowhere, capsys, tmp_path, monkeypatch):  # noqa: F811
    server = tmp_path / "server"
    server.mkdir()
    (server / "MANIFEST").write_text("FreeRDP's shadow server for Linux 20261202.15\n", encoding="utf-8")
    monkeypatch.setattr(bundle, "SERVER", server)
    mode = ["--mode", "user-unit"] if sys.platform.startswith("linux") else []
    assert cli.main(["install", *mode, "--missing-address", "error"]) == 2
    assert ("--missing-address is for the Linux session manager: here the server needs every address at start"
            in capsys.readouterr().out)


def test_the_help_in_the_product_owners_words(capsys):
    with pytest.raises(SystemExit):
        cli.main(["install", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert ("--bind ADDRESS[,ADDRESS…] where the server listens (up to 5 addresses, one port; default 127.0.0.1: "
            "this computer only, reached over SSH)") in text
    assert ("--missing-address retry|error Linux session manager: an address that isn't there yet at start: retry "
            "every 5 s and serve the others meanwhile (retry, the default), or refuse to start (error)") in text


def test_the_dry_run_says_the_switch_when_it_changes(tmp_path):
    old = rec.new(tmp_path, mode="sesman", server_version="1", kit_release="k", port=3388, bind="127.0.0.1,192.0.2.20")
    server = SimpleNamespace(version="1", kit_release="k")
    from rdp_kit_server import codecs

    lines = previous.record_lines(old, server, lis.Listen("127.0.0.1,192.0.2.20", missing="error"), False,
                                  codecs.of(old), tmp_path / "install.json", system="linux")
    assert "   a missing address at start: retry (the default) -> refuse to start" in lines


# --- the units ----------------------------------------------------------------------------------


@linux_only
def test_the_units_take_the_list():
    from rdp_kit_server.linux import with_listen

    sesman = exec_line(with_listen(SESMAN_UNIT, lis.Listen("127.0.0.1,2001:db8::20", 3388, missing="error")))
    assert " --bind 127.0.0.1,[2001:db8::20] --port 3388 --missing-address error --headless-group" in sesman
    # an update rewrites the switch it wrote, and one address is byte-identical to before
    again = with_listen(with_listen(SESMAN_UNIT, lis.Listen("127.0.0.1,192.0.2.20", missing="error")), lis.Listen())
    assert again == SESMAN_UNIT
    user = exec_line(with_listen(USER_UNIT, TWO))
    assert " /bind-address:127.0.0.1,192.0.2.20 /port:3388 /sec:tls" in user
    with pytest.raises(Stop) as e:
        with_listen(USER_UNIT, lis.Listen("127.0.0.1,192.0.2.20", missing="error"))
    assert str(e.value) == lis.MISSING_NOT_HERE


def test_windows_and_the_mac_take_the_list():
    from rdp_kit_server import codecs, macos, windows

    assert windows.server_args(3388, listen=THREE)[0] == "/bind-address:127.0.0.1,192.0.2.20,[2001:db8::20]"
    assert macos.daemon_args(TWO, codecs.Video(), False)[0] == "/bind-address:127.0.0.1,192.0.2.20"


# --- the firewall, per address ------------------------------------------------------------------


def test_ufw_opens_each_address_other_computers_reach():
    opens, closes = firewall.commands("ufw", THREE, udp=True)
    assert opens == [["ufw", "allow", "proto", p, "to", a, "port", "3388"]
                     for p in ("tcp", "udp") for a in ("192.0.2.20", "2001:db8::20")]
    assert closes == [["ufw", "delete", *c[1:]] for c in opens]
    assert firewall.commands("ufw", lis.Listen("0.0.0.0"), False)[0] == [
        ["ufw", "allow", "proto", "tcp", "to", "any", "port", "3388"]]


def test_windows_firewall_lets_in_the_addresses_other_computers_reach():
    from rdp_kit_server import windows

    (tcp,) = windows.firewall_commands(THREE, udp=False)
    assert "localip=192.0.2.20,2001:db8::20" in tcp
    (tcp,) = windows.firewall_commands(lis.Listen("::"), udp=False)
    assert "localip=any" in tcp


# --- doctor and status ----------------------------------------------------------------------------


def test_the_settings_line_names_every_address():
    sesman = ["/opt/freerdp-host/bin/freerdp-shadow-sesman", "--bind", "127.0.0.1,192.0.2.20", "--port", "3388",
              "--udp", "--", "/gfx-av1"]
    assert settings.line(sesman) == "settings: listens on 127.0.0.1 and 192.0.2.20, port 3388 (TCP and UDP); video: AV1"
    cli_line = ["x/freerdp-shadow-cli", "/bind-address:127.0.0.1,192.0.2.20,[2001:db8::20]", "/port:3388"]
    assert settings.line(cli_line) == "settings: listens on 127.0.0.1, 192.0.2.20 and [2001:db8::20], port 3388"
    error = [*sesman[:5], "--missing-address", "error", *sesman[5:]]
    assert settings.line(error) == settings.line(sesman).replace("; video: AV1", "; video: AV1; a missing address at start: refuse to start")
    retry = [*sesman[:5], "--missing-address", "retry", *sesman[5:]]
    assert settings.line(retry) == settings.line(sesman)  # its default: not said
    assert settings.open_without_login(settings.parse(["x/freerdp-shadow-cli", "/bind-address:127.0.0.1,192.0.2.20", "-auth"]))
    assert not settings.open_without_login(settings.parse(["x/freerdp-shadow-cli", "/bind-address:127.0.0.1,[::1]", "-auth"]))


JOURNAL = """\
[12:00:00:000] [4242:4242] [INFO][com.freerdp.server.shadow.sesman] - [listen_all]: listening on 127.0.0.1:3388 and 192.0.2.20:3388 and [2001:db8::20]:3388
[12:00:00:001] [4242:4242] [WARN][com.freerdp.server.shadow.sesman] - [listen_all]: 192.0.2.20:3388: waiting for the address to appear; trying again every 5 s
[12:00:00:002] [4242:4242] [WARN][com.freerdp.server.shadow.sesman] - [listen_all]: [2001:db8::20]:3388: cannot listen yet (Address not available); trying again every 5 s
[12:00:05:002] [4242:4242] [INFO][com.freerdp.server.shadow.sesman] - [retry]: listening on [2001:db8::20]:3388 now (TCP and UDP)
"""


@linux_only  # linux.py imports grp, which Windows lacks
def test_the_waiting_addresses_come_from_the_session_managers_log():
    from rdp_kit_server import linux

    assert linux.waiting_addresses(JOURNAL) == {"192.0.2.20": ""}
    assert linux.waiting_addresses(JOURNAL.rsplit("\n", 2)[0]) == {"192.0.2.20": "", "2001:db8::20": "Address not available"}
    assert linux.waiting_line("192.0.2.20", "") == (
        "192.0.2.20: waiting for the address to appear (the server retries every 5 s; the others already listen)")
    assert linux.waiting_line("2001:db8::20", "Address not available") == (
        "[2001:db8::20]: can't listen there yet (Address not available); the server retries every 5 s")


@linux_only  # linux.py imports grp, which Windows lacks
def test_doctor_says_each_waiting_address_with_its_fix(monkeypatch):
    from rdp_kit_server import linux

    monkeypatch.setattr(linux, "sesman_waiting", lambda record: {"192.0.2.20": ""})
    (check,) = linux.waiting_checks(SimpleNamespace(mode="sesman", socket=""))
    assert check.status == WARN and check.fix == "is the network that owns 192.0.2.20 up? (ip -brief address)"


@linux_only  # linux.py imports grp, which Windows lacks
def test_the_journal_is_read_for_this_start_only(monkeypatch):
    from rdp_kit_server import linux

    ran = []

    def run(cmd, **k):
        ran.append(cmd)
        out = "c0ffee\n" if cmd[0] == "systemctl" else JOURNAL
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    monkeypatch.setattr(linux, "run", run)
    record = SimpleNamespace(mode="sesman", socket="")
    assert linux.sesman_waiting(record) == {"192.0.2.20": ""}
    assert ran[1][-1] == "_SYSTEMD_INVOCATION_ID=c0ffee"
    assert linux.sesman_waiting(SimpleNamespace(mode="user-unit", socket="")) == {}


@pytest.mark.parametrize("bind, lines", [
    ("127.0.0.1,192.0.2.20,2001:db8::20", [
        "192.0.2.20 is reachable by other computers on that network, without SSH",
        "[2001:db8::20] is reachable by other computers on that network, without SSH"]),
    ("192.0.2.20", ["listening on 192.0.2.20:3388: other computers can reach this server directly, without SSH; "
                    "the password is the only lock"]),
    ("127.0.0.1,::1", ["firewall: nothing to open (the server listens on 127.0.0.1 and [::1] only; clients come in over SSH)"])])
def test_doctor_warns_per_address_other_computers_reach(bind, lines, monkeypatch, tmp_path):
    record = rec.new(tmp_path, mode="sesman", server_version="1", kit_release="k", port=3388, bind=bind)
    monkeypatch.setattr(rec, "find", lambda: [record])
    monkeypatch.setattr(cli, "plat", lambda: SimpleNamespace(doctor=lambda r, s: [], start_line=lambda r: None))
    monkeypatch.setattr(cli, "listen_checks", lambda where: [])
    monkeypatch.setattr(bundle, "bundled", lambda: None)
    checks, _ = cli.doctor_checks()
    assert [c.text for c in checks if c.id == "firewall"] == lines
