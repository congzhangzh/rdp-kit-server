"""An install that would change nothing restarts nothing (the product owner's live check of
20261202.1: the dry run showed 20261202.9 -> 20261202.9, 0 files change, no change, and yet
"restarts freerdp-shadow-sesman.service; 1 clients … would be disconnected"; Boss Cong's "update
fear"). The same server, the same files, the same settings and the service running: install says
so, asks for no rights and restarts nothing; any one difference, and it updates as before."""

from __future__ import annotations

import subprocess

import pytest
from test_safe_update import newer, snapshot, win  # noqa: F401 - the fixture
from test_udp import box, linux_only  # noqa: F401 - the fixture

from rdp_kit_server import __version__, cli, previous
from rdp_kit_server import record as rec

LINE = ("Nothing to change: this server is already FreeRDP 20261130.6 (kit k7) with the same settings. "
        "Nothing was restarted. If you changed the server's own settings, uvx rdp-kit-server restart makes it "
        "read them.")


@pytest.fixture
def up(box, monkeypatch):  # noqa: F811
    """box, with systemctl is-active answering as the service is (active, unless set otherwise)."""
    state = {"active": True}

    def run(cmd, check=True, timeout=120, quiet=False):
        box.ran.append(cmd)
        if "is-active" in cmd:
            return subprocess.CompletedProcess(cmd, 0 if state["active"] else 3,
                                               "active\n" if state["active"] else "inactive\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(box.linux, "run", run)
    box.state = state
    return box


def restarted(ran: list[list[str]]) -> bool:
    return any(cmd[:1] == ["systemctl"] and ({"stop", "enable", "restart"} & set(cmd)) for cmd in ran)


@linux_only
@pytest.mark.parametrize("mode", ["sesman", "user-unit"])
def test_the_same_install_again_restarts_nothing_and_writes_nothing(up, mode, capsys):
    linux = up.linux
    linux.install(mode, None, up.server, for_user="alice")
    before = snapshot(up.tmp)
    up.ran.clear()
    capsys.readouterr()
    record = linux.install(mode, None, up.server, for_user="alice")
    assert capsys.readouterr().out.strip() == LINE
    assert not restarted(up.ran) and snapshot(up.tmp) == before and record.server_version == "20261130.6"


@linux_only
@pytest.mark.parametrize("change", ["udp", "stopped", "server", "unit by hand", "tool"])
def test_any_one_difference_updates_as_before(up, change, monkeypatch):
    linux = up.linux
    linux.install("sesman", None, up.server, for_user="alice")
    server, udp = up.server, None
    if change == "udp":
        udp = False if linux.plan("sesman", None, server).udp else True
    elif change == "stopped":
        up.state["active"] = False
    elif change == "server":
        server = newer(up)
    elif change == "unit by hand":
        up.sesman_unit.write_text(up.sesman_unit.read_text(encoding="utf-8") + "# mine\n", encoding="utf-8")
    elif change == "tool":
        record = rec.load(up.tmp / "system")
        record.tool_version = "20261130.21"
        record.save()
    assert not linux.plan("sesman", None, server, udp=udp).unchanged
    up.ran.clear()
    linux.install("sesman", None, server, for_user="alice", udp=udp)
    assert restarted(up.ran)


@linux_only
def test_the_dry_run_says_it_restarts_nothing(up):
    linux = up.linux
    linux.install("sesman", None, up.server, for_user="alice")
    text = linux.describe(linux.plan("sesman", None, up.server, None, "alice"))
    six = text[text.index("6. Connected clients and sessions") + 1]
    assert six == previous.DRY_NOTHING and not any("clients are connected" in line for line in text)


@linux_only
def test_the_command_asks_for_no_rights_and_runs_no_step(up, monkeypatch, capsys):
    linux = up.linux
    linux.install("sesman", None, up.server, for_user="alice")
    monkeypatch.setattr(cli, "plat", lambda: linux)
    monkeypatch.setattr(cli, "need_server", lambda: up.server)
    monkeypatch.setattr(cli, "pick_mode", lambda asked: ("sesman", False, ""))
    monkeypatch.setattr(cli, "installing_user", lambda: "alice")  # the one install put on the pre-start list
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    monkeypatch.setattr(cli, "run_as_admin", lambda *a: pytest.fail("nothing to do: no rights asked"))
    monkeypatch.setattr(cli, "_do", lambda *a: pytest.fail("nothing to do: no step"))
    assert cli.main(["install"]) == 0
    out = capsys.readouterr().out
    assert out.rstrip().endswith(LINE) and "Installed:" not in out


@linux_only
def test_a_check_that_fails_lets_the_install_say_why(up, monkeypatch):
    """Only a skip is decided before the install: anything else is the install's own to say."""
    monkeypatch.setattr(cli, "plan_of", lambda *a: (_ for _ in ()).throw(OSError("unreadable")))
    assert cli.nothing_changes(up.linux, None, "sesman", up.server, None, "alice", None) is False
    monkeypatch.setattr(cli, "plan_of", lambda *a: (_ for _ in ()).throw(previous.Stop("refused")))
    assert cli.nothing_changes(up.linux, None, "sesman", up.server, None, "alice", None) is False


def test_the_same_server_means_the_same_rdp_kit_server_too(tmp_path):
    (tmp_path / "now").mkdir()
    (tmp_path / "now" / "a").write_text("1", encoding="utf-8")
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "a").write_text("1", encoding="utf-8")
    server = type("S", (), {"version": "1", "kit_release": "k"})
    old = rec.Record(mode="sesman", port=3388, server_version="1", kit_release="k")
    assert old.tool_version == __version__ and previous.same_server(old, server, tmp_path / "now", tmp_path / "new")
    old.tool_version = "0"
    assert not previous.same_server(old, server, tmp_path / "now", tmp_path / "new")
    old.tool_version = __version__
    (tmp_path / "new" / "a").write_text("2", encoding="utf-8")
    assert not previous.same_server(old, server, tmp_path / "now", tmp_path / "new")
    assert not previous.same_server(None, server, tmp_path / "now", tmp_path / "new")


# --- Windows, macOS ---------------------------------------------------------------------------


def test_windows_the_same_install_again_leaves_the_service_alone(win, monkeypatch, capsys):  # noqa: F811
    w = win.w
    server = win.bundle("20261130.6", "k7")
    w.install("service", 3388, server)
    state = {"service": "running"}
    monkeypatch.setattr(w, "service_state", lambda: state["service"])
    win.state["ran"].clear()
    capsys.readouterr()
    w.install("service", 3388, server)
    assert capsys.readouterr().out.strip() == LINE and not win.state["ran"]
    state["service"] = "stopped"  # stopped: installed again, so it runs
    w.install("service", 3388, server)
    assert any(len(cmd) > 1 and cmd[1] == "install" for cmd in win.state["ran"])


def test_macos_the_daemons_arguments_are_ours_when_the_port_and_the_tail_are(monkeypatch):
    from rdp_kit_server import codecs, macos
    from rdp_kit_server import listen as lis

    listen, video = lis.Listen(port=3388), codecs.Video()
    ours = macos.daemon_args(listen, video, False)
    kit = ["/Applications/FreeRDP-Shadow.app/Contents/MacOS/freerdp-shadow-cli", "/port:3388", "/sec:tls"]
    monkeypatch.setattr(macos, "plist_arguments", lambda: [*kit, *ours])
    assert macos._same_arguments(listen, video, False)
    assert not macos._same_arguments(lis.Listen(port=3390), video, False)
    monkeypatch.setattr(macos, "plist_arguments", lambda: [*kit, *ours, "/gfx-av2:off"])  # another tail
    assert not macos._same_arguments(listen, video, False)
    monkeypatch.setattr(macos, "plist_arguments", lambda: None)
    assert not macos._same_arguments(listen, video, False)


# --- one client, in the singular (the product owner's words, the live check of 20261202.1) ----------


def test_one_client_in_the_singular():
    assert previous.clients_now(1) == ("1 client is connected now: it would be disconnected for a moment; "
                                       "its session stays.")
    assert previous.clients_now(2) == ("2 clients are connected now: they would be disconnected for a moment; "
                                       "their sessions stay.")


@pytest.mark.parametrize("count, line", [
    (1, "== 1 client is connected: it will be disconnected for a moment; its session stays."),
    (3, "== 3 clients are connected: they will be disconnected for a moment; their sessions stay.")])
def test_going_back_without_a_terminal_says_it_once(monkeypatch, capsys, count, line):
    monkeypatch.setattr(previous.sys.stdin, "isatty", lambda: False, raising=False)
    previous.going_back_ok(count)
    assert capsys.readouterr().out.strip() == line


def test_going_back_asks_one_client_in_the_singular(monkeypatch):
    asked = []
    monkeypatch.setattr(previous.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda text: asked.append(text) or "y")
    previous.going_back_ok(1)
    assert asked == ["1 client is connected: going back disconnects it for a moment; its session stays. "
                     "Go back? [Y/n] "]


# --- doctor's encoder line names HEVC (Kvazaar, in software on Linux and Windows) -----------------


@pytest.mark.parametrize("system", [
    pytest.param("linux", marks=linux_only),  # rdp_kit_server.linux needs grp and pwd (CI run 46919521780)
    "windows"])
def test_doctor_names_hevc_among_the_software_encoders(system, monkeypatch, tmp_path):
    import importlib

    platform = importlib.import_module(f"rdp_kit_server.{system}")
    cli_path = tmp_path / "freerdp-shadow-cli"
    cli_path.write_text("", encoding="utf-8")
    monkeypatch.setattr(platform, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 0, "no hardware video encoder\n", ""))
    if system == "windows":  # no log yet: it asks the server in its folder
        monkeypatch.setattr(platform, "logs_dir", lambda: tmp_path / "logs")
        monkeypatch.setattr(platform, "server_dir", lambda: tmp_path)
        (tmp_path / "freerdp-shadow-cli.exe").write_text("", encoding="utf-8")
    check = platform._encoder(cli_path) if system == "linux" else platform._encoder()
    assert check.text == "video encoders: HEVC in software, AV1 in software, AV2 in software"


@pytest.mark.parametrize("machine, line", [
    ("arm64", "video encoders: HEVC in hardware (VideoToolbox), AV1 in software, AV2 in software"),
    ("x86_64", "video encoders: HEVC in software, AV1 in software, AV2 in software")])
def test_macos_names_hevc_in_hardware_on_apple_silicon(machine, line, monkeypatch, tmp_path):
    """The product owner's D2: /codec-list names only AV1 hardware encoders; HEVC is VideoToolbox's,
    in hardware on every Apple Silicon Mac (the kit's Mac server is arm64 only)."""
    from rdp_kit_server import macos

    app = tmp_path / "FreeRDP-Shadow.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "MacOS" / "freerdp-shadow-cli").write_text("", encoding="utf-8")
    monkeypatch.setattr(macos, "APP", app)
    monkeypatch.setattr(macos.platform, "machine", lambda: machine)
    monkeypatch.setattr(macos, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 0, "no hardware video encoder\n", ""))
    assert macos._encoder().text == line
