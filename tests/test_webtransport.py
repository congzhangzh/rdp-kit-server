"""WebTransport for the web client (webtransport.py): it follows --enable-quic on the same UDP port, no
switch of its own; --web-origins names the pages (the web client's own by default), checked; kept by an
update; never given to a server without /quic-web; behind the session manager the shadow servers are
told the port browsers reach; doctor says the pages and how long the certificates last."""

from __future__ import annotations

import json
import os
import re
import sys

import pytest
from test_certpair import cert_files, put  # noqa: F401  (cert_files: a fixture)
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
    assert line.endswith(f" /quic-web:{wt.DEFAULT_ORIGINS} /quic-web-port:3388 /quic-web-host:192.0.2.5")


# --- the address browsers reach (the product owner, 2026-12-06): the page keeps no address through a loopback
# gateway (an SSH tunnel), so the kit names one: a --bind address others reach, or --web-host for a NAT/forward


def test_web_host_is_checked():
    assert wt.parse_host("RDP.example.org") == "rdp.example.org"
    assert wt.parse_host("192.0.2.5") == "192.0.2.5"
    assert wt.parse_host("2001:db8::1") == wt.parse_host("[2001:DB8::1]") == "[2001:db8::1]"
    assert wt.parse_host(" Auto ") == wt.AUTO
    for bad in ("", "a b", "x;rm", "-x", "a" * 64, "rdp.example:3388", "https://rdp.example"):
        with pytest.raises(Stop, match="--web-host"):
            wt.parse_host(bad)
    for argv, want in (([], None), (["--web-host", "rdp.example"], "rdp.example")):
        assert cli.parser().parse_args(["install", *argv]).web_host == want
        assert cli._inner_parser().parse_args(["install", "--mode", "user-unit", *argv]).web_host == want


def test_the_bind_address_others_reach_is_named():
    assert wt.bind_host(("127.0.0.1", "192.0.2.5")) == "192.0.2.5"
    assert wt.bind_host(("::1", "2001:db8::5")) == "[2001:db8::5]"
    assert wt.bind_host(("127.0.0.1",)) == "" and wt.bind_host(("0.0.0.0",)) == "" and wt.bind_host(("::",)) == ""
    # first install: the bind; asked: the name; auto: the bind again
    assert wt.chosen_host(None, None, (), ("127.0.0.1", "192.0.2.5")) == "192.0.2.5"
    assert wt.chosen_host("jp.example", None, (), ("127.0.0.1", "192.0.2.5")) == "jp.example"
    named = wt.with_web(qc.with_quic(USER_UNIT, 3388), 3388, "https://a.example", "jp.example")
    assert wt.chosen_host("auto", named, ("192.0.2.5",), ("192.0.2.5",)) == "192.0.2.5"
    # an update keeps a name asked for, and follows the binds for one it made itself
    assert wt.chosen_host(None, named, ("192.0.2.5",), ("192.0.2.9",)) == "jp.example"
    made = wt.with_web(qc.with_quic(USER_UNIT, 3388), 3388, "https://a.example", "192.0.2.5")
    assert wt.chosen_host(None, made, ("192.0.2.5",), ("192.0.2.9",)) == "192.0.2.9"
    assert wt.chosen_host(None, made, ("192.0.2.5",), ("127.0.0.1",)) == ""


def test_the_units_name_the_host_once():
    user = wt.with_web(qc.with_quic(USER_UNIT, 3388), 3388, "https://a.example", "192.0.2.5")
    assert exec_line(user).endswith(" /quic-web:https://a.example /quic-web-host:192.0.2.5")
    assert wt.host_of(user) == "192.0.2.5" and wt.host_of(USER_UNIT) == "" and wt.host_of(None) == ""
    again = wt.with_web(user, 3388, "https://a.example", "[2001:db8::5]")
    assert exec_line(again).count("/quic-web-host:") == 1 and wt.host_of(again) == "[2001:db8::5]"
    assert "quic-web-host" not in wt.with_web(user, 3388, "https://a.example", "")
    sesman = wt.with_web(SESMAN_UNIT, 3388, "https://a.example", "192.0.2.5")
    assert exec_line(sesman).partition(" -- ")[2] == \
        "/gfx-av1 /gfx-av2 /quic-web:https://a.example /quic-web-port:3388 /quic-web-host:192.0.2.5"


def test_doctor_names_where_browsers_reach():
    assert "browsers reach 192.0.2.5:3388" in wt.doctor_checks(3388, "https://a.example", [], host="192.0.2.5")[0].text
    assert "--web-host names one" in wt.doctor_checks(3388, "https://a.example", [])[0].text


@linux_only
def test_install_names_the_mesh_address_and_keeps_an_asked_name(box, monkeypatch):
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    monkeypatch.setattr(linux, "shadow_has_web", lambda path: True)
    linux.install("user-unit", None, box.server, listen=lis.Listen("127.0.0.1,192.0.2.5"), quic=qc.ONE_PORT)
    assert wt.host_of(box.unit.read_text(encoding="utf-8")) == "192.0.2.5"
    linux.install("user-unit", None, box.server, listen=None, quic=qc.ONE_PORT, web_host="jp.example")
    assert wt.host_of(box.unit.read_text(encoding="utf-8")) == "jp.example"
    linux.install("user-unit", None, box.server, listen=None)  # an update keeps it
    assert wt.host_of(box.unit.read_text(encoding="utf-8")) == "jp.example"
    linux.install("user-unit", None, box.server, listen=None, web_host=wt.AUTO)
    assert wt.host_of(box.unit.read_text(encoding="utf-8")) == "192.0.2.5"
    linux.install("user-unit", None, box.server, listen=lis.Listen("127.0.0.1"))  # tunnel only: none
    assert wt.host_of(box.unit.read_text(encoding="utf-8")) == ""
    with pytest.raises(Stop, match="--web-host: WebTransport rides on QUIC"):
        linux.install("user-unit", None, box.server, listen=None, quic=0, web_host="jp.example")


# --- each user's certificates: kept by update, taken by the session manager's full uninstall (the product owner,
# 2026-12-06): only what the server made, never through a link, each path said


def _server_store(config, n=31, crt=True):
    store = config / "freerdp" / "shadow" / "webtransport"
    store.mkdir(parents=True)
    hashes = [f"{x:064x}" for x in range(n)]
    (store / "hashes.json").write_text(json.dumps({"version": 1, "validUntil": 1_900_000_000,
                                                   "hashes": [{"sha256": h} for h in hashes]}), encoding="utf-8")
    for x in range(n):
        (store / f"wt-{1_796_582_115 + x * 1_036_800}.pem").write_text("key+cert", encoding="utf-8")
    (store / ".hashes.json.4242.tmp").write_text("half", encoding="utf-8")  # a write cut short
    if crt:
        for name in ("shadow.crt", "shadow.key", "encode-floor.txt"):
            (store.parent / name).write_text("x", encoding="utf-8")
    return store


@linux_only
def test_an_update_keeps_the_31_hashes(box, monkeypatch, cert_files):  # noqa: F811
    linux = box.linux
    monkeypatch.setattr(linux, "server_has_quic", lambda path, sesman: True)
    monkeypatch.setattr(linux, "shadow_has_web", lambda path: True)
    monkeypatch.setattr(linux, "sweep_user_stores", lambda dirs: pytest.fail("install and update never sweep"))
    linux.install("user-unit", None, box.server, listen=lis.Listen("192.0.2.5"), quic=qc.ONE_PORT)
    store = _server_store(box.tmp / "home" / ".config", crt=False)  # the server's first start writes its store
    put(cert_files, store.parent, "rsa.crt", "rsa.key")  # and its certificate and key: an update looks at the pair
    (store.parent / "encode-floor.txt").write_text("x", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in store.iterdir()}
    linux.install("user-unit", None, box.server, listen=None)  # an update
    linux.install("user-unit", None, box.server, listen=None, web_host="jp.example")  # and one that changes the unit
    assert {p.name: p.read_bytes() for p in store.iterdir()} == before
    assert len(json.loads((store / "hashes.json").read_text(encoding="utf-8"))["hashes"]) == 31


@linux_only
def test_the_session_managers_uninstall_sweeps_each_users_store_and_nothing_else(tmp_path):
    from rdp_kit_server import linux

    alice, bob, carol, dave = (tmp_path / u / ".config" for u in ("alice", "bob", "carol", "dave"))
    a = _server_store(alice)
    (a / "notes.txt").write_text("mine", encoding="utf-8")  # her own, in the store
    (a.parent / "shadow.conf").write_text("FREERDP_SHADOW_USB=on\n", encoding="utf-8")  # her own
    (alice / "freerdp" / "client.rdp").write_text("mine", encoding="utf-8")  # her own, beside
    _server_store(bob)
    # carol links her store to a folder that is not hers to empty: nothing behind the link is touched
    victim = tmp_path / "victim"
    _server_store(victim, n=2)
    (carol / "freerdp" / "shadow").mkdir(parents=True)
    (carol / "freerdp" / "shadow" / "webtransport").symlink_to(victim / "freerdp" / "shadow" / "webtransport")
    (dave / "freerdp" / "shadow" / "webtransport").mkdir(parents=True)  # no hashes.json: not a server's store
    (dave / "freerdp" / "shadow" / "webtransport" / "wt-1.pem").write_text("?", encoding="utf-8")

    said = linux.sweep_user_stores([alice, bob, carol, dave, tmp_path / "nobody" / ".config"])

    assert sorted(p.name for p in a.iterdir()) == ["notes.txt"]
    assert sorted(p.name for p in a.parent.iterdir()) == ["shadow.conf", "webtransport"]
    assert (alice / "freerdp" / "client.rdp").read_text(encoding="utf-8") == "mine"
    assert not (bob / "freerdp").exists() and bob.is_dir()  # up to freerdp/, never .config
    assert len(list((victim / "freerdp" / "shadow" / "webtransport").iterdir())) == 4  # 2 pem, hashes.json, .tmp
    assert (victim / "freerdp" / "shadow" / "shadow.crt").exists()
    assert (dave / "freerdp" / "shadow" / "webtransport" / "wt-1.pem").exists()
    assert said == [
        f"   kept {a}: notes.txt (not the server's); its certificates removed",
        f"== removed {a.parent / 'shadow.crt'} (made by the server)",
        f"== removed {a.parent / 'shadow.key'} (made by the server)",
        f"== removed {a.parent / 'encode-floor.txt'} (made by the server)",
        f"== removed {bob / 'freerdp' / 'shadow' / 'webtransport'} (33 files: the server's WebTransport certificates)",
        f"== removed {bob / 'freerdp' / 'shadow' / 'shadow.crt'} (made by the server)",
        f"== removed {bob / 'freerdp' / 'shadow' / 'shadow.key'} (made by the server)",
        f"== removed {bob / 'freerdp' / 'shadow' / 'encode-floor.txt'} (made by the server)",
        f"== removed {bob / 'freerdp' / 'shadow'} (empty)",
        f"== removed {bob / 'freerdp'} (empty)",
    ]


@linux_only
def test_only_the_session_managers_uninstall_sweeps(monkeypatch, tmp_path):
    from rdp_kit_server import linux

    seen = []
    monkeypatch.setattr(linux, "web_config_dirs", lambda sesman: [tmp_path / "x"] if sesman else [])
    monkeypatch.setattr(linux, "sweep_user_stores", lambda dirs: seen.append(dirs) or ["== removed x"])
    assert linux.sweep_stores(type("R", (), {"mode": "user-unit"})()) == [] and seen == []
    assert linux.sweep_stores(type("R", (), {"mode": "sesman"})()) == ["== removed x"]
    assert seen == [[tmp_path / "x"]]


def test_uninstall_sweeps_once_after_every_item_and_never_after_a_failure(tmp_path, monkeypatch, capsys):
    """cli's uninstall (the _do step, as root): the sweep comes once, after every item is undone; an item that fails
    keeps the record and no user's store is touched."""
    import types

    from rdp_kit_server import record as rec

    calls: list[str] = []

    def fake_platform(fail: str | None):
        def undo(item, record, end_sessions):
            calls.append(f"undo {item['path']}")
            if item["path"] == fail:
                raise OSError("busy")

        def sweep(record):
            calls.append(f"sweep {record.mode}")
            return ["== removed /home/alice/.config/freerdp/shadow/webtransport (33 files)"]

        return types.SimpleNamespace(record_dir=lambda mode: tmp_path / "system", undo=undo, sweep_stores=sweep)

    for fail in (None, "/opt/b"):
        r = rec.new(tmp_path / "system", mode="sesman", port=3388, server_version="1", kit_release="k")
        r.save()
        r.add("dir", path="/opt/a")
        r.add("dir", path="/opt/b")
        calls.clear()
        monkeypatch.setattr(cli, "plat", lambda fail=fail: fake_platform(fail))
        rc = cli._do(cli._inner_parser().parse_args(["uninstall", "--mode", "sesman"]))
        out = capsys.readouterr().out
        if fail is None:
            assert rc == 0 and calls == ["undo /opt/b", "undo /opt/a", "sweep sesman"]
            assert "== removed /home/alice/.config/freerdp/shadow/webtransport (33 files)" in out
            assert rec.load(tmp_path / "system") is None
        else:
            assert rc == 1 and calls == ["undo /opt/b", "undo /opt/a"]  # no sweep
            assert rec.load(tmp_path / "system").items == [{"kind": "dir", "path": "/opt/b"}]
            rec.remove(rec.load(tmp_path / "system"))


# --- link: what a FreeRDP Web page on another computer needs (Boss Cong, 2026-12-07) ------------------------

# a throwaway self-signed certificate (no key here): its DER's SHA-256 is computed by the test itself
CERT_DER = bytes(range(256)) * 3


def _pem(der: bytes) -> str:
    import base64

    b = base64.b64encode(der).decode()
    return "-----BEGIN CERTIFICATE-----\n" + "\n".join(b[i:i + 64] for i in range(0, len(b), 64)) + \
        "\n-----END CERTIFICATE-----\n"


def _link_store(tmp_path, hashes):
    shadow = tmp_path / "shadow"
    (shadow / "webtransport").mkdir(parents=True)
    (shadow / "webtransport" / "hashes.json").write_text(json.dumps(
        {"version": 1, "validUntil": max(h["notAfter"] for h in hashes) if hashes else 0, "hashes": hashes}),
        encoding="utf-8")
    (shadow / "shadow.crt").write_text(_pem(CERT_DER), encoding="utf-8")
    return shadow


def test_tls_sha256_is_the_ders():
    import hashlib

    assert wt.tls_sha256("junk\n" + _pem(CERT_DER) + "-----BEGIN PRIVATE KEY-----\nx\n") == \
        hashlib.sha256(CERT_DER).hexdigest()
    assert wt.tls_sha256("no certificate here") is None


def test_live_hashes_drop_the_ended_ones():
    hs = [{"sha256": "a" * 64, "notBefore": 0, "notAfter": 100}, {"sha256": "B" * 64, "notBefore": 90, "notAfter": 200},
          {"sha256": "not-a-hash", "notAfter": 300}, {"sha256": "c" * 64, "notBefore": 190, "notAfter": 300}]
    assert wt.live_hashes({"hashes": hs}, now=150) == (["b" * 64, "c" * 64], 300)


def test_link_has_each_part_under_its_title_and_the_ready_link(tmp_path):
    import hashlib
    import urllib.parse

    hs = [{"sha256": f"{i:x}" * 64, "notBefore": 0, "notAfter": 1000 + i} for i in range(1, 4)]
    shadow = _link_store(tmp_path, hs)
    lines, code = wt.link_lines("192.0.2.7", 3388, shadow / "webtransport" / "hashes.json", shadow / "shadow.crt",
                                user="ann b", now=500)
    assert code == 0
    text = "\n".join(lines)
    pin = hashlib.sha256(CERT_DER).hexdigest()
    for title, value in (("WebTransport address:", "192.0.2.7:3388"),
                         ("WebTransport certificate SHA-256 (3,", ",".join(h["sha256"] for h in hs)),
                         ("RDP server certificate SHA-256 (TLS;", pin)):
        i = next(n for n, line in enumerate(lines) if line.startswith(title))
        assert lines[i + 1] == "  " + value, title
    url = lines[-1].strip()
    assert url.startswith(wt.PAGE + "#wt=192.0.2.7:3388&hashes=")
    q = dict(urllib.parse.parse_qsl(url.split("#", 1)[1]))  # as the page's URLSearchParams reads it
    assert q == {"wt": "192.0.2.7:3388", "hashes": ",".join(h["sha256"] for h in hs), "pin": pin, "user": "ann b"}
    assert "secret" in text and "PRIVATE" not in text


def test_link_without_webtransport_says_why_and_gives_no_link(tmp_path):
    shadow = _link_store(tmp_path, [{"sha256": "a" * 64, "notBefore": 0, "notAfter": 1000}])
    lines, code = wt.link_lines("192.0.2.7", 0, shadow / "webtransport" / "hashes.json", shadow / "shadow.crt",
                                now=500)
    assert code == 1
    assert any("--enable-quic" in line for line in lines)
    assert lines[-2].startswith("No link yet. QUIC is off") and lines[-1].endswith("--enable-quic")
    lines, code = wt.link_lines("", 3388, shadow / "webtransport" / "hashes.json", shadow / "shadow.crt", now=500)
    assert code == 1 and any("--web-host" in line for line in lines)


def test_link_with_no_certificates_yet(tmp_path):
    lines, code = wt.link_lines("[2001:db8::7]", 3388, tmp_path / "none.json", tmp_path / "none.crt", now=500)
    assert code == 1
    text = "\n".join(lines)
    assert lines[-2:] == [f"No link yet. {wt.NOT_YET}", "  uvx rdp-kit-server doctor"] and "none" not in text


@linux_only
def test_link_command_reads_the_unit_and_this_users_folder(tmp_path, monkeypatch, capsys):
    from rdp_kit_server import linux
    from rdp_kit_server import record as rec

    shadow = _link_store(tmp_path / "freerdp", [{"sha256": "d" * 64, "notBefore": 0, "notAfter": 4102444800}])
    monkeypatch.setattr(linux, "web_config_dirs", lambda sesman: [tmp_path])
    units = tmp_path / "units"
    units.mkdir()
    from rdp_kit_server import quic as qc_

    text = wt.with_web(qc_.with_quic(USER_UNIT, 3388), 3388, wt.DEFAULT_ORIGINS, "192.0.2.9")
    (units / linux.USER_UNIT).write_text(text, encoding="utf-8")
    monkeypatch.setattr(linux, "user_units", lambda: units)
    record = rec.Record(mode="user-unit", port=3388, server_version="20261207.1", kit_release="20261207.1")
    lines, code = linux.link(record, "ann")
    assert shadow.exists()
    assert "  192.0.2.9:3388" in lines and code == 0, lines


@linux_only
def test_an_uninstall_in_a_test_never_sees_the_real_users(monkeypatch):
    """The hole of 2026-12-12: web_config_dirs(True) listed the real users' homes from /etc/passwd. Under the
    tests' fixtures it lists only the test's own config folder, so a sesman uninstall sweeps nothing real."""
    from pathlib import Path

    from conftest import REAL_CONFIG

    from rdp_kit_server import linux

    dirs = linux.web_config_dirs(True)
    assert dirs == [Path(os.environ["XDG_CONFIG_HOME"])]
    assert all(REAL_CONFIG not in (d, *d.parents) for d in dirs)
