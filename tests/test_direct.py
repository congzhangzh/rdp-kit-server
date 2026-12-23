"""Windows and macOS: QUIC and WebTransport from the service itself (direct.py), so a browser connects
without a gateway (Boss Cong, 2026-12-22). The system's commands are recorded, not run."""

from __future__ import annotations

import hashlib
import json
import plistlib
import subprocess
from types import SimpleNamespace

import pytest

from rdp_kit_server import cli, direct, macos, previous, windows
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server import webtransport as wt
from rdp_kit_server.bundle import Server
from rdp_kit_server.util import Stop

HELP_ALL = "    /quic[:<port>]  take QUIC\n    /quic-web:<origins>  browsers\n    /quic-web-host:<name>\n"
MESH = lis.Listen("192.0.2.5")
WEB = f"/quic-web:{wt.DEFAULT_ORIGINS}"


class Machine:
    """A Windows PC or a Mac for install: what the service runs with, what the network's kind is."""

    def __init__(self, tmp_path):
        self.tmp, self.ran = tmp_path, []
        self.help, self.command, self.rule, self.kind = HELP_ALL, "", False, "Private"

    def run(self, cmd, check=True, quiet=False, timeout=120):
        self.ran.append(cmd)
        out, code = "", 0
        if cmd[1:2] == ["/help"]:
            out = self.help
        elif cmd[:2] == ["sc.exe", "query"]:
            code, out = (0, "        STATE              : 4  RUNNING\n") if self.command else (1, "")
        elif cmd[:2] == ["sc.exe", "qc"]:
            code, out = (0, f"        BINARY_PATH_NAME   : {self.command}\n") if self.command else (1, "")
        elif cmd[1:2] == ["install"]:
            self.command = f"{cmd[0]} run --log x -- " + " ".join(cmd[cmd.index("--") + 1:])
        elif cmd[1:] == ["uninstall"]:
            self.command = ""
        elif cmd[3:5] == ["add", "rule"]:
            self.rule = True
        elif cmd[3:5] == ["delete", "rule"]:
            self.rule = False
        elif cmd[3:5] == ["show", "rule"]:
            code = 0 if self.rule else 1
        elif cmd[0] == "powershell.exe":
            out = f"{self.kind}|mesh\n"
        return subprocess.CompletedProcess(cmd, code, out, "")

    def options(self):
        return windows.options_of(self.command)

    def added(self):
        return [(c[8], c[9]) for c in self.ran if c[3:5] == ["add", "rule"]]


@pytest.fixture
def pc(monkeypatch, tmp_path):
    m = Machine(tmp_path)
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "MANIFEST").write_text("FreeRDP's shadow server for Windows 20261222.2\n", encoding="utf-8")
    m.server = Server(bundle, "20261222.2", "20261222.2", "a")
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("SystemRoot", str(tmp_path / "win"))
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(windows, "run", m.run)
    monkeypatch.setattr(direct, "run", m.run)
    monkeypatch.setattr(windows, "service_environment", lambda: [])
    monkeypatch.setattr(windows, "listens", lambda port, host="127.0.0.1": False)
    monkeypatch.setattr(windows, "wait_listens", lambda port, seconds, host="127.0.0.1": True)
    monkeypatch.setattr(wt.time, "sleep", lambda s: None)
    return m


def install(m, **switches):
    return windows.install("service", 3388, m.server, **switches)


def certificates(folder, days=30):
    """What the server writes at its start: hashes.json and its TLS certificate."""
    (folder / "webtransport").mkdir(parents=True, exist_ok=True)
    now = wt.time.time()
    (folder / "webtransport" / "hashes.json").write_text(json.dumps(
        {"validUntil": now + days * 86400, "hashes": [{"sha256": "ab" * 32, "notAfter": now + days * 86400}]}),
        encoding="utf-8")
    (folder / "shadow.crt").write_text("-----BEGIN CERTIFICATE-----\nAAEC\n-----END CERTIFICATE-----\n",
                                       encoding="utf-8")
    return hashlib.sha256(b"\x00\x01\x02").hexdigest()


# --- the options -----------------------------------------------------------------------------------------


def test_the_options_and_reading_them_back():
    for now, args in ((direct.Direct(3388, "https://a.example", "192.0.2.5"),
                       ["/quic", "/quic-web:https://a.example", "/quic-web-host:192.0.2.5"]),
                      (direct.Direct(4433, "https://a.example,https://b.example"),
                       ["/quic:4433", "/quic-web:https://a.example,https://b.example"]),
                      (direct.Direct(), [])):
        assert now.args(3388) == args
        assert direct.of(["/bind-address:192.0.2.5", "/port:3388", *args]) == now
    assert direct.of(None) == direct.Direct()


# --- Windows ---------------------------------------------------------------------------------------------


def test_windows_quic_on_kept_moved_and_off(pc, capsys):
    record = install(pc, listen=MESH, quic=-1)
    assert record.quic == 3388
    assert pc.options()[-3:] == ["/quic", WEB, "/quic-web-host:192.0.2.5"]
    # an update without a switch keeps it, and the one port follows the TCP port and the address
    record = install(pc)
    assert record.quic == 3388 and pc.options()[-3:] == ["/quic", WEB, "/quic-web-host:192.0.2.5"]
    record = install(pc, listen=lis.Listen("192.0.2.9", 4000))
    assert record.quic == 4000 and pc.options()[-3:] == ["/quic", WEB, "/quic-web-host:192.0.2.9"]
    # the pages and the address: named, kept, and the address back to the bind one
    install(pc, web_origins="https://rdp.example.org", web_host="home.example.org")
    install(pc)
    assert pc.options()[-2:] == ["/quic-web:https://rdp.example.org", "/quic-web-host:home.example.org"]
    install(pc, web_host="auto")
    assert pc.options()[-1] == "/quic-web-host:192.0.2.9"
    capsys.readouterr()
    record = install(pc, quic=0)
    assert record.quic == 0 and not [o for o in pc.options() if "quic" in o]
    said = capsys.readouterr().out
    # a real update says whom it can't count, before it touches the service; one that had no QUIC doesn't
    assert "== QUIC: off now" in said and said.index(previous.QUIC_UNCOUNTED) < said.index("== the service")
    install(pc, listen=lis.Listen("192.0.2.5"))
    assert previous.QUIC_UNCOUNTED not in capsys.readouterr().out


def test_windows_off_by_default_and_nothing_asks_the_server(pc):
    record = install(pc, listen=MESH)
    assert record.quic == 0 and not [o for o in pc.options() if "quic" in o]
    assert not [c for c in pc.ran if c[1:2] == ["/help"]]


@pytest.mark.parametrize("helped, switches, words", [
    ("    /quic-cc:<name>\n", {"quic": -1}, "the Windows server in"),
    ("    /quic[:<port>]\n", {"quic": -1}, "can't take browsers directly yet"),
    (HELP_ALL, {"web_origins": "https://a.example"}, "add --enable-quic"),
    (HELP_ALL, {"web_host": "a.example"}, "add --enable-quic")])
def test_windows_refuses_before_it_changes_anything(pc, helped, switches, words):
    pc.help = helped
    with pytest.raises(Stop) as stop:
        install(pc, listen=MESH, **switches)
    assert words in str(stop.value)
    assert not pc.command and not (pc.tmp / "system").exists() and not (pc.tmp / "pf").exists()


def test_windows_the_same_install_again_changes_nothing(pc, monkeypatch):
    install(pc, listen=MESH, quic=-1)
    monkeypatch.setattr(windows.previous, "same_server", lambda *a: True)
    assert windows.plan("service", 3388, pc.server).unchanged
    assert windows.plan("service", 3388, pc.server, quic=-1).unchanged
    assert not windows.plan("service", 3388, pc.server, quic=0).unchanged


def test_windows_firewall_only_when_asked_then_udp_beside_tcp(pc, capsys):
    record = install(pc, listen=MESH, quic=-1)
    assert pc.added() == []
    (hint,) = windows.install_hints(record)
    assert hint.text == "Windows Firewall may block UDP 3388: browsers then can't connect."
    assert hint.fix.startswith("To let it in: ") and hint.fix.endswith(
        " install --enable-quic --open-firewall (as administrator)")
    # the exact command works: it opens TCP and UDP for the bound address, once each
    record = install(pc, quic=-1, firewall=True)
    assert pc.added() == [("protocol=TCP", "localport=3388"), ("protocol=UDP", "localport=3388")]
    assert windows.install_hints(record) == []


def test_windows_an_update_that_has_the_rule_adds_udp_and_says_so(pc, capsys):
    install(pc, listen=MESH, firewall=True)
    assert pc.added() == [("protocol=TCP", "localport=3388")]
    pc.ran.clear()
    capsys.readouterr()
    record = install(pc, quic=-1)
    assert pc.added() == [("protocol=TCP", "localport=3388"), ("protocol=UDP", "localport=3388")]
    assert "TCP and UDP port 3388" in capsys.readouterr().out
    assert [i["kind"] for i in record.items].count("firewall") == 1
    pc.ran.clear()
    install(pc, quic=0)  # and off again: UDP's rule goes, TCP's stays
    assert pc.added() == [("protocol=TCP", "localport=3388")]


def test_windows_firewall_words_and_ports():
    words, ports = windows.firewall_words, windows.firewall_ports
    assert words(MESH, False, 0) == "TCP port 3388" and words(MESH, True, 3388) == "TCP and UDP port 3388"
    assert words(MESH, False, 4433) == "TCP port 3388 and UDP port 4433"
    assert words(MESH, True, 4433) == "TCP and UDP port 3388 and UDP port 4433"
    assert ports(MESH, True, 3388) == [("TCP", 3388), ("UDP", 3388)]


@pytest.mark.parametrize("quic", [-1, None])  # with QUIC and without: TCP clients meet the same firewall
def test_windows_says_when_the_network_is_public(pc, quic):
    record = install(pc, listen=MESH, quic=quic, firewall=True)
    pc.kind = "Public"
    (check,) = windows.firewall_checks(record, MESH)
    assert windows.install_hints(record) == [check]  # doctor and install say the same
    assert check.text == (
        "Windows treats this network as public, so other computers can't reach this server. If it is your own network, "
        "set it to Private: Settings > Network & internet > (your network) > Private network.")
    assert "Set-NetConnectionProfile -InterfaceAlias 'mesh' -NetworkCategory Private" in check.fix
    asked = next(c for c in pc.ran if c[0] == "powershell.exe")[-1]
    assert asked.count("{") == asked.count("}") and "'192.0.2.5'" in asked
    assert not [c for c in pc.ran if "Set-NetConnectionProfile" in " ".join(c)]  # said, never done
    assert windows.ps_quoted("Mia's \u2019mesh\u2019") == "Mia''s \u2019\u2019mesh\u2019\u2019"


@pytest.mark.parametrize("quic", [-1, None])
def test_windows_says_when_the_network_has_no_category(pc, quic):
    record = install(pc, listen=MESH, quic=quic, firewall=True)
    pc.kind = "none"
    (check,) = windows.firewall_checks(record, MESH)
    assert windows.install_hints(record) == [check]
    assert check.text == (
        "Windows gives the network of 192.0.2.5 (mesh) no category, and the firewall rule covers private and domain "
        "networks only: other computers may not reach this server.")
    assert check.fix == ""


@pytest.mark.parametrize("kind", ["Private", "DomainAuthenticated", ""])  # "": Windows didn't say
def test_windows_says_nothing_about_a_network_the_rule_covers(pc, kind):
    record = install(pc, listen=MESH, quic=-1, firewall=True)
    pc.kind = kind
    assert windows.firewall_checks(record, MESH) == [] and windows.install_hints(record) == []


def test_windows_with_two_addresses_names_the_closed_one(pc):
    two = lis.Listen("192.0.2.5,192.0.2.6")
    pc.kind = "Public"
    assert [c.text.split(".")[0] for c in windows.network_checks(two)][0].endswith("can't reach this server at 192")
    assert "at 192.0.2.6. If it is" in windows.network_checks(two)[1].text


@pytest.mark.parametrize("bind", ["0.0.0.0", "::"])
@pytest.mark.parametrize("answer, said", [
    ("Public|Wi-Fi", [("WARN", "Windows treats this network as public, so other computers can't reach this server.")]),
    ("Public|Wi-Fi\nPublic|Wi-Fi", [("WARN", "Windows treats this network as public, ")]),  # IPv4 and IPv6
    ("Public|Wi-Fi\nnone|vEthernet", [("WARN", "Windows treats the network of Wi-Fi as public, so other computers there "),
                                      ("WARN", "Windows gives the network of vEthernet no category, ")]),
    ("Private|Ethernet\nPublic|Mesh\nnone|vEthernet", [("INFO", "Windows treats the network of Mesh as public, ")]),
    ("Private|Ethernet", []), ("DomainAuthenticated|Ethernet\nnone|vEthernet", []), ("", [])])
def test_windows_on_every_address_names_the_closed_networks(monkeypatch, bind, answer, said):
    asked = []
    monkeypatch.setattr(windows, "run", lambda cmd, **k: asked.append(cmd[-1]) or SimpleNamespace(stdout=answer))
    checks = windows.network_checks(lis.Listen(bind))
    assert len(checks) == len(said)
    for check, (status, text) in zip(checks, said):
        assert check.status == getattr(windows, status) and check.text.startswith(text)
    assert len(asked) == 1 and ("IPv4" in asked[0]) is (bind == "0.0.0.0") and "fe80" in asked[0]


def test_windows_a_tunnel_only_server_has_no_firewall_lines(pc):
    record = install(pc, quic=-1)
    assert windows.install_hints(record) == [] and pc.options()[-1] == WEB  # no address browsers reach


def test_windows_dry_run_names_quic_and_the_rule(pc):
    install(pc, listen=MESH, firewall=True)
    said = "\n".join(windows.describe(windows.plan("service", 3388, pc.server, quic=-1)))
    assert "QUIC: off -> on UDP 3388" in said and "TCP and UDP port 3388 let in" in said and f"/quic {WEB}" in said
    install(pc, quic=-1)
    assert previous.QUIC_UNCOUNTED in "\n".join(
        windows.describe(windows.plan("service", 3388, pc.server, quic=0)))


# --- link and doctor, with and without the rights -------------------------------------------------------


@pytest.mark.parametrize("system, command", [("windows", " link"), ("macos", "sudo ")])
def test_link_without_rights_says_the_exact_command(monkeypatch, tmp_path, system, command):
    monkeypatch.setattr(direct, "is_admin", lambda: False)
    options = ["/port:3388", "/quic", WEB, "/quic-web-host:192.0.2.5"]
    lines, code = direct.link(options, tmp_path, "mia", system)
    assert code == 1 and "only administrators can read" in lines[0] and command in lines[0].splitlines()[-1]
    assert ("PowerShell" in lines[0]) is (system == "windows")
    (certs,) = [c for c in direct.doctor_checks(MESH, options, tmp_path, system) if c.id == "webtransport-certs"]
    assert "weren't checked" in certs.text and "no certificates yet" not in certs.text


def test_link_with_rights_is_the_ready_link(monkeypatch, tmp_path):
    pin = certificates(tmp_path)
    monkeypatch.setattr(direct, "is_admin", lambda: True)
    lines, code = direct.link(["/port:3388", "/quic", WEB, "/quic-web-host:192.0.2.5"], tmp_path, "mia", "windows")
    assert code == 0
    assert lines[-1] == f"  {wt.PAGE}#wt=192.0.2.5:3388&hashes={'ab' * 32}&pin={pin}&user=mia"


def test_link_with_quic_off_says_only_that(monkeypatch, tmp_path):
    monkeypatch.setattr(direct, "is_admin", lambda: False)
    lines, code = direct.link(["/port:3388"], tmp_path, "mia", "macos")
    assert code == 1 and "QUIC is off" in lines[0] and "--enable-quic" in lines[1] and len(lines) == 2


def test_doctor_says_from_the_first_connect_and_listening_never_reachable(monkeypatch, tmp_path):
    monkeypatch.setattr(direct, "is_admin", lambda: True)
    checks = direct.doctor_checks(MESH, ["/port:3388", "/quic", WEB, "/quic-web-host:192.0.2.5"], tmp_path, "windows")
    said = " ".join(c.text for c in checks)
    assert "from the first connect" in said and "may be TCP" not in said and "session manager" not in said
    assert [c.id for c in direct.doctor_checks(MESH, ["/port:3388"], tmp_path, "macos")] == ["quic", "webtransport"]


def test_the_end_of_install_has_the_link_or_the_command(monkeypatch, tmp_path):
    options = ["/port:3388", "/quic", WEB, "/quic-web-host:192.0.2.5"]
    late, shown = direct.link_after_install(options, tmp_path, "mia", "macos", wait=0)
    assert "isn't ready yet" in late[1] and "sudo " in late[1] and not shown
    certificates(tmp_path)
    lines, shown = direct.link_after_install(options, tmp_path, "mia", "macos", wait=0)
    assert lines[-1].startswith(f"  {wt.PAGE}#wt=") and shown
    assert direct.link_after_install(options[:3], tmp_path, "mia", "macos", wait=0) == ([], False)  # no address
    assert direct.link_after_install(["/port:3388"], tmp_path, "mia", "macos", wait=0) == ([], False)


# --- macOS -----------------------------------------------------------------------------------------------


@pytest.fixture
def mac(monkeypatch, tmp_path):
    m = Machine(tmp_path)
    m.plist = tmp_path / "daemon.plist"
    m.server = Server(tmp_path / "bundle", "20261222.2", "20261222.2", "a")

    def run(cmd, check=True, quiet=False, timeout=120):
        if cmd[:1] == ["/bin/bash"]:  # the kit's install-daemon.sh: its own options, then ours
            port, extra = cmd[cmd.index("--port") + 1], cmd[cmd.index("--") + 1:]
            with m.plist.open("wb") as f:
                plistlib.dump({"ProgramArguments": ["freerdp-shadow-cli", f"/port:{port}", *extra]}, f)
        return m.run(cmd, check, quiet, timeout)

    real = macos.plist_arguments
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(macos, "run", run)
    monkeypatch.setattr(direct, "run", run)
    monkeypatch.setattr(macos, "plist_arguments", lambda: real(m.plist))
    monkeypatch.setattr(macos, "root_home", lambda: tmp_path / "root")
    monkeypatch.setattr(macos, "running", lambda: True)
    monkeypatch.setattr(macos, "listens", lambda port, host="127.0.0.1": False)
    for name in ("APP", "DAEMON_PLIST", "AGENT_PLIST", "LEGACY_DAEMON_PLIST", "LEGACY_AGENT_PLIST"):
        monkeypatch.setattr(macos, name, tmp_path / "none" / name)
    return m


def test_macos_quic_on_kept_and_off(mac, monkeypatch, capsys):
    def install(**switches):
        return macos.install("daemon", 3388, mac.server, **switches)

    record = install(listen=MESH, quic=-1)
    assert record.quic == 3388 and macos.plist_arguments()[-3:] == ["/quic", WEB, "/quic-web-host:192.0.2.5"]
    assert ("state", str(mac.tmp / "root" / ".config" / "freerdp" / "shadow")) in [
        (i["kind"], i.get("path")) for i in record.items]
    monkeypatch.setattr(macos.previous, "same_server", lambda *a: True)
    assert macos.plan("daemon", 3388, mac.server).unchanged
    assert install(web_origins="https://a.example").quic == 3388
    assert macos.plist_arguments()[-2:] == ["/quic-web:https://a.example", "/quic-web-host:192.0.2.5"]
    said = "\n".join(macos.describe(macos.plan("daemon", 3388, mac.server, quic=0)))
    assert "QUIC: on UDP 3388 -> off" in said and "can't be counted" in said
    capsys.readouterr()
    assert install(quic=0).quic == 0 and not [a for a in macos.plist_arguments() if "quic" in a]
    said = capsys.readouterr().out
    assert said.index(previous.QUIC_UNCOUNTED) < said.index("== install-daemon.sh")


def test_macos_refuses_a_server_without_quic(mac):
    # a kit released without a new Mac build carries an older Mac server
    mac.help = "    /port:<number>\n"
    with pytest.raises(Stop) as stop:
        macos.plan("daemon", 3388, mac.server, listen=MESH, quic=-1)
    said = str(stop.value)
    assert "the macOS server in" in said and "Nothing was changed" in said and "through a gateway" in said
    assert not mac.plist.exists()
    for switches in ({}, {"quic": 0}):  # and without QUIC it installs as before
        assert macos.install("daemon", 3388, mac.server, listen=MESH, **switches).quic == 0


# --- the command line ------------------------------------------------------------------------------------


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_the_switches_reach_the_part_with_the_rights(monkeypatch, tmp_path, capsys, platform):
    """cmd_install passes them on, and the inner part installs with them and ends with the link."""
    inner, seen, ready = [], {}, [True]
    record = rec.Record(mode="service", port=3388, server_version="1", kit_release="k", bind="192.0.2.5", quic=3388,
                        path=tmp_path / "install.json")

    def do_install(mode, port, server, headless, who, **switches):
        seen.update(switches)
        return record

    p = SimpleNamespace(record_dir=lambda mode: tmp_path, needs_admin=lambda mode: True, install=do_install,
                        why_admin=lambda *a: ["", ""], connect_lines=lambda r: [],
                        link_after_install=lambda r, who: ([f"LINK for {who}"], ready[0]),
                        link=lambda r, who: ([f"for {who}"], 0))
    monkeypatch.setattr(cli.sys, "platform", platform)
    monkeypatch.setattr(cli, "plat", lambda: p)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: ("service", False, ""))
    monkeypatch.setattr(cli, "installing_user", lambda: "mia")
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "need_server", lambda: SimpleNamespace(path=tmp_path, version="1", kit_release="k"))
    monkeypatch.setattr(cli, "run_as_admin", lambda args, why: inner.extend(args) or code[0])
    code = [direct.LINK_SHOWN]
    records = [None, record]
    monkeypatch.setattr(cli.rec, "load", lambda folder: records.pop(0) if records else record)
    argv = ["install", "--bind", "192.0.2.5", "--enable-quic", "--web-origins", "https://a.example",
            "--web-host", "home.example.org"]
    assert cli.main(argv) == 0
    said = capsys.readouterr().out
    assert "RDP over QUIC on UDP 3388" in said and "from the first connect)" in said and "may be TCP" not in said
    assert said.splitlines()[-1] == "Next: open the ready link above in a browser."  # the very last line
    code[0], records[:] = 0, [None, record]  # no link was printed: no word of one
    assert cli.main(argv) == 0 and "ready link" not in capsys.readouterr().out
    code[0], records[:] = 3, [None, record]  # a failure stays one
    assert cli.main(argv) == 3
    capsys.readouterr()
    del inner[len(inner) // 3:]
    assert cli._do(cli._inner_parser().parse_args(inner[1:])) == direct.LINK_SHOWN
    ready[0] = False
    assert cli._do(cli._inner_parser().parse_args(inner[1:])) == 0
    assert (seen["quic"], seen["web_origins"], seen["web_host"]) == (-1, "https://a.example", "home.example.org")
    assert "LINK for mia" in capsys.readouterr().out
    monkeypatch.setattr(cli.rec, "find", lambda: [record])
    assert cli.main(["link"]) == 0 and "for mia" in capsys.readouterr().out
