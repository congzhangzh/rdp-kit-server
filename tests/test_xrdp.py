"""doctor's info line when xrdp runs: it can stay beside this server (README "Moving from xrdp")."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from rdp_kit_server.checks import INFO

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")


@pytest.fixture
def linux():
    from rdp_kit_server import linux
    return linux


@pytest.mark.parametrize("port, where", [
    ("3389", "port 3389"),
    ("tcp://:3390", "port 3390"),
    ("tcp://127.0.0.1:3391", "port 3391"),
    ("tcp6://[::1]:3392", "port 3392"),
    ("unix://./run/xrdp-ws/xrdp.socket", "unix://./run/xrdp-ws/xrdp.socket"),  # as on Debian 13 here
])
def test_where_xrdp_listens_from_its_globals(linux, port, where):
    ini = f"[Globals]\nini_version=1\n;port=1234\n   port={port}\n\n[Xorg]\nport=-1\n"
    assert linux.xrdp_listener(ini) == where


def test_xrdps_default_when_it_says_nothing(linux, monkeypatch, tmp_path):
    assert linux.xrdp_listener("[Xorg]\nport=-1\n") == "port 3389"
    monkeypatch.setattr(linux, "XRDP_INI", tmp_path / "missing.ini")
    assert linux.xrdp_listener() == "port 3389"


@pytest.fixture
def host(linux, monkeypatch, tmp_path):
    """systemctl is-active and ss answered from a table; xrdp.ini in tmp_path."""
    answers = {"units": "inactive\ninactive\n", "ss": ""}
    ini = tmp_path / "xrdp.ini"
    ini.write_text("[Globals]\nport=3389\n", encoding="utf-8")

    def run(cmd, check=True, timeout=120, quiet=False):
        if cmd[:2] == ["systemctl", "is-active"] and cmd[2:] == ["xrdp.service", "xrdp-sesman.service"]:
            return subprocess.CompletedProcess(cmd, 0, answers["units"], "")
        if cmd[0] == "ss":
            return subprocess.CompletedProcess(cmd, 0, answers["ss"], "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(linux, "run", run)
    monkeypatch.setattr(linux, "XRDP_INI", ini)
    return type("Host", (), {"answers": answers, "ini": ini})


TEXT = 'xrdp is running on port 3389; it can stay beside this server (see "Moving from xrdp")'


@pytest.mark.parametrize("units", ["active\nactive\n", "active\ninactive\n", "inactive\nactive\n"])
def test_xrdp_running_is_an_info_line(linux, host, units):
    host.answers["units"] = units
    check = linux._xrdp()
    assert (check.id, check.status, check.text, check.fix) == ("xrdp", INFO, TEXT, "")


def test_xrdp_on_a_socket_says_so(linux, host):
    host.answers["units"] = "active\nactive\n"
    host.ini.write_text("[Globals]\n   port=unix://./run/xrdp-ws/xrdp.socket\n", encoding="utf-8")
    assert linux._xrdp().text == ('xrdp is running on unix://./run/xrdp-ws/xrdp.socket; it can stay '
                                  'beside this server (see "Moving from xrdp")')


def test_xrdp_holding_3389_seen_with_root(linux, host):
    """Started by hand, no unit: ss -p names the owner of port 3389 (root sees every process)."""
    host.answers["ss"] = 'LISTEN 0 2 *:3389 *:* users:(("xrdp",pid=811,fd=11))\n'
    host.ini.write_text("[Globals]\nport=3390\n", encoding="utf-8")  # the port seen wins
    assert linux._xrdp().text == TEXT


@pytest.mark.parametrize("units, ss", [
    ("inactive\ninactive\n", ""),
    ("unknown\nunknown\n", ""),  # not installed
    ("inactive\ninactive\n", 'LISTEN 0 2 *:3389 *:* users:(("gnome-remote-de",pid=9,fd=3))\n'),
])
def test_no_xrdp_no_line(linux, host, units, ss):
    host.answers.update(units=units, ss=ss)
    assert linux._xrdp() is None


def test_doctor_has_the_line_and_the_readme_its_section(linux, host, monkeypatch, tmp_path):
    from rdp_kit_server import record as rec

    opt = tmp_path / "opt"
    (opt / "bin").mkdir(parents=True)
    monkeypatch.setattr(linux, "OPT", opt)
    monkeypatch.setattr(linux, "selinux_enabled", lambda: False)
    host.answers["units"] = "active\nactive\n"
    record = rec.new(tmp_path / "rec", mode="sesman", port=3388, server_version="1", kit_release="k")
    ids = [c.id for c in linux.doctor(record, None)]
    assert ids.index("xrdp") == ids.index("ssh") - 1
    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    for title in ("## Moving from xrdp\n", "## 从 xrdp 迁移\n", "## xrdp からの移行\n",
                  "## Passer de xrdp à notre serveur\n"):
        assert readme.count(title) == 1
