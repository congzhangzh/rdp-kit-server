"""The first connection of all is a browser's, over QUIC, behind Linux's session manager (the product owner,
2026-12-22; found by the web client's test on a fresh computer: `install --enable-quic`, then `link` said "none").
The session manager starts a user's server ahead of time only with --udp, for a user on its list, while a desktop of
theirs runs. So --enable-quic turns UDP on unless --disable-udp was chosen, an update changes nothing by itself, and
`link` and the end of install wait for the server or say the reason and the one command."""

from __future__ import annotations

import getpass
import json
import os
import time

import pytest
from test_udp import box, linux_only  # noqa: F401 - the fixture
from test_webtransport import _link_store

from rdp_kit_server import cli, desktop
from rdp_kit_server import listen as lis
from rdp_kit_server import prestart as pre
from rdp_kit_server import quic as qc
from rdp_kit_server import record as rec
from rdp_kit_server import webtransport as wt

pytestmark = linux_only
MESH = lis.Listen("192.0.2.5")
SHARES = "QUIC shares UDP port 3388 with RDP's own UDP, so that is on too (--disable-udp turns it off)."
TCP_FIRST = "The first connection after a start has to come over TCP; after it, the link works."
CERT = [{"sha256": "d" * 64, "notBefore": 0, "notAfter": 4102444800}]


@pytest.fixture
def host(box, monkeypatch):  # noqa: F811
    """A session manager with QUIC and WebTransport; the one who runs the tests is the user, with a desktop."""
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    monkeypatch.setattr(linux, "shadow_has_web", lambda path: True)
    monkeypatch.setattr(linux, "web_config_dirs", lambda sesman: [box.tmp / "config"])
    monkeypatch.setattr(linux, "_group_members", lambda name: [])
    monkeypatch.setattr(wt, "WAIT", 0)
    monkeypatch.setattr(linux, "PROC_NET_UNIX", box.tmp / "net-unix")
    box.me, box.desktop = getpass.getuser(), [True]
    monkeypatch.setattr(pre, "desktop_runs", lambda uid: box.desktop[0])
    monkeypatch.setattr(desktop, "to_install", lambda tool: [])  # one is installed, whatever this computer has

    def install(**what):
        what.setdefault("listen", None)
        return linux.install("sesman", None, box.server, for_user=box.me, **what)

    box.install = install
    return box


def unit(host) -> str:
    return host.sesman_unit.read_text(encoding="utf-8")


def up(host) -> None:
    """The user's server started: its certificates and its socket."""
    _link_store(host.tmp / "config" / "freerdp", CERT)
    listening(host, "00010000 0001 01")


def listening(host, how: str) -> None:
    """The kernel's list of Unix sockets, as it shows a listening one, or a client's end."""
    sock = host.linux.RUN_USER / str(os.getuid()) / "freerdp-sesman-shadow-gnome.sock"
    host.linux.PROC_NET_UNIX.write_text("Num       RefCount Protocol Flags    Type St Inode Path\n"
                                        f"00000000f73823c1: 00000002 00000000 {how} 133331765 {sock}\n",
                                        encoding="utf-8")


def test_enable_quic_turns_the_shared_udp_on_at_a_first_install(host, capsys):
    record = host.install(listen=MESH, quic=qc.ONE_PORT)
    assert record.udp and record.udp_off is False and host.linux.offers_udp(unit(host))
    said = capsys.readouterr().out
    assert said.count(SHARES) == 1 and "didn't record" not in said


def test_and_at_a_later_one_and_an_update_alone_changes_nothing(host, capsys):
    host.install(listen=MESH, udp=True, quic=qc.ONE_PORT)
    record = host.install(udp=False)
    assert not record.udp and record.udp_off is True
    record.udp_off = None  # as a record from before the choice was kept has it
    record.save()
    capsys.readouterr()
    record = host.install()  # an update without either switch
    assert not record.udp and record.udp_off is None and not host.linux.offers_udp(unit(host))
    assert SHARES not in capsys.readouterr().out
    record = host.install(quic=qc.ONE_PORT)
    assert record.udp and record.udp_off is False
    said = capsys.readouterr().out
    assert SHARES in said and "didn't record whether UDP was turned off on purpose" in said


def test_an_old_record_file_has_no_choice(host):
    record = host.install(listen=MESH, quic=4000)
    data = json.loads(record.path.read_text(encoding="utf-8"))
    del data["udp_off"]
    record.path.write_text(json.dumps(data), encoding="utf-8")
    assert rec.load(record.path.parent).udp_off is None


@pytest.mark.parametrize("together", [True, False])
def test_disable_udp_wins_now_or_earlier(host, together):
    if together:
        record = host.install(listen=MESH, udp=False, quic=qc.ONE_PORT)
    else:
        host.install(listen=MESH, udp=False)
        record = host.install(quic=qc.ONE_PORT)
    assert record.quic == 3388 and not record.udp and record.udp_off is True
    lines, works = host.linux.link_after_install(record, host.me, True)
    assert not works and TCP_FIRST in " ".join(lines) and lines[-1] == "  uvx rdp-kit-server install --enable-udp"
    assert host.install(udp=True).udp_off is False  # and --enable-udp takes the choice back


def test_disable_udp_while_it_is_off_already_is_kept_without_a_restart(host, monkeypatch):
    host.install(listen=MESH)
    plan = host.linux.plan("sesman", None, host.server, for_user=host.me, udp=False)
    assert plan.choice_pending  # so the command line doesn't stop at "nothing to change"
    plan.unchanged = True
    host.ran.clear()
    assert host.linux.apply(plan).udp_off is True and not host.ran
    assert rec.load(host.tmp / "system").udp_off is True


def test_quic_on_a_port_of_its_own_leaves_udp_as_it_is(host):
    record = host.install(listen=MESH, quic=4000)
    assert record.quic == 4000 and not record.udp and record.udp_off is False
    assert TCP_FIRST in " ".join(host.linux.link_after_install(record, host.me, True)[0])
    host.install(udp=True)  # with UDP on the session manager relays that port too, and starts servers ahead
    assert host.linux.web_of(rec.load(host.tmp / "system"), host.me).setting is None


def test_a_host_without_the_udp_relay_still_takes_quic(host):
    host.sesman_udp[0] = False
    record = host.install(listen=MESH, quic=qc.ONE_PORT)
    assert record.quic == 3388 and not record.udp


def test_the_user_unit_is_as_before(host):
    record = host.linux.install("user-unit", None, host.server, listen=MESH, quic=qc.ONE_PORT)
    assert record.quic == 3388 and not record.udp


def test_quic_off_says_that_udp_stays(host, capsys):
    host.install(listen=MESH, quic=qc.ONE_PORT)
    record = host.install(quic=0)
    assert record.udp and "RDP's own UDP stays on (--disable-udp turns it off)" in capsys.readouterr().out


def test_the_dry_run_says_it_too(host):
    plan = host.linux.plan("sesman", None, host.server, for_user=host.me, listen=MESH, quic=qc.ONE_PORT)
    assert f"   {SHARES}" in host.linux.describe(plan)


# --- link, and the end of install ------------------------------------------------------------------------


def test_with_everything_on_the_link_comes_and_works(host):
    record = host.install(listen=MESH, quic=qc.ONE_PORT)
    lines, code = host.linux.link(record, host.me)
    assert code == 1 and lines[-2:] == [f"No link yet. {wt.NOT_YET}", "  uvx rdp-kit-server doctor"]
    up(host)
    lines, code = host.linux.link(record, host.me)
    assert code == 0 and lines[-1].startswith(f"  {wt.PAGE}#wt=192.0.2.5:3388&hashes={'d' * 64}")
    end, works = host.linux.link_after_install(record, host.me, True)
    assert works and end == ["", wt.LINK_TITLE, lines[-1]]
    assert host.linux.link_after_install(record, host.me, False) == ([], False)  # nothing typed, nothing missing


def test_certificates_of_an_earlier_start_are_no_server(host):
    record = host.install(listen=MESH, quic=qc.ONE_PORT)
    up(host)
    listening(host, "00000000 0001 03")  # what a connection's end looks like: nobody listens
    end, works = host.linux.link_after_install(record, host.me, True)
    assert not works and end[1:3] == [pre.NOT_UP[0], "  uvx rdp-kit-server doctor"] and "#wt=" in end[-1]


def test_no_desktop_is_said_at_once(host, monkeypatch, capsys):
    record = host.install(listen=MESH, quic=qc.ONE_PORT)
    host.desktop[0] = False
    monkeypatch.setattr(wt, "WAIT", 30)
    capsys.readouterr()
    began = time.monotonic()
    lines, code = host.linux.link(record, host.me)
    assert time.monotonic() - began < 5 and "Waiting" not in capsys.readouterr().out
    assert code == 1 and lines[-2] == ("No link yet. No desktop of yours is running on this computer. Log in to it "
                                       "once, then run link again.")
    monkeypatch.setattr(host.linux, "_group_members", lambda name: [host.me])  # headless: nobody sits there
    lines, _ = host.linux.link(record, host.me)
    assert "has to come over TCP" in lines[-2] and "Log in" not in lines[-2]


def test_an_update_says_what_is_missing_and_the_command(host):
    host.install(listen=MESH, udp=True, quic=qc.ONE_PORT)
    record = host.install(udp=False)
    record.udp_off = None
    end, works = host.linux.link_after_install(record, host.me, False)
    assert not works and "RDP's own UDP is off" in end[1] and end[2] == "  uvx rdp-kit-server install --enable-udp"
    pre.FILE.write_text("someone-else\n", encoding="utf-8")
    end, _ = host.linux.link_after_install(record, host.me, False)
    assert end[2] == "  uvx rdp-kit-server install --enable-udp --enable-prestart"  # one command for both


def test_link_waits_and_says_so(host, monkeypatch, capsys):
    record = host.install(listen=MESH, quic=qc.ONE_PORT)
    monkeypatch.setattr(wt, "WAIT", 30)
    monkeypatch.setattr(wt.time, "sleep", lambda s: up(host))  # it starts while link waits
    capsys.readouterr()
    assert host.linux.link(record, host.me)[1] == 0
    assert "Waiting for the server to start and make its certificates (up to 30 s) ..." in capsys.readouterr().out


def test_the_very_end_of_install(host, capsys):
    record = host.install(listen=MESH, quic=qc.ONE_PORT)
    up(host)
    args = type("Args", (), {"quic": ""})()
    capsys.readouterr()
    cli.browser_link(host.linux, args, record, host.me)
    said = capsys.readouterr().out.strip().splitlines()
    assert said[0] == wt.LINK_TITLE and said[-1] == wt.NEXT
    args.quic = None
    cli.browser_link(host.linux, args, record, host.me)
    assert capsys.readouterr().out == ""


def test_desktop_runs_reads_name_and_real_uid(monkeypatch, tmp_path):
    def process(pid, name, uid):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "status").write_text(f"Name:\t{name}\nUmask:\t0022\nUid:\t{uid}\t0\t0\t0\n", encoding="utf-8")

    monkeypatch.setattr(pre, "PROC", tmp_path)
    process("10", "gnome-shell", 120)  # the login screen's own
    process("11", "gnome-shell-cal", 1000)
    assert not pre.desktop_runs(1000) and pre.desktop_runs(120)
    process("12", "kwin_wayland", 1000)
    assert pre.desktop_runs(1000)


SERVICES = "your own background services (systemctl --user) run from the start of the computer"


@pytest.fixture
def door(host, monkeypatch):
    """Which servers (by folder) start a desktop for a QUIC connection, and somebody who gets one."""
    has = {host.server.path}
    monkeypatch.setattr(host.linux, "sesman_has_door", lambda path: path in has)
    monkeypatch.setattr(host.linux, "_group_members", lambda name: [host.me])
    host.door = has
    return host


def test_the_background_services_are_said_once(door, capsys):
    door.install(listen=MESH, quic=qc.ONE_PORT)
    assert capsys.readouterr().out.count(SERVICES) == 1
    plan = door.linux.plan("sesman", None, door.server, for_user=door.me)
    assert door.linux.background_lines(plan)  # the server it had was from before: this update brings it
    door.door.add(plan.opt)
    assert not door.linux.background_lines(plan)  # and the next one says nothing
    off = door.linux.plan("sesman", None, door.server, for_user=door.me, quic=0)
    assert not door.linux.background_lines(off)


def test_the_background_services_only_where_it_applies(door, capsys, monkeypatch):
    door.install(listen=MESH, quic=4000)  # without RDP's UDP the session manager starts nothing ahead
    door.install(quic=qc.ONE_PORT, udp=False)
    assert SERVICES not in capsys.readouterr().out
    plan = door.linux.plan("sesman", None, door.server, for_user=door.me, udp=True)
    assert door.linux.background_lines(plan)
    monkeypatch.setattr(door.linux, "_group_members", lambda name: [])
    assert not door.linux.background_lines(plan)  # nobody gets a desktop started
    door.door.clear()
    assert not door.linux.background_lines(plan)  # a server from before


def test_whether_a_server_has_it_is_read_from_the_program(host):
    program = host.tmp / "some" / "bin" / "freerdp-shadow-sesman"
    assert not host.linux.sesman_has_door(host.tmp / "some")
    program.parent.mkdir(parents=True)
    program.write_bytes(b"\x7fELF /multitransport\0")
    assert not host.linux.sesman_has_door(host.tmp / "some")
    program.write_bytes(b"\x7fELF /multitransport\0/sesman-door\0")
    assert host.linux.sesman_has_door(host.tmp / "some")


def test_link_says_nothing_of_a_desktop_while_its_server_is_up(host):
    """Soul's processes have none of the names desktop_runs looks for; its server answers, so the link works now."""
    record = host.install(listen=MESH, quic=qc.ONE_PORT)
    host.desktop[0] = False
    up(host)
    lines, _code = host.linux.link(record, "sam")
    assert not any("No desktop of yours" in line for line in lines) and "#wt=" in lines[-1]


def test_link_without_any_desktop_names_the_headless_install(host, monkeypatch):
    record = host.linux.install("user-unit", None, host.server, listen=MESH)
    host.desktop[0] = False
    monkeypatch.setattr(desktop, "none_installed", lambda: True)
    lines, code = host.linux.link(record, "sam")
    assert code == 1 and lines[0].startswith("No link yet. No desktop is running on this computer")
    assert lines[-1].endswith(f"install --mode headless --bind {MESH.bind} --enable-quic")
    monkeypatch.setattr(desktop, "none_installed", lambda: False)  # one is installed, nobody is logged in now
    assert "QUIC is off" in host.linux.link(record, "sam")[0][-2]
