"""The web gateway (webgateway.py): on with install, for this computer only; off with --socket and by choice; its port
in somebody else's hands stops nothing; an update turns it on and says so, a rollback to a version without it takes it
away, uninstall leaves nothing of it."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from test_safe_update import newer, old_bundle
from test_udp import linux_only

from rdp_kit_server import cli, previous
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server import webgateway as gw
from rdp_kit_server import webtransport as wt
from rdp_kit_server.checks import FIX, INFO, OFF, OK, WARN
from rdp_kit_server.util import Stop

pytestmark = linux_only
TLS = ("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")


class Systemd:
    """What the gateway's units are doing: started, stopped, enabled."""

    def __init__(self, folder):
        self.folder, self.said, self.active, self.enabled, self.taken = folder, [], set(), set(), False
        self.failed: set[str] = set()

    def __call__(self, scope, *args, check=False):
        what, units = args[0], [a for a in args[1:] if not a.startswith("--")]
        out = ""
        if what == "is-active":
            out = "active" if units[0] in self.active else "failed" if units[0] in self.failed else "inactive"
        else:
            self.said.append((scope, *args))
        if what == "start" and (self.folder() / units[0]).exists() and not self.taken:
            self.active.add(units[0])
        if what == "enable":
            self.enabled |= set(units)
        if what in ("stop", "disable"):
            self.active -= set(units)
        if what == "disable":
            self.enabled -= set(units)
        return subprocess.CompletedProcess(args, 0, out + "\n", "")


@pytest.fixture(params=["sesman", "user-unit"])
def desk(box, monkeypatch, request):
    """box with a server that has the gateway; both ways of installing."""
    mode = request.param
    old = old_bundle(box)
    new = newer(box)
    (new.path / "bin" / gw.NAME).write_text("gateway\n", encoding="utf-8")
    folder = (lambda: box.linux.SYSTEM_UNITS) if mode == "sesman" else box.linux.user_units
    systemd = Systemd(folder)
    monkeypatch.setattr(gw, "_systemctl", systemd)
    monkeypatch.setattr(gw, "taken", lambda: systemd.taken)
    monkeypatch.setattr(gw, "holder", lambda: "websockify (process 7)")
    monkeypatch.setattr(cli, "plat", lambda: box.linux)

    class Desk:
        linux, old_server, server, sd, tmp = box.linux, old, new, systemd, box.tmp
        ran = box.ran

        def install(self, server=new, listen=None, **more):
            return box.linux.install(mode, None, server, listen=listen, **more)

        def unit(self, name):
            path = folder() / name
            return path.read_text(encoding="utf-8") if path.exists() else None

        @property
        def on(self):
            return gw.SOCKET in systemd.active and gw.SOCKET in systemd.enabled and bool(self.unit(gw.SERVICE))

        @property
        def nothing(self):
            return not systemd.active and not systemd.enabled and not self.unit(gw.SOCKET) \
                and not self.unit(gw.SERVICE) and not gw.present(self.record)

        @property
        def record(self):
            return rec.load(box.linux.record_dir(mode)) or rec.Record(mode, 3388, "", "")

        def checks(self):
            return gw.checks(self.record)[0]

    desk = Desk()
    desk.mode = mode
    return desk


def test_a_plain_install_has_it_for_this_computer_only(desk, capsys):
    record = desk.install()
    out = capsys.readouterr().out
    assert desk.on and gw.present(record) and not record.web_gateway_off
    ports = [line for line in desk.unit(gw.SOCKET).splitlines() if line.startswith("ListenStream=")]
    assert ports and set(ports) <= {"ListenStream=127.0.0.1:3390", "ListenStream=[::1]:3390"}
    service = desk.unit(gw.SERVICE)
    assert f'/bin/{gw.NAME}" "--origins" "{wt.DEFAULT_ORIGINS}" "--server" "127.0.0.1:3388"\n' in service
    assert int(service.split("LimitNOFILE=")[1].split()[0]) >= 600 and "StartLimitBurst=" in service
    assert "--listen" not in service and "RestrictAddressFamilies=AF_INET AF_INET6\n" in service
    for line in ("DynamicUser=yes", "IPAddressDeny=any", "IPAddressAllow=localhost", "ProtectHome=yes"):
        assert (f"{line}\n" in service) == (desk.mode == "sesman")  # a user's own systemd can't do these
    assert "The web gateway is on, 127.0.0.1:3390" in out and "install --disable-web-gateway" in out
    assert any("ssh -N -L 13390:127.0.0.1:3390 " in line for line in desk.linux.connect_lines(record))
    record.bind = "127.0.0.1,192.0.2.5"  # link prints the direct way then, so this line would lead to the wrong link
    assert not any("3390" in line for line in desk.linux.connect_lines(record))
    assert f"web gateway: on {gw._where()} (this computer only)" in desk.linux.status(record)[1]
    assert desk.checks().status == OK


def test_the_same_install_again_touches_nothing(desk, monkeypatch, capsys):
    desk.install()
    real = desk.linux.run
    monkeypatch.setattr(desk.linux, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "active\n", "")
                        if "is-active" in cmd else real(cmd, **k))
    desk.sd.said.clear()
    capsys.readouterr()
    plan = desk.linux.plan(desk.mode, None, desk.server)
    assert plan.unchanged and not plan.choice_pending
    desk.install()
    assert desk.sd.said == [] and desk.on and "web gateway" not in capsys.readouterr().out
    # only the gateway is turned off: the server isn't started again
    desk.ran.clear()
    plan = desk.linux.plan(desk.mode, None, desk.server, web_gateway=False)
    assert plan.unchanged and plan.choice_pending
    desk.install(web_gateway=False)
    assert desk.nothing and not [c for c in desk.ran if "stop" in c or "start" in c or "enable" in c]
    # and somebody stopped it: an install starts it again
    desk.install(web_gateway=True)
    desk.sd.active.clear()
    desk.install()
    assert desk.on


def test_off_by_choice_stays_off(desk, capsys):
    desk.install(web_gateway=False)
    assert desk.nothing and desk.record.web_gateway_off and desk.checks().status == OFF
    desk.install()
    assert desk.nothing
    assert "web gateway: off" in desk.linux.status(desk.record)[1]
    desk.install(web_gateway=True)
    assert desk.on
    capsys.readouterr()
    desk.install(web_gateway=False)
    assert desk.nothing and "The web gateway is off: port 3390 is closed." in capsys.readouterr().out


def test_a_server_it_cannot_reach_has_none(desk, capsys):
    mesh = lis.Listen("192.0.2.5")
    with pytest.raises(Stop, match="--enable-web-gateway: the server doesn't listen on 127.0.0.1"):
        desk.linux.plan(desk.mode, None, desk.server, listen=mesh, web_gateway=True)
    desk.install()
    desk.install(listen=mesh)
    assert desk.nothing and "No web gateway: the server doesn't listen on 127.0.0.1" in capsys.readouterr().out
    assert desk.checks().status == INFO and not desk.record.web_gateway_off  # the choice stays for later
    desk.install(listen=lis.Listen("192.0.2.5,127.0.0.2", 4000))
    assert desk.on and '"--server" "127.0.0.2:4000"' in desk.unit(gw.SERVICE)
    desk.install(listen=lis.Listen("127.0.0.1", 3390))
    assert desk.nothing


def test_every_address_has_the_computers_own_in_it():
    at = lambda bind, mode: gw._reached(lis.Listen(bind), mode)[0]  # noqa: E731
    assert at("0.0.0.0", "user-unit") == at("0.0.0.0", "sesman") == at("::", "sesman") == "127.0.0.1:3388"
    assert at("::", "user-unit") == ""  # that server's :: is IPv6 alone


def test_a_socket_has_no_gateway(desk):
    if desk.mode != "sesman":
        pytest.skip("--socket is the session manager's")
    desk.install()
    where = lis.Listen(socket=lis.DEFAULT_SOCKET)
    with pytest.raises(Stop, match="--enable-web-gateway: the server listens on a socket"):
        desk.linux.plan(desk.mode, None, desk.server, listen=where, web_gateway=True)
    desk.install(listen=where)
    assert desk.nothing


def test_a_taken_port_stops_nothing_and_is_named(desk, capsys):
    desk.sd.taken = True
    assert any("websockify (process 7) has port 3390" in line for line in
               desk.linux.describe(desk.linux.plan(desk.mode, None, desk.server)))
    record = desk.install()
    assert desk.nothing and record.server_version == desk.server.version
    assert "websockify (process 7) has port 3390 here. The server itself runs." in capsys.readouterr().out
    check = desk.checks()
    assert check.status == WARN and "websockify (process 7) has port 3390" in check.text
    assert not desk.linux.plan(desk.mode, None, desk.server).gateway_pending
    desk.sd.taken = False
    desk.install()
    assert desk.on


def test_who_has_the_port(monkeypatch):
    for text, want in (('LISTEN 0 5 127.0.0.1:3390 0.0.0.0:* users:(("python3",pid=42,fd=3)) uid:1000 ino:1 sk:2 <->',
                        "python3 (process 42)"),
                       ("LISTEN 0 5 127.0.0.1:3390 0.0.0.0:* ino:1 sk:2 <->", "a program of the user root")):
        monkeypatch.setattr(gw, "run", lambda cmd, text=text, **k: subprocess.CompletedProcess(cmd, 0, text, ""))
        assert gw.holder().startswith(want)


def test_an_update_turns_it_on_and_a_rollback_takes_it_away(desk, capsys):
    desk.install(desk.old_server)
    assert desk.nothing and gw.checks(desk.record) == []
    capsys.readouterr()
    plan = desk.linux.plan(desk.mode, None, desk.server)
    assert any("the web gateway is turned on" in line for line in desk.linux.describe(plan)) and desk.nothing
    desk.install()
    said = [line for line in capsys.readouterr().out.splitlines() if "web gateway" in line]
    assert desk.on and len(said) == 1 and said[0].startswith("== New: the web gateway on 127.0.0.1:3390")
    assert "install --disable-web-gateway" in said[0]
    back = desk.linux.back_plan(desk.mode)
    change = "   web gateway: from on (port 3390, for the users of this computer) to off"
    assert change in previous.reach_changes(*back.reach()) and change in desk.linux.describe_back(back)
    desk.linux.rollback(back)
    assert desk.nothing and "The web gateway is gone: port 3390 is closed." in capsys.readouterr().out
    # forward again: back with its version, and said before
    back = desk.linux.back_plan(desk.mode)
    assert any("web gateway: from off to on" in line for line in previous.reach_changes(*back.reach()))
    desk.linux.rollback(back)
    assert desk.on and gw.present(desk.record)


def test_an_update_gives_the_next_page_the_new_program(desk):
    desk.install()
    desk.sd.active.add(gw.SERVICE)
    desk.sd.said.clear()
    desk.install(video={"av1": False})  # the server starts again
    assert gw.SERVICE not in desk.sd.active and desk.on
    assert not [s for s in desk.sd.said if s[1] in ("stop", "disable") and gw.SOCKET in s]  # the port stays held


def test_uninstall_leaves_nothing_also_of_units_no_record_names(desk):
    desk.install()
    record = desk.record
    args = cli._inner_parser().parse_args(["uninstall", "--mode", desk.mode])
    assert cli._do(args) == 0
    assert not desk.unit(gw.SOCKET) and not desk.unit(gw.SERVICE)
    desk.install()
    record = desk.record
    gw._forget(record)
    record.save()
    assert cli._do(args) == 0
    assert desk.nothing


def test_an_older_versions_uninstall_knows_the_items(desk):
    kinds = {i["kind"] for i in desk.install().items if gw.SOCKET in str(i) or gw.SERVICE in str(i)}
    assert kinds == {"file", "unit"}


def test_its_pages_are_its_own_and_one_switch_fills_both(desk):
    desk.install(web_origins="https://RDP.example.org".lower() + ",https://a.example:443")
    assert '"https://rdp.example.org,https://a.example"' in desk.unit(gw.SERVICE)
    desk.install()
    assert '"https://rdp.example.org,https://a.example"' in desk.unit(gw.SERVICE)
    with pytest.raises(Stop, match="--web-origins"):
        desk.linux.plan(desk.mode, None, desk.server, web_origins="https://b.example", web_gateway=False)


def test_an_update_lets_in_no_page_the_server_did_not(desk, monkeypatch):
    # the old server took browsers of one page only, over WebTransport
    monkeypatch.setattr(desk.linux, "server_has_quic", lambda server, sesman: True)
    monkeypatch.setattr(desk.linux, "shadow_has_web", lambda server: True)
    desk.install(desk.old_server, quic=3388, web_origins="https://rdp.example.org")
    desk.install()
    assert '"--origins" "https://rdp.example.org" ' in desk.unit(gw.SERVICE)
    desk.install(web_origins="https://b.example")
    unit = (desk.linux.SYSTEM_UNITS / desk.linux.SESMAN if desk.mode == "sesman" else
            desk.linux.user_units() / desk.linux.USER_UNIT).read_text(encoding="utf-8")
    assert wt.origins_of(unit) == "https://b.example" and '"--origins" "https://b.example" ' in desk.unit(gw.SERVICE)


def test_a_page_as_a_browser_writes_it():
    assert gw.as_sent("https://a.example:443,http://localhost:80,https://a.example,https://b.example:0443") == \
        "https://a.example,http://localhost,https://b.example"
    assert gw.as_sent("https://[2001:DB8:0::1]:8443,https://192.0.2.7") == "https://[2001:db8::1]:8443,https://192.0.2.7"
    for bad in ("https://a..example", "https://192.0.2", "https://[1::2::3]", "https://x.999"):
        with pytest.raises(Stop, match="--web-origins"):
            gw.as_sent(bad)


def test_link_is_the_ssh_line_and_a_link_that_names_the_certificate(desk, monkeypatch, tmp_path):
    record = desk.install()
    cert = tmp_path / "shadow.crt"
    web = desk.linux.Web("", 0, tmp_path / "hashes.json", cert, None, True, False, None)
    monkeypatch.setattr(desk.linux, "web_of", lambda record, who: web)
    monkeypatch.setattr(desk.linux, "no_desktop_here", lambda user: False)
    monkeypatch.setattr(wt, "WAIT", 0)
    lines, code = desk.linux.link(record, "alice")
    assert code == 1 and any("trust the one it meets first" in line for line in lines)
    cert.write_text(TLS, encoding="utf-8")
    lines, code = desk.linux.link(record, "alice")
    assert code == 0 and "  ssh -N -L 13390:127.0.0.1:3390 alice@<this computer>" in lines
    assert f"  {wt.PAGE}#gateway=127.0.0.1:13390&pin={wt.tls_sha256(TLS)}&user=alice" in lines
    desk.sd.active.clear()  # it isn't running: the words that were there before
    assert "ssh -N" not in "\n".join(desk.linux.link(record, "alice")[0])


def test_doctor_sees_a_gateway_that_fails(desk):
    desk.install()
    desk.sd.failed.add(gw.SERVICE)
    assert desk.checks().status == FIX
    desk.sd.active.clear()
    assert desk.checks().status == FIX
    gw.program_of(gw._place(desk.mode)[2]).unlink()  # gone back with an older version's command
    assert desk.checks().status == FIX and "this server version has none" in desk.checks().text


def test_an_open_port_is_no_gateway_yet(desk, monkeypatch, capsys):
    """systemd holds the port also where it can't start the program: a container without the rights for a service's own
    user (2027-01-01: "Failed at step NAMESPACE"), and everything said it ran."""
    monkeypatch.setattr(gw, "answers", lambda seconds=5.0: False)
    record = desk.install()
    said = capsys.readouterr().out
    assert "The web gateway did not start; the server itself runs" in said and "The web gateway is on" not in said
    assert gw.connect_lines(record) == [] and not gw.usable(record)
    assert desk.checks().status == FIX and "nothing answers on 127.0.0.1:3390" in desk.checks().text


@pytest.mark.parametrize("says, good", [(b"HTTP/1.1 426 Upgrade Required\r\n\r\n", True), (b"", False)])
def test_the_gateway_itself_is_asked(monkeypatch, says, good):
    import socket
    import threading

    monkeypatch.undo()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        monkeypatch.setattr(gw, "PORT", s.getsockname()[1])

        def one():
            c, _ = s.accept()
            with c:
                c.recv(1000)
                c.sendall(says)

        other = threading.Thread(target=one)
        other.start()
        assert gw.answers(2) is good
        other.join()
    assert gw.answers(2) is False  # nobody listens there


def test_the_old_server_back_by_the_script_has_no_gateway_either(desk):
    """update.py: the script that needs nothing of the new version knows nothing of the gateway."""
    from rdp_kit_server import update

    desk.install()
    assert desk.on
    gw.program_of(gw._place(desk.mode)[2]).unlink()  # the old server's folder is back
    update._gateway_as_before(desk.record)
    assert not desk.on and not desk.unit(gw.SOCKET) and not desk.unit(gw.SERVICE)


def test_a_server_without_it(desk, capsys):
    with pytest.raises(Stop, match="has no web gateway"):
        desk.linux.plan(desk.mode, None, desk.old_server, web_gateway=True)
    desk.install(desk.old_server)
    assert "web gateway" not in capsys.readouterr().out and desk.nothing


def test_the_switches_go_through_the_command():
    for argv, want in (([], None), (["--enable-web-gateway"], True), (["--disable-web-gateway"], False)):
        assert cli.parser().parse_args(["install", *argv]).web_gateway is want
        assert cli._inner_parser().parse_args(["install", "--mode", "sesman", *argv]).web_gateway is want


def test_sudo_is_asked_for_it_only_when_it_will_run(desk, monkeypatch):
    if desk.mode != "sesman":
        pytest.skip("no administrator rights for the user's own units")
    asked = []
    monkeypatch.setattr(cli, "need_server", lambda: desk.server)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: asked.append("; ".join(why)) or 0)
    monkeypatch.setattr(desk.linux, "connect_lines", lambda record: [])
    for argv, there in (([], True), (["--disable-web-gateway"], False), (["--socket"], False),
                        (["--bind", "192.0.2.5"], False), (["--bind", "127.0.0.1,192.0.2.5"], True)):
        assert cli.main(["install", "--mode", "sesman", *argv]) == 0
        assert ("the web gateway on 127.0.0.1:3390" in asked[-1]) is there, argv


def test_only_linux_has_it(monkeypatch, capsys):
    monkeypatch.setattr(cli, "plat", lambda: None)
    monkeypatch.setattr(cli, "need_server", lambda: None)
    monkeypatch.setattr(cli.sys, "platform", "win32")
    with pytest.raises(Stop, match="for Linux"):
        cli.cmd_install(cli.parser().parse_args(["install", "--enable-web-gateway"]))
    with pytest.raises(AttributeError):  # goes on, and has no platform in this test
        cli.cmd_install(cli.parser().parse_args(["install", "--disable-web-gateway"]))
    assert gw.NOTHING_ELSEWHERE in capsys.readouterr().out


def test_the_taken_port_is_seen_on_each_address(monkeypatch):
    import socket

    monkeypatch.undo()  # the real one, on a port of its own
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        monkeypatch.setattr(gw, "PORT", s.getsockname()[1])
        assert gw.taken()
    assert not gw.taken()
    assert Path("/proc/net").exists()
