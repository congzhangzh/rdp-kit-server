"""Batch C1 (the release manager's go, 2026-12-01):
- C1, install takes over the kit's own install by hand, never one with a client connected; anything
  not the kit's is refused as before;
- C7, a pinning drop-in is moved aside only when a person says yes in a terminal; uninstall puts it back;
- C8, after an update of the session manager, each user's shadow server without a client is stopped,
  so it starts with the new settings."""

from __future__ import annotations

import os
import subprocess

import pytest
from test_udp import linux_only

from rdp_kit_server import record as rec
from rdp_kit_server import windows
from rdp_kit_server.util import Stop

# /proc/net/unix on a real host (2026-12-01) with one client on the user's shadow server: the
# listener (St 01, flag __SO_ACCEPTCON 00010000) and the accepted end (St 03) under its path
BUSY = """Num       RefCount Protocol Flags    Type St Inode Path
00000000ff7f6447: 00000003 00000000 00000000 0001 03 10072196 /run/user/1000/freerdp-sesman-shadow-gnome.sock
000000007a9756a1: 00000002 00000000 00010000 0001 01 10063821 /run/user/1000/freerdp-sesman-shadow-gnome.sock
00000000aaaaaaaa: 00000003 00000000 00000000 0001 03 10072195
"""
# the same server with no client: only its listener (the peer end above has no path either way)
IDLE = "\n".join(line for line in BUSY.splitlines() if " 03 10072196 " not in line) + "\n"
SOCK = "/run/user/1000/freerdp-sesman-shadow-gnome.sock"


@linux_only
def test_connected_ends_are_counted_not_the_listener(box):
    linux = box.linux
    assert linux.unix_connected(SOCK, BUSY) == 1
    assert linux.unix_connected(SOCK, IDLE) == 0
    assert linux.unix_connected("/run/user/1000/other.sock", BUSY) == 0


@linux_only
def test_only_idle_shadow_servers_are_stopped(box, monkeypatch, capsys):
    linux = box.linux
    import pwd  # Linux only (this module's Windows tests run everywhere)

    me = pwd.getpwuid(os.getuid())
    (box.tmp / "run-user" / str(me.pw_uid)).mkdir(parents=True)
    sock = box.tmp / "run-user" / str(me.pw_uid) / "freerdp-sesman-shadow-gnome.sock"
    sock.write_text("", encoding="utf-8")
    table = BUSY.replace(SOCK, str(sock))
    linux.stop_idle_shadows(table)
    assert not any("stop" in c for c in box.ran)
    assert (f"{me.pw_name}'s shadow server had a client: the update disconnected it for a moment (the session "
            f"stays); this server keeps its old settings until it starts again (after {me.pw_name} signs out).") \
        in capsys.readouterr().out
    linux.stop_idle_shadows(IDLE.replace(SOCK, str(sock)))
    assert box.ran[-1] == ["systemctl", "--user", f"--machine={me.pw_name}@.host", "stop",
                           "freerdp-sesman-shadow-gnome.service"]
    assert "had no client: stopped, it starts with the new settings at the next connection" in capsys.readouterr().out


@linux_only
def test_each_desktop_of_a_user_has_a_server_of_its_own(box, monkeypatch):
    """GNOME's has a client, Soul's has none, and one of the version before is idle: only the idle two are stopped."""
    linux = box.linux
    folder = box.tmp / "run-user" / str(os.getuid())
    folder.mkdir(parents=True)
    for end in ("-gnome", "-soul", ""):
        (folder / f"freerdp-sesman-shadow{end}.sock").write_text("", encoding="utf-8")
    monkeypatch.setattr(linux, "RELAYS_END", 0.0)
    linux.stop_idle_shadows(BUSY.replace(SOCK, str(folder / "freerdp-sesman-shadow-gnome.sock")))
    assert [c[-1] for c in box.ran if "stop" in c] == ["freerdp-sesman-shadow-soul.service",
                                                       "freerdp-sesman-shadow.service"]


@linux_only
@pytest.mark.parametrize("word, stops", [("soul", ["gnome"]), ("gnome", ["soul"]), ("plasma", ["soul"])])
def test_choosing_a_desktop_stops_the_server_of_the_other_one(box, monkeypatch, word, stops):
    """QUIC goes to one server at a time: GNOME's would go on answering after `desktop soul`."""
    linux = box.linux
    folder = box.tmp / "run-user" / str(os.getuid())
    folder.mkdir(parents=True)
    for end in ("gnome", "soul", "sway"):  # sway's file is a stopped one's
        (folder / f"freerdp-sesman-shadow-{end}.sock").write_text("", encoding="utf-8")
    monkeypatch.setattr(linux, "unix_listens", lambda path: "sway" not in path)
    assert linux.stop_other_shadows(word)
    assert [c for c in box.ran if "stop" in c] == [
        ["systemctl", "--user", "stop", f"freerdp-sesman-shadow-{end}.service"] for end in stops]


@linux_only
def test_the_wait_for_clients_is_one_for_all_users(box, monkeypatch, capsys):
    """Nobody can log in while it waits: two users with a client that stays cost 3 s, not 6."""
    linux = box.linux
    table = BUSY.splitlines()[:1]
    for uid in (0, 1):  # root and daemon, on every Linux
        sock = box.tmp / "run-user" / str(uid) / "freerdp-sesman-shadow-gnome.sock"
        sock.parent.mkdir(parents=True)
        sock.write_text("", encoding="utf-8")
        table += BUSY.replace(SOCK, str(sock)).splitlines()[1:3]
    monkeypatch.setattr(linux, "PROC_NET_UNIX", box.tmp / "unix")
    linux.PROC_NET_UNIX.write_text("\n".join(table) + "\n", encoding="utf-8")
    clock = [100.0]
    monkeypatch.setattr(linux.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(linux.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    linux.stop_idle_shadows()
    assert clock[0] == 103.0 and not any("stop" in c for c in box.ran)
    assert capsys.readouterr().out.count("shadow server had a client") == 2


# --- C7 -------------------------------------------------------------------------------------

PIN = "[Service]\nExecStart=\nExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman -- /gfx-av1\n"


def _pin(box):
    """PIN, naming the test's own server folder: a drop-in that starts a program that is there (must-fix A
    refuses one that isn't, and this host's real /opt/freerdp-host must never decide a test)."""
    folder = box.tmp / "units" / f"{box.linux.SESMAN}.d"
    folder.mkdir(parents=True)
    (folder / "hevc.conf").write_text(_text(box), encoding="utf-8")
    return folder / "hevc.conf"


def _text(box) -> str:
    return PIN.replace("/opt/freerdp-host", str(box.linux.OPT))


@linux_only
def test_a_pinning_dropin_moves_aside_on_yes_and_comes_back_at_uninstall(box, monkeypatch, capsys):
    linux = box.linux
    pin = _pin(box)
    monkeypatch.setattr(linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "")  # Enter: yes
    record = linux.install("sesman", None, box.server)
    aside = pin.with_name("hevc.conf.disabled-by-rdp-kit-server")
    assert not pin.exists() and aside.read_text(encoding="utf-8") == _text(box)
    assert {"kind": "dropin-moved", "path": str(pin), "aside": str(aside)} in record.items
    assert f"== moved aside {pin} (uninstall puts it back)" in capsys.readouterr().out
    linux.undo(next(i for i in record.items if i["kind"] == "dropin-moved"), record, False)
    assert pin.read_text(encoding="utf-8") == _text(box) and not aside.exists()


@linux_only
def test_no_or_no_terminal_leaves_it_and_gives_the_hint(box, monkeypatch, capsys):
    linux = box.linux
    pin = _pin(box)
    monkeypatch.setattr(linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    record = linux.install("sesman", None, box.server)
    assert pin.exists() and not any(i["kind"] == "dropin-moved" for i in record.items)
    assert f"!! {pin} sets ExecStart= itself" in capsys.readouterr().out
    monkeypatch.setattr(linux, "asks", lambda: False)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("never asked without a terminal"))
    linux.install("sesman", None, box.server)
    assert pin.exists()


@linux_only
def test_a_taken_aside_name_gets_a_stamp(box, monkeypatch):
    linux = box.linux
    pin = _pin(box)
    pin.with_name("hevc.conf.disabled-by-rdp-kit-server").write_text("an earlier one\n", encoding="utf-8")
    monkeypatch.setattr(linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    linux.install("sesman", None, box.server)
    assert pin.with_name("hevc.conf.disabled-by-rdp-kit-server").read_text(encoding="utf-8") == "an earlier one\n"
    assert len(list(pin.parent.glob("hevc.conf.disabled-by-rdp-kit-server-*"))) == 1


# --- C1, Linux -------------------------------------------------------------------------------


def _hand(box, mode="sesman", manifest="FreeRDP's shadow server for Linux 20261125.1\n"):
    linux = box.linux
    opt = linux.OPT if mode == "sesman" else linux.user_opt()
    (opt / "bin").mkdir(parents=True)
    (opt / "MANIFEST").write_text(manifest, encoding="utf-8")
    units = box.tmp / "units" if mode == "sesman" else linux.user_units()
    units.mkdir(parents=True, exist_ok=True)
    unit = units / (linux.SESMAN if mode == "sesman" else linux.USER_UNIT)
    unit.write_text("[Service]\nExecStart=/opt/freerdp-host/bin/freerdp-shadow-sesman --bind 127.0.0.1 --port 3388 "
                    "--shadow /opt/freerdp-host/bin/freerdp-shadow-cli -- /gfx-av1\n", encoding="utf-8")
    return opt, unit


def _ss(box, monkeypatch, connected: bool):
    real = box.linux.run

    def run(cmd, check=True, timeout=120, quiet=False):
        if cmd[0] == "ss":
            out = "ESTAB 0 0 127.0.0.1:3388 127.0.0.1:43484\n" if connected else ""
            return subprocess.CompletedProcess(cmd, 0, out, "")
        return real(cmd, check=check, timeout=timeout, quiet=quiet)

    monkeypatch.setattr(box.linux, "run", run)


@linux_only
def test_the_kits_hand_install_is_replaced_renamed_aside(box, monkeypatch, capsys):
    linux = box.linux
    opt, unit = _hand(box)
    _ss(box, monkeypatch, connected=False)
    record = linux.install("sesman", None, box.server)
    assert ["systemctl", "disable", "--now", linux.SESMAN] in box.ran
    kept = sorted(p.name for p in opt.parent.glob("freerdp-host.replaced-*"))
    assert len(kept) == 1 and (opt.parent / kept[0] / "MANIFEST").exists()
    assert len(list(unit.parent.glob(f"{linux.SESMAN}.replaced-*"))) == 1
    assert "== replaced the kit's own install by hand (kept, renamed:" in capsys.readouterr().out
    assert (opt / "MANIFEST").read_text(encoding="utf-8").startswith("FreeRDP's shadow server for Linux 20261130.6")
    assert not any("replaced" in str(i) for i in record.items)  # uninstall doesn't bring it back


@linux_only
def test_never_with_a_client_connected(box, monkeypatch):
    linux = box.linux
    opt, unit = _hand(box)
    _ss(box, monkeypatch, connected=True)
    with pytest.raises(Stop, match="has a client connected on port 3388: disconnect, then run install again"):
        linux.install("sesman", None, box.server)
    assert opt.exists() and unit.exists() and not any("disable" in c for c in box.ran)


@linux_only
def test_not_the_kits_is_refused_as_before(box, monkeypatch):
    linux = box.linux
    opt, unit = _hand(box, manifest="something else\n")
    with pytest.raises(Stop, match="did not install it, and it isn't the kit's own server. Remove that one first"):
        linux.install("sesman", None, box.server)
    assert opt.exists() and unit.exists() and box.ran == []


# --- C1, Windows ----------------------------------------------------------------------------

QC = r"""SERVICE_NAME: FreeRDPShadow
        BINARY_PATH_NAME   : "C:\kit\freerdp-shadow-service.exe" run -- /bind-address:127.0.0.1 /port:3390
"""


def test_windows_netstat_parse():
    assert windows.established_on(3390, "  TCP    127.0.0.1:3390   127.0.0.1:50000   ESTABLISHED\n")
    assert not windows.established_on(3390, "  TCP    127.0.0.1:3390   0.0.0.0:0   LISTENING\n")
    assert not windows.established_on(3390, "  TCP    127.0.0.1:50000   127.0.0.1:3390   ESTABLISHED\n")


def test_windows_takes_over_only_the_kits_service_with_no_client(monkeypatch, capsys):
    state = {"exists": True, "netstat": "", "ran": []}

    def run(cmd, check=True, quiet=False, timeout=120):
        state["ran"].append(cmd)
        if cmd[:2] == ["sc.exe", "query"]:
            return subprocess.CompletedProcess(cmd, 0 if state["exists"] else 1, "", "")
        if cmd[0] == "netstat":
            return subprocess.CompletedProcess(cmd, 0, state["netstat"], "")
        if cmd[1:] == ["uninstall"]:
            state["exists"] = False
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(windows, "run", run)
    monkeypatch.setattr(windows, "listens", lambda port, host="127.0.0.1": False)
    monkeypatch.setattr(windows.Path, "exists", lambda self: str(self).endswith("freerdp-shadow-service.exe"))
    state["netstat"] = "  TCP    127.0.0.1:3390   127.0.0.1:50000   ESTABLISHED\n"
    with pytest.raises(Stop, match="has a client connected on port 3390"):
        windows.take_over_service(QC)
    assert not any(c[1:] == ["uninstall"] for c in state["ran"])
    state["netstat"] = ""
    windows.take_over_service(QC)
    assert [r"C:\kit\freerdp-shadow-service.exe", "uninstall"] in state["ran"]
    assert "== replaced the kit's own FreeRDPShadow, installed here by hand" in capsys.readouterr().out
    with pytest.raises(Stop, match="already installed, but not by rdp-kit-server"):
        windows.take_over_service(QC.replace("freerdp-shadow-service.exe", "notepad.exe"))


def test_the_record_keeps_nothing_of_a_hand_install(tmp_path):
    assert rec.new(tmp_path, mode="service", port=3388, server_version="1", kit_release="k").items == []
