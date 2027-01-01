"""The safe update (the release manager and the product owner, 2026-12-02; Boss Cong: "I can't install the
latest server, I worry you will break it"):
- install --dry-run prints what install would do, from the same plan() install runs, and changes nothing;
- every update keeps the version before it (the server folder renamed to .previous, its unit and its
  record byte for byte in previous/), and `rollback` swaps them: rollback again goes forward;
- rollback refuses, changing nothing, when nothing whole is kept; what the update took away comes back
  with install's own functions (the firewall rule, a group member, a drop-in moved aside, the camera)."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_udp import linux_only

from rdp_kit_server import bundle, cli, previous
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server
from rdp_kit_server.util import Stop

MESH = lis.Listen("192.0.2.5")


def snapshot(root: Path) -> dict[str, str]:
    """Every file and folder under root, with its bytes' digest and its mode: "nothing changed" means
    this is equal before and after."""
    out = {}
    for here, dirs, files in os.walk(root):
        for name in dirs:
            path = Path(here) / name
            out[str(path)] = f"dir {path.stat().st_mode:o}"
        for name in files:
            path = Path(here) / name
            if path.is_symlink():
                out[str(path)] = f"link {os.readlink(path)}"
            else:
                out[str(path)] = f"{hashlib.sha256(path.read_bytes()).hexdigest()} {path.stat().st_mode:o}"
    return out


def newer(box, version: str = "20261202.9", kit: str = "20261202.4") -> Server:
    """A second bundle: another MANIFEST, one program changed, one new."""
    path = box.tmp / f"bundle-{version}"
    shutil.copytree(box.server.path, path)
    (path / "MANIFEST").write_text(f"FreeRDP's shadow server for Linux {version}\n", encoding="utf-8")
    (path / "bin" / "freerdp-shadow-cli").write_text(f"cli {version}\n", encoding="utf-8")
    (path / "bin" / "freerdp-shadow-new").write_text("new\n", encoding="utf-8")
    return Server(path, version, kit, "a")


def old_bundle(box) -> Server:
    (box.server.path / "bin" / "freerdp-shadow-cli").write_text("cli old\n", encoding="utf-8")
    return box.server


def mutating(cmd: list[str]) -> bool:
    """A command that changes the computer (the dry run never runs one)."""
    return cmd[:1] != ["ss"] and not (cmd[:2] == ["systemctl", "--user"] and cmd[2:3] == ["is-active"])


# --- install --dry-run -----------------------------------------------------------------------


@linux_only
@pytest.mark.parametrize("mode", ["user-unit", "sesman"])
def test_a_dry_run_changes_nothing_and_says_what_an_update_would(box, mode):
    linux = box.linux
    linux.install(mode, None, old_bundle(box), listen=None)
    new = newer(box)
    before = snapshot(box.tmp)
    box.ran.clear()
    plan = linux.plan(mode, None, new, listen=MESH, udp=True, video={"av1": False})
    text = "\n".join(linux.describe(plan))
    assert snapshot(box.tmp) == before
    assert not [c for c in box.ran if mutating(c)]
    assert text.startswith(previous.DRY_FIRST) and text.endswith(previous.DRY_LAST)
    for n, heading in enumerate(["Server: FreeRDP 20261130.6 (kit k7) → 20261202.9 (kit 20261202.4)",
                                 "The service's settings (its command line)", "Setting files beside the service",
                                 "Your saved choices", "Other changes (groups, camera, firewall)",
                                 "Connected clients and sessions", "The way back"], 1):
        assert f"\n{n}. {heading}" in "\n" + text
    assert "2 files change, 1 new, 0 gone" in text and "changes: bin/freerdp-shadow-cli" in text
    assert "new: bin/freerdp-shadow-new" in text
    assert "The version you have now is kept: `" in text and "rollback` brings it back." in text
    assert "/gfx-av1:off" in text and ("+ExecStart=" in text)
    assert "listening on: 127.0.0.1:3388 -> 192.0.2.5:3388" in text and "UDP: off -> on" in text
    depth = "(8-bit, or 10-bit when the app asks for it by name)"
    assert (f"video: HEVC up to 4:4:4, 10-bit; AV1 up to 4:4:4 {depth}; AV2 up to 4:4:4 {depth} -> "
            f"HEVC up to 4:4:4, 10-bit; AV1 off; AV2 up to 4:4:4 {depth}") in text
    assert previous.UNTOUCHED in text and previous.DRY_NOW in text
    assert "would bring back FreeRDP 20261130.6 (kit k7), as it is now." in text


@linux_only
def test_a_dry_run_of_a_refused_install_says_install_s_own_reason(box, monkeypatch, capsys):
    linux = box.linux
    linux.install("user-unit", None, box.server, listen=None)
    box.has_udp[0] = False
    with pytest.raises(Stop, match="this host build has no UDP"):
        linux.plan("user-unit", None, box.server, listen=None, udp=True)
    # through the command: exit 2, the product owner's first words, no administrator rights asked
    monkeypatch.setattr(cli, "plat", lambda: linux)
    monkeypatch.setattr(cli, "need_server", lambda: box.server)
    monkeypatch.setattr(cli, "run_as_admin", lambda *a: pytest.fail("a dry run asks for no rights"))
    before = snapshot(box.tmp)
    assert cli.main(["install", "--mode", "user-unit", "--enable-udp", "--dry-run"]) == 2
    out = capsys.readouterr().out
    assert previous.DRY_REFUSED + "this host build has no UDP" in out
    assert snapshot(box.tmp) == before


@linux_only
def test_the_dry_run_command_never_asks_for_rights_or_runs_a_step(box, monkeypatch, capsys):
    linux = box.linux
    monkeypatch.setattr(cli, "plat", lambda: linux)
    monkeypatch.setattr(cli, "need_server", lambda: box.server)
    monkeypatch.setattr(cli, "run_as_admin", lambda *a: pytest.fail("a dry run asks for no rights"))
    monkeypatch.setattr(cli, "_do", lambda *a: pytest.fail("a dry run runs no step"))
    before = snapshot(box.tmp)
    assert cli.main(["install", "--mode", "user-unit", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "1. Server: FreeRDP 20261130.6 (kit k7), new here" in out
    assert "a first install: `" in out
    assert snapshot(box.tmp) == before


# --- the version kept at an update --------------------------------------------------------------


@linux_only
def test_an_update_keeps_the_version_before_it_byte_for_byte(box):
    linux = box.linux
    linux.install("sesman", None, old_bundle(box), listen=None)
    assert linux.kept_check(rec.load(box.tmp / "system")) is None  # a first install keeps nothing
    record_bytes = (box.tmp / "system" / "install.json").read_bytes()
    unit_bytes = box.sesman_unit.read_bytes()
    linux.install("sesman", None, newer(box), listen=None, video={"hevc": False})
    kept = linux.OPT.with_name("freerdp-host.previous")
    assert bundle.manifest_version(kept) == "20261130.6" and (kept / rec.MARKER).exists()
    assert (kept / "bin" / "freerdp-shadow-cli").read_text(encoding="utf-8") == "cli old\n"
    assert bundle.manifest_version(linux.OPT) == "20261202.9"
    folder = box.tmp / "system" / "previous"
    assert (folder / "install.json").read_bytes() == record_bytes
    assert (folder / linux.SESMAN).read_bytes() == unit_bytes
    assert "/gfx-hevc:off" in box.sesman_unit.read_text(encoding="utf-8")
    check = linux.kept_check(rec.load(box.tmp / "system"))
    assert check and check.text.startswith("The way back: FreeRDP 20261130.6 (kit k7), kept since ")


@linux_only
def test_rollback_brings_the_kept_version_back_and_again_goes_forward(box, capsys):
    linux = box.linux
    linux.install("user-unit", None, old_bundle(box), listen=None)
    old_record = (box.tmp / "user" / "install.json").read_bytes()
    old_unit = box.unit.read_bytes()
    linux.install("user-unit", None, newer(box), listen=MESH, video={"av2": False})
    new_record = (box.tmp / "user" / "install.json").read_bytes()
    new_unit = box.unit.read_bytes()
    capsys.readouterr()

    # its dry run changes nothing
    before = snapshot(box.tmp)
    text = "\n".join(linux.describe_back(linux.back_plan("user-unit")))
    assert snapshot(box.tmp) == before
    assert text.startswith(previous.BACK_FIRST)
    assert "1. Server: FreeRDP 20261202.9 (kit 20261202.4) → 20261130.6 (kit k7)" in text
    assert "is kept: `" in text and "rollback` again brings it back." in text

    record = linux.rollback(linux.back_plan("user-unit"))
    out = capsys.readouterr().out
    assert record.server_version == "20261130.6"
    assert (box.tmp / "user" / "install.json").read_bytes() == old_record
    assert box.unit.read_bytes() == old_unit
    assert bundle.manifest_version(linux.user_opt()) == "20261130.6"
    assert (linux.user_opt() / "bin" / "freerdp-shadow-cli").read_text(encoding="utf-8") == "cli old\n"
    assert "== Stopping the server and bringing back FreeRDP 20261130.6 (kit k7)…" in out
    assert "FreeRDP 20261202.9 is kept: `" in out and "== The server is running, listening on 127.0.0.1:3388." in out
    assert ["systemctl", "--user", "enable", "--now", linux.USER_UNIT] in box.ran

    # rollback again: forward, exactly as it was
    linux.rollback(linux.back_plan("user-unit"))
    assert (box.tmp / "user" / "install.json").read_bytes() == new_record
    assert box.unit.read_bytes() == new_unit
    assert bundle.manifest_version(linux.user_opt()) == "20261202.9"
    assert bundle.manifest_version(linux.user_opt().with_name("freerdp-host.previous")) == "20261130.6"

    # uninstall takes both
    assert cli._do(cli._inner_parser().parse_args(["uninstall", "--mode", "user-unit"])) == 0
    assert not linux.user_opt().with_name("freerdp-host.previous").exists()
    assert not (box.tmp / "user").exists()
    # the folder install made for the server (~/.local/opt) goes too: the kept version goes first
    assert not linux.user_opt().parent.exists()


@linux_only
def test_rollback_refuses_and_changes_nothing(box, monkeypatch):
    linux = box.linux
    with pytest.raises(Stop, match="hasn't installed anything here, so there is nothing to go back to"):
        linux.back_plan("user-unit")
    linux.install("user-unit", None, old_bundle(box), listen=None)
    monkeypatch.setattr(previous, "earlier_version", lambda record: "20261130.20")
    with pytest.raises(Stop, match=r"There's no previous version to go back to: rdp-kit-server keeps one at each "
                                   r"update from version \S+ on\. To install an older version: "
                                   r"`uvx rdp-kit-server==20261130\.20 install`\nNothing was changed\."):
        linux.back_plan("user-unit")
    monkeypatch.setattr(previous, "earlier_version", lambda record: None)  # PyPI can't be reached
    with pytest.raises(Stop, match=r"on\. Can't reach PyPI to find the earlier version: its versions are listed at "
                                   r"https://pypi\.org/project/rdp-kit-server/#history\nNothing was changed\."):
        linux.back_plan("user-unit")
    linux.install("user-unit", None, newer(box), listen=None)
    kept = linux.user_opt().with_name("freerdp-host.previous")
    (kept / rec.MARKER).unlink()
    before = snapshot(box.tmp)
    with pytest.raises(Stop, match=r"The kept version is incomplete \(.*has no \.rdp-kit-server\), so going back "
                                   r"could break the server\. To install it fresh: `uvx rdp-kit-server==\S+ install`"):
        linux.back_plan("user-unit")
    assert snapshot(box.tmp) == before
    (kept / rec.MARKER).write_text("", encoding="utf-8")
    (kept / "MANIFEST").write_text("FreeRDP's shadow server for Linux 20261101.1\n", encoding="utf-8")
    with pytest.raises(Stop, match="MANIFEST says 20261101.1, its record 20261130.6"):
        linux.back_plan("user-unit")
    (kept / "MANIFEST").write_text("FreeRDP's shadow server for Linux 20261130.6\n", encoding="utf-8")
    # installed again since (another version): the kept one is stale
    linux.install("user-unit", None, newer(box, "20261203.1", "20261203.1"), listen=None)
    shutil.rmtree(linux.user_opt().with_name("freerdp-host.previous"))
    previous_dir = box.tmp / "user" / "previous"
    facts = (previous_dir / "kept.json").read_text(encoding="utf-8").replace("20261203.1", "20261202.9")
    (previous_dir / "kept.json").write_text(facts, encoding="utf-8")
    with pytest.raises(Stop, match=r"The kept version no longer matches this server \(it was installed again since\)"):
        linux.back_plan("user-unit")


@linux_only
def test_a_no_at_the_question_goes_nowhere(box, monkeypatch):
    linux = box.linux
    linux.install("user-unit", None, old_bundle(box), listen=None)
    linux.install("user-unit", None, newer(box), listen=None)
    monkeypatch.setattr(linux, "connected_count", lambda listen: 2)
    back = linux.back_plan("user-unit")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    before = snapshot(box.tmp)
    box.ran.clear()
    with pytest.raises(Stop, match="Not going back.\nNothing was changed."):
        linux.rollback(back)
    assert snapshot(box.tmp) == before and box.ran == []


# --- what the update took away comes back (the release manager's Q3) ----------------------------


@pytest.fixture
def ufw(monkeypatch):
    from rdp_kit_server import firewall as fw

    ran: list[list[str]] = []

    def run(cmd, check=True, quiet=False, timeout=120):
        ran.append(cmd)
        if cmd[:2] == ["ufw", "status"]:
            return subprocess.CompletedProcess(cmd, 0, "Status: active\n", "")
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(fw, "run", run)
    return ran


@linux_only
def test_a_firewall_rule_the_update_closed_is_opened_again(box, ufw):
    linux = box.linux
    linux.install("sesman", None, old_bundle(box), listen=MESH, firewall=True)
    assert ["ufw", "allow", "proto", "tcp", "to", "192.0.2.5", "port", "3388"] in ufw
    old_record = (box.tmp / "system" / "install.json").read_bytes()
    linux.install("sesman", None, newer(box), listen=lis.Listen())  # 127.0.0.1: the rule is closed
    assert ["ufw", "delete", "allow", "proto", "tcp", "to", "192.0.2.5", "port", "3388"] in ufw
    ufw.clear()
    back = linux.back_plan("sesman")
    assert [i["kind"] for i in back.removed] == ["firewall-linux"] and not back.added
    said = "\n".join(linux.describe_back(back))
    assert "Putting back what the update had turned off: the firewall rule (ufw)" in said
    linux.rollback(back)
    assert ["ufw", "allow", "proto", "tcp", "to", "192.0.2.5", "port", "3388"] in ufw
    assert (box.tmp / "system" / "install.json").read_bytes() == old_record
    assert not (box.tmp / "system" / "previous" / "reapply.json").exists()


@linux_only
def test_what_the_update_added_is_undone_and_a_member_is_put_back(box, monkeypatch):
    linux = box.linux
    linux.install("sesman", None, old_bundle(box), listen=None)
    linux.install("sesman", None, newer(box), listen=None)
    live = rec.load(box.tmp / "system")
    kept_path = box.tmp / "system" / "previous" / "install.json"
    kept = rec.load(kept_path.parent)
    # as if the update had added a firewall rule and the old one had a user in the socket's group
    rule = {"kind": "firewall-linux", "tool": "ufw", "zone": "", "close": [["ufw", "delete", "allow", "x"]]}
    member = {"kind": "member", "group": lis.SOCKET_GROUP, "user": "ann"}
    live.items.append(rule)
    live.save()
    kept.items.append(member)
    kept.save()
    monkeypatch.setattr(linux, "_group_members", lambda name: [])
    monkeypatch.setattr(linux.grp, "getgrnam", lambda name: object())
    back = linux.back_plan("sesman")
    assert back.added == [rule] and back.removed == [member]
    from rdp_kit_server import firewall as fw

    closed = []
    monkeypatch.setattr(fw, "run", lambda cmd, **k: closed.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    linux.rollback(back)
    assert ["ufw", "delete", "allow", "x"] in closed
    assert ["usermod", "-aG", lis.SOCKET_GROUP, "ann"] in box.ran


@linux_only
def test_a_dropin_moved_aside_comes_back_and_goes_aside_again(box, monkeypatch):
    linux = box.linux
    linux.install("user-unit", None, old_bundle(box), listen=None)
    dropins = box.unit.parent / f"{linux.USER_UNIT}.d"
    dropins.mkdir()
    pin = dropins / "hevc.conf"
    pin.write_text("[Service]\nExecStart=\nExecStart=/bin/true\n", encoding="utf-8")
    monkeypatch.setattr(linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    linux.install("user-unit", None, newer(box), listen=None)
    assert not pin.exists()
    linux.rollback(linux.back_plan("user-unit"))
    assert pin.exists()  # the version before the update had it in place
    linux.rollback(linux.back_plan("user-unit"))
    assert not pin.exists()  # forward again: aside, as the update left it


@linux_only
def test_the_camera_the_update_turned_off_is_turned_on_again(box, monkeypatch, capsys):
    from rdp_kit_server import camera as cam

    linux = box.linux
    load, options = box.tmp / "etc" / "modules-load.d" / "x.conf", box.tmp / "etc" / "modprobe.d" / "x.conf"
    monkeypatch.setattr(cam, "LOAD_FILE", load)
    monkeypatch.setattr(cam, "OPTIONS_FILE", options)
    monkeypatch.setattr(cam, "WP_DROPIN", box.tmp / "etc" / "wireplumber" / "x.conf")
    monkeypatch.setattr(cam, "OLD_WP_DROPIN", box.tmp / "etc" / "wireplumber" / "old.conf")
    # the primer's paths too: a host with the camera on has the real ones, which the precheck refuses
    monkeypatch.setattr(cam, "PRIME_SCRIPT", box.tmp / "usr" / "local" / "lib" / "rdp-kit-server" / "camera-prime.py")
    monkeypatch.setattr(cam, "PRIME_RULE", box.tmp / "etc" / "udev" / "rules.d" / "72-freerdp-camera.rules")
    monkeypatch.setattr(cam, "module_installed", lambda: True)
    monkeypatch.setattr(cam, "other_options", lambda: [])
    monkeypatch.setattr(cam, "ours", lambda: "video9")
    monkeypatch.setattr(cam, "loaded", lambda: True)
    monkeypatch.setattr(cam, "in_group", lambda user: True)
    linux.install("sesman", None, old_bundle(box), listen=None, camera=True)
    assert load.exists()
    linux.install("sesman", None, newer(box), listen=None, camera=False)
    assert not load.exists()
    capsys.readouterr()
    linux.rollback(linux.back_plan("sesman"))
    assert load.exists() and options.exists()
    out = capsys.readouterr().out
    assert "== Putting back what the update had turned off: the camera" in out
    assert "The camera was turned on again; check it with `" in out and "doctor`." in out


# --- Windows --------------------------------------------------------------------------------------


def test_the_windows_service_line_gives_back_its_options():
    from rdp_kit_server import windows

    line = (r'"C:\Program Files\rdp-kit-server\server\freerdp-shadow-service.exe" run --log '
            r'C:\ProgramData\rdp-kit-server\logs -- /bind-address:127.0.0.1 /port:3388 /gfx-av1:profile:high')
    assert windows.options_of(line) == ["/bind-address:127.0.0.1", "/port:3388", "/gfx-av1:profile:high"]
    assert windows.options_of(r'"C:\x y\a.exe" run -- /port:1') == ["/port:1"]
    assert windows.options_of("something else") is None
    netstat = "  TCP    127.0.0.1:3388   127.0.0.1:50123   ESTABLISHED\n  TCP    0.0.0.0:3388   0.0.0.0:0   LISTENING\n"
    assert windows.connected_count(3388, netstat) == 1


@pytest.fixture
def win(monkeypatch, tmp_path):
    """windows.install against folders in tmp_path: the service and netsh recorded, not run."""
    from rdp_kit_server import windows

    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "ProgramData")
    monkeypatch.setattr(windows, "program_dir", lambda: tmp_path / "Program Files" / "rdp-kit-server")
    monkeypatch.setattr(windows, "system_roaming", lambda: tmp_path / "Roaming")
    state = {"command": "", "ran": []}

    def run(cmd, check=True, quiet=False, timeout=120):
        state["ran"].append(cmd)
        if len(cmd) > 1 and cmd[1] == "install":
            exe = cmd[0]
            state["command"] = subprocess.list2cmdline([exe, "run", "--log", cmd[3], "--", *cmd[cmd.index("--") + 1:]])
        elif len(cmd) > 1 and cmd[1] == "uninstall":
            state["command"] = ""
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(windows, "run", run)
    monkeypatch.setattr(windows, "service_exists", lambda: bool(state["command"]))
    monkeypatch.setattr(windows, "service_command", lambda qc=None: state["command"])
    monkeypatch.setattr(windows, "listens", lambda port, host="127.0.0.1": False)
    monkeypatch.setattr(windows, "wait_listens", lambda port, seconds, host="127.0.0.1": True)
    monkeypatch.setattr(windows, "connected_count", lambda port, netstat=None: 0)

    def bundle_of(version: str, kit: str) -> Server:
        path = tmp_path / f"bundle-{version}"
        path.mkdir()
        (path / "MANIFEST").write_text(f"FreeRDP's shadow server for Windows {version}\n", encoding="utf-8")
        (path / "freerdp-shadow-service.exe").write_text(version, encoding="utf-8")
        return Server(path, version, kit, "a")

    return type("Win", (), {"w": windows, "state": state, "bundle": bundle_of, "tmp": tmp_path})


def test_windows_keeps_the_previous_version_and_rolls_back_and_forward(win, capsys):
    w = win.w
    old, new = win.bundle("20261130.6", "k7"), win.bundle("20261202.9", "20261202.4")
    w.install("service", 3388, old, video={}, listen=None)
    old_record = (win.tmp / "ProgramData" / "install.json").read_bytes()
    old_command = win.state["command"]
    assert w.options_of(old_command)[:2] == ["/bind-address:127.0.0.1", "/port:3388"]

    before = snapshot(win.tmp)
    plan = w.plan("service", 3388, new, video={"hevc": False}, listen=MESH)
    text = "\n".join(w.describe(plan))
    assert snapshot(win.tmp) == before
    assert "- /bind-address:127.0.0.1 /port:3388" in text and "+ /bind-address:192.0.2.5 /port:3388" in text
    assert "The version you have now is kept: `" in text

    w.apply(plan)
    assert (w.server_dir() / "freerdp-shadow-service.exe").read_text(encoding="utf-8") == "20261202.9"
    kept = w.server_dir().with_name("server.previous")
    assert (kept / "freerdp-shadow-service.exe").read_text(encoding="utf-8") == "20261130.6"
    assert (win.tmp / "ProgramData" / "previous" / "service.txt").read_text(encoding="utf-8") == old_command
    new_command = win.state["command"]

    back = w.back_plan("service")
    assert "1. Server: FreeRDP 20261202.9 (kit 20261202.4) → 20261130.6 (kit k7)" in "\n".join(w.describe_back(back))
    w.rollback(back)
    assert (win.tmp / "ProgramData" / "install.json").read_bytes() == old_record
    assert w.options_of(win.state["command"]) == w.options_of(old_command)
    assert (w.server_dir() / "freerdp-shadow-service.exe").read_text(encoding="utf-8") == "20261130.6"
    w.rollback(w.back_plan("service"))
    assert w.options_of(win.state["command"]) == w.options_of(new_command)
    assert (w.server_dir() / "freerdp-shadow-service.exe").read_text(encoding="utf-8") == "20261202.9"


def test_windows_uninstall_after_an_update_leaves_no_program_files_folder(win, monkeypatch):
    # CI run 46896218014: %ProgramFiles%\rdp-kit-server stayed. It is an emptydir item, undone while
    # server.previous was still in it; the kept version must go first.
    w = win.w
    w.install("service", 3388, win.bundle("20261130.6", "k7"), video={}, listen=None)
    w.install("service", 3388, win.bundle("20261202.9", "20261202.4"), video={}, listen=None)
    assert w.server_dir().with_name("server.previous").is_dir()
    monkeypatch.setattr(cli, "plat", lambda: w)
    assert cli._do(cli._inner_parser().parse_args(["uninstall", "--mode", "service"])) == 0
    assert not w.program_dir().exists()
    assert not (win.tmp / "ProgramData").exists()


def test_windows_puts_its_firewall_rule_back_for_the_old_address(win):
    w = win.w
    w.install("service", 3388, win.bundle("20261130.6", "k7"), video={}, listen=MESH, firewall=True)
    w.install("service", 3388, win.bundle("20261202.9", "x"), video={}, listen=lis.Listen(), firewall=None)
    win.state["ran"].clear()
    back = w.back_plan("service")
    assert back.rule_moves
    w.rollback(back)
    adds = [c for c in win.state["ran"] if c[:5] == ["netsh", "advfirewall", "firewall", "add", "rule"]]
    assert adds and "localip=192.0.2.5" in adds[0]


def test_macos_says_rollback_isnt_there_yet(monkeypatch, capsys, tmp_path):
    from rdp_kit_server import macos

    monkeypatch.setattr(cli, "plat", lambda: macos)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(rec, "find", lambda: [])
    assert cli.main(["rollback"]) == 2
    assert ("rdp-kit-server hasn't installed anything here, so there is nothing to go back to.\n"
            "Nothing was changed.") in capsys.readouterr().out
    record = rec.new(tmp_path, mode="daemon", port=3388, server_version="1", kit_release="k",
                     tool_version="20261202.3", updated_from="20261130.21")
    monkeypatch.setattr(rec, "find", lambda: [record])
    assert cli.main(["rollback"]) == 2
    assert ("Going back isn't available on macOS yet. To install the earlier version: "
            "`uvx rdp-kit-server==20261130.21 install`\nNothing was changed.") in capsys.readouterr().out


def test_the_earlier_version_from_the_record_then_from_pypi(monkeypatch):
    record = rec.Record(mode="sesman", port=3388, server_version="1", kit_release="k", tool_version="20261202.3")
    monkeypatch.setattr(previous, "pypi_versions", lambda: ["20261128.1", "20261130.21", "20261202.3",
                                                            "20261202.4", "20261201.9rc1"])
    assert previous.earlier_version(record) == "20261130.21"
    record.updated_from = "20261130.20"
    assert previous.earlier_version(record) == "20261130.20"
    record.updated_from = ""
    monkeypatch.setattr(previous, "pypi_versions", lambda: None)
    assert previous.earlier_version(record) is None
    record.tool_version = "0.0.0"  # a source checkout
    assert previous.earlier_version(record) is None


def test_an_update_records_what_it_updated_from(monkeypatch):
    record = rec.Record(mode="sesman", port=3388, server_version="1", kit_release="k", tool_version="20261130.21")
    monkeypatch.setattr(rec, "__version__", "20261202.3")
    record.updating_to("2", "k2")
    assert (record.updated_from, record.tool_version) == ("20261130.21", "20261202.3")
    record.updating_to("2", "k2")  # the same rdp-kit-server again: what it came from stays
    assert record.updated_from == "20261130.21"


def test_first_is_a_tagged_version():
    from rdp_kit_server import notes

    assert notes.version_key(previous.FIRST)
    # the release that first keeps a version is the one whose notes say so: FIRST and its section move together
    text = (Path(notes.__file__).parent / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert f"\n## {previous.FIRST}\n" in text
    assert "`uvx rdp-kit-server rollback` brings it back" in text.split(f"\n## {previous.FIRST}\n")[1].split("\n## ")[0]
