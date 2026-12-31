"""Which server a new install on Linux gets (the product owner's rule of 2026-12-22), and that an
update keeps the one that is there."""

from __future__ import annotations

import shutil
from types import SimpleNamespace

import pytest

pytest.importorskip("grp")  # Linux only: what install picks there

from rdp_kit_server import cli  # noqa: E402
from rdp_kit_server import desktop as choice  # noqa: E402
from rdp_kit_server.util import Stop  # noqa: E402


@pytest.fixture
def here(monkeypatch, tmp_path):
    """A Linux desktop: here(XDG_CURRENT_DESKTOP, XDG_SESSION_TYPE, version, installed modes)."""

    def set_up(desktop="", session="wayland", version=None, installed=(), gnome_shell=False, sessions=("xfce",)):
        offered = tmp_path / "xsessions"  # what a login screen offers here, not on the computer the test runs on
        shutil.rmtree(offered, ignore_errors=True)
        offered.mkdir()
        for name in sessions:
            (offered / f"{name}.desktop").touch()
        monkeypatch.setattr(choice, "SESSIONS", (offered,))
        monkeypatch.setattr(cli.sys, "platform", "linux")
        monkeypatch.setenv("HOME", str(tmp_path))  # isolate the choice file (~/.config/freerdp) from the real home
        for name, value in (("XDG_CURRENT_DESKTOP", desktop), ("XDG_SESSION_TYPE", session)):
            monkeypatch.setenv(name, value) if value else monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(choice, "version_of", lambda word: version)
        monkeypatch.setattr("rdp_kit_server.linux._group_members", lambda group: [])
        monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/gnome-shell" if gnome_shell else None)
        # the installed modes drive installed_mode() and rec.find(): write real records to isolated dirs,
        # cleared each call so repeated here(...) in one test start fresh
        sysd, userd = tmp_path / "system", tmp_path / "user"
        for d in (sysd, userd):
            shutil.rmtree(d, ignore_errors=True)
        monkeypatch.setattr(cli.rec, "system_dir", lambda: sysd)
        monkeypatch.setattr(cli.rec, "user_dir", lambda: userd)
        folder = {"sesman": sysd, "user-unit": userd}
        for mode in installed:
            cli.rec.new(folder[mode], mode=mode, server_version="x", kit_release="y", port=3388).save()

    return set_up


@pytest.mark.parametrize("desktop, version, word", [
    ("KDE", (6, 8), "plasma"), ("KDE", (7, 0), "plasma"), ("sway", (1, 12), "sway"), ("sway:wlroots", (1, 13), "sway")])
def test_plasma_and_sway_new_enough_get_the_session_manager(here, desktop, version, word):
    here(desktop, version=version)
    mode, headless, why = cli.pick_mode(None)
    assert (mode, headless) == ("sesman", False)
    assert why == cli.shared_line(choice.NAMES[word])


@pytest.mark.parametrize("desktop, version, words", [
    ("KDE", (6, 7), ("KDE Plasma here is KWin 6.7", "KWin 6.8 or newer")),
    ("sway", (1, 11), ("sway here is sway 1.11", "sway 1.12 or newer"))])
def test_an_older_one_on_wayland_stops_and_says_the_version(here, desktop, version, words):
    here(desktop, version=version)
    with pytest.raises(Stop) as stop:
        cli.pick_mode(None)
    assert all(w in str(stop.value) for w in (*words, "Nothing was changed."))


@pytest.mark.parametrize("desktop", ["KDE", "XFCE", "MATE"])
def test_x11_gets_its_own_desktops_server(here, desktop):
    here(desktop, session="x11", version=(1, 0))
    mode, _, why = cli.pick_mode(None)
    assert mode == "user-unit" and ("X11" in why or f"this desktop is {desktop}" in why)


def test_gnome_is_as_before(here):
    for desktop, session, shell in (("GNOME", "wayland", False), ("ubuntu:GNOME", "x11", False), ("", "tty", True)):
        here(desktop, session=session, gnome_shell=shell)
        assert cli.pick_mode(None) == (
            "sesman", False, cli.shared_line("GNOME"))


def test_another_desktop_a_console_and_a_version_nobody_can_read(here):
    here("XFCE", session="x11")
    mode, _, why = cli.pick_mode(None)
    assert mode == "user-unit" and "this desktop is XFCE" in why and "GNOME, KDE Plasma and sway" in why
    here("", session="tty")
    assert cli.pick_mode(None)[0] == "user-unit"
    here("KDE", version=None)
    mode, _, why = cli.pick_mode(None)
    assert mode == "user-unit" and "can't be read" in why and "--mode sesman" in why


@pytest.mark.parametrize("installed, version", [("user-unit", (6, 8)), ("sesman", (6, 8)), ("user-unit", (6, 0))])
def test_an_update_keeps_what_is_installed(here, installed, version):
    here("KDE", version=version, installed=[installed])
    # one keep-mode rule for the whole product: installed_mode()/KEPT_LINE (main's 5175422), not a second copy
    assert cli.pick_mode(None) == (installed, False, cli.KEPT_LINE[installed])


def test_an_update_keeps_the_mode_whatever_the_desktop_and_mode_overrides(here):
    # main's rule (installed_mode/KEPT_LINE): an update keeps the mode it was installed in, whatever the
    # desktop would pick now, and --mode still overrides. KDE would pick the session manager on its own.
    here("KDE", version=(6, 8), installed=["user-unit"])
    assert cli.pick_mode(None) == ("user-unit", False, cli.KEPT_LINE["user-unit"])
    here("", version=(6, 8), installed=["sesman"])  # ssh, the session manager installed
    assert cli.pick_mode(None) == ("sesman", False, cli.KEPT_LINE["sesman"])
    assert cli.pick_mode("user-unit")[0] == "user-unit"  # --mode wins over the kept mode


def test_a_computer_without_any_desktop_is_told_the_headless_command(here, monkeypatch):
    here("", session="tty", sessions=())
    monkeypatch.setattr(cli.sys, "argv", ["rdp-kit-server", "install", "--bind", "192.0.2.5", "--enable-quic"])
    with pytest.raises(Stop) as stop:
        cli.pick_mode(None)
    said = str(stop.value)
    assert "no desktop is running" in said and "Nothing was changed." in said
    assert "install --bind 192.0.2.5 --enable-quic --mode headless\n" in said
    assert cli.pick_mode("user-unit")[0] == "user-unit"  # named: honoured
    here("", session="tty", sessions=(), installed=["user-unit"])  # an update goes on as before
    assert cli.pick_mode(None)[0] == "user-unit"


def test_the_session_manager_is_not_put_beside_the_desktops_own_server(here, monkeypatch, bundled):
    here("", session="tty", installed=["user-unit"])
    monkeypatch.setattr(cli, "need_server", lambda: SimpleNamespace(version="x", kit_release="y", path=bundled))
    monkeypatch.setattr(cli, "run_as_admin", lambda *a: pytest.fail("a password was asked"))
    with pytest.raises(Stop) as stop:
        cli.cmd_install(cli.parser().parse_args(["install", "--mode", "headless"]))
    assert "installed here already" in str(stop.value) and "uninstall\n" in str(stop.value)


def test_gnome_keeps_an_installed_user_unit_too(here):
    here("GNOME", installed=["user-unit"])
    assert cli.pick_mode(None)[0] == "user-unit"


def test_with_both_installed_the_desktop_picks(here):
    here("KDE", version=(6, 8), installed=["user-unit", "sesman"])
    assert cli.pick_mode(None)[0] == "sesman"


@pytest.mark.parametrize("asked, want", [
    ("user-unit", ("user-unit", False)), ("sesman", ("sesman", False)), ("headless", ("sesman", True))])
def test_mode_wins(here, asked, want):
    here("KDE", version=(6, 0), installed=["sesman" if asked == "user-unit" else "user-unit"])
    assert cli.pick_mode(asked)[:2] == want


# --- the desktop of a new session: install sets it on Plasma and sway when there is no choice ---------


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(cli, "is_admin", lambda: False)
    return tmp_path


def test_install_sets_it_for_a_first_install_only(here, home):
    here("KDE", version=(6, 8))
    ask = cli.desktop_to_set
    assert ask("sesman", False, None, "mia") == "plasma"
    # an update now sets it too, because the GNOME default isn't installed here, so the user would get
    # nothing without it (freerdp-rev-g16 + the PO, 2026-12-24)
    assert ask("sesman", False, SimpleNamespace(mode="sesman"), "mia") == "plasma"
    assert ask("user-unit", False, None, "mia") is None
    assert ask("sesman", False, None, "root") is None
    here("KDE", version=(6, 7))
    assert ask("sesman", False, None, "mia") is None  # too old for a session
    here("GNOME", version=(48, 0))
    assert ask("sesman", False, None, "mia") is None  # the default already


def test_the_first_time_a_person_gets_sessions_sets_it_at_an_update_too(here, home, monkeypatch):
    here("KDE", version=(6, 8))
    ask, installed = cli.desktop_to_set, SimpleNamespace(mode="sesman")
    assert ask("sesman", True, installed, "mia") == "plasma"  # plain install, now --mode headless
    choice.choose(home, "gnome")
    assert ask("sesman", True, installed, "mia") is None  # a choice wins
    choice.path(home).unlink()
    monkeypatch.setattr("rdp_kit_server.linux._group_members", lambda group: ["mia"])
    # has such sessions already, but they start GNOME, which isn't installed -> set the one that is there
    assert ask("sesman", True, installed, "mia") == "plasma"


def test_root_for_somebody_else_writes_nothing(here, home, monkeypatch):
    here("KDE", version=(6, 8))
    monkeypatch.setattr(cli, "is_admin", lambda: True)
    assert cli.desktop_to_set("sesman", False, None, "mia") is None


@pytest.mark.parametrize("word", ["gnome\n", "sway\n", ""])
def test_a_choice_that_is_there_stays(here, home, word):
    here("KDE", version=(6, 8))
    choice.path(home).parent.mkdir(parents=True)
    choice.path(home).write_text(word, encoding="utf-8")
    assert cli.desktop_to_set("sesman", False, None, "mia") is None


def test_uninstall_takes_back_only_what_install_wrote(home):
    choice.choose_by_install(home, "plasma")
    assert choice.chosen(home) == "plasma"
    assert choice.undo_install(home) == choice.path(home)
    assert not choice.path(home).exists() and not choice.note(home).exists()
    assert choice.undo_install(home) is None  # nothing left to take back


def test_uninstall_leaves_a_choice_changed_since(home):
    choice.choose_by_install(home, "plasma")
    choice.path(home).write_text("gnome\n", encoding="utf-8")  # by hand
    assert choice.undo_install(home) is None
    assert choice.chosen(home) == "gnome" and not choice.note(home).exists()


def test_the_users_own_command_makes_it_theirs(here, home, capsys):
    here("KDE", version=(6, 8))
    choice.choose_by_install(home, "plasma")
    assert cli.main(["desktop", "plasma"]) == 0  # the same word, but chosen
    assert choice.undo_install(home) is None and choice.chosen(home) == "plasma"


@pytest.mark.parametrize("dry_run", [True, False])
def test_the_whole_install_and_uninstall(here, home, monkeypatch, capsys, dry_run):
    """cmd_install and cmd_uninstall themselves, with the part that needs root played."""
    here("KDE", version=(6, 8))
    records = []
    made = cli.rec.Record(mode="sesman", port=3388, server_version="1", kit_release="k1",
                          path=home / "sys" / "install.json")
    monkeypatch.setattr(cli.rec, "find", lambda: list(records))
    monkeypatch.setattr(cli.rec, "load", lambda folder: records[0] if records else None)
    monkeypatch.setattr(cli, "need_server", lambda: SimpleNamespace(path=home, version="1", kit_release="k1"))
    monkeypatch.setattr(cli, "installing_user", lambda: "mia")
    monkeypatch.setattr(cli, "run_as_admin", lambda inner, why: records.append(made) or 0)
    monkeypatch.setattr(cli, "dry_run", lambda *a: 0)
    p = SimpleNamespace(record_dir=lambda mode: home / "sys", needs_admin=lambda mode: True,
                        why_admin=lambda *a: ["", ""], connect_lines=lambda record: [])
    monkeypatch.setattr(cli, "plat", lambda: p)
    assert cli.main(["install", *(["--dry-run"] if dry_run else [])]) == 0
    said = capsys.readouterr().out
    assert "while you're logged in to KDE Plasma" in said and "desktop gnome|sway" in said
    assert choice.path(home).exists() is not dry_run
    if dry_run:
        assert "It would also make your new sessions start KDE Plasma" in said
        return
    assert "Your new sessions start KDE Plasma" in said
    monkeypatch.setattr(cli, "_do", lambda args: 0)
    assert cli.main(["uninstall"]) == 0
    assert "install had chosen your desktop there" in capsys.readouterr().out
    assert not choice.path(home).exists()


def _installed(monkeypatch, versions):
    """No desktop in the login (e.g. ssh): set which desktops are installed and their versions."""
    monkeypatch.setattr(choice, "version_of", lambda word: versions.get(word))
    monkeypatch.setattr(choice, "chosen", lambda home: None)
    monkeypatch.setattr(cli.shutil, "which",
                        lambda name: "/usr/bin/gnome-shell" if name == "gnome-shell" and versions.get("gnome") else None)


def test_ssh_with_plasma_installed_gets_the_session_manager(here, monkeypatch):
    here("")  # ssh: no desktop in the login
    _installed(monkeypatch, {"plasma": (6, 9)})
    mode, headless, why = cli.pick_mode(None)
    assert mode == "sesman" and "session manager" in why and "your own desktop" not in why
    assert "it is KDE Plasma" in cli.pick_mode("headless")[2]


def test_ssh_with_plasma_and_sway_names_plasma_and_the_sway_command(here, monkeypatch):
    here("")
    _installed(monkeypatch, {"plasma": (6, 9), "sway": (1, 13)})
    why = cli.pick_mode("headless")[2]
    assert "it is KDE Plasma" in why and "desktop sway" in why


def test_ssh_with_only_sway(here, monkeypatch):
    here("")
    _installed(monkeypatch, {"sway": (1, 12)})
    assert "it is sway" in cli.pick_mode("headless")[2]


def test_ssh_with_only_a_too_old_kwin_headless_stops_with_the_version(here, monkeypatch):
    here("")
    _installed(monkeypatch, {"plasma": (6, 3)})
    with pytest.raises(Stop) as stop:
        cli.pick_mode("headless")
    assert "KWin 6.8" in str(stop.value) and "Nothing was changed." in str(stop.value)


def test_ssh_with_nothing_installed_is_your_own_desktop(here, monkeypatch):
    here("")
    _installed(monkeypatch, {})
    mode, _, why = cli.pick_mode(None)
    assert mode == "user-unit" and "your own desktop" in why


def test_ssh_with_a_too_old_gnome_beside_plasma_names_plasma_not_gnome(here, monkeypatch):
    # the release manager's edge (2026-12-24): GNOME older than 45 and KDE Plasma 6.8, over ssh, plain
    # install. The line must name the same desktop the install sets (Plasma), never a GNOME too old to start.
    here("")  # no desktop in the login
    versions = {"gnome": (44, 0), "plasma": (6, 8)}
    monkeypatch.setattr(choice, "version_of", versions.get)
    monkeypatch.setattr(choice, "chosen", lambda home: None)
    monkeypatch.setattr(cli.shutil, "which",
                        lambda name: "/usr/bin/gnome-shell" if name == "gnome-shell" else None)
    mode, _, why = cli.pick_mode(None)
    assert mode == "sesman"
    assert "KDE Plasma" in why and "GNOME" not in why
    # and the install writes the same desktop it names
    import pathlib
    assert choice.new_session_desktop(pathlib.Path("/nonexistent-home"), update_keeps=False)[0] == "plasma"


def test_update_sets_the_installed_desktop_when_the_default_isnt_there(here, monkeypatch):
    # rev-g16 + PO (2026-12-24): a session-manager install over ssh, nothing chosen, no GNOME, Plasma new;
    # an update (user already in the headless group) writes Plasma and says so, like a first install --
    # the write and the words come from one decision, so they can't drift.
    here("", installed=("sesman",))  # ssh, a prior session-manager install
    monkeypatch.setattr(choice, "version_of", {"plasma": (6, 8)}.get)
    monkeypatch.setattr(choice, "chosen", lambda home: None)
    monkeypatch.setattr(cli, "installing_user", lambda: "mia")
    monkeypatch.setattr("rdp_kit_server.linux._group_members", lambda group: ["mia"])
    assert cli.desktop_to_set("sesman", True, True, "mia") == "plasma"      # written
    assert "it is KDE Plasma" in cli.pick_mode("headless")[2]              # said


def test_update_with_gnome_installed_writes_nothing(here, monkeypatch):
    here("", installed=("sesman",))
    monkeypatch.setattr(choice, "version_of", {"gnome": (49, 0), "plasma": (6, 8)}.get)
    monkeypatch.setattr(choice, "chosen", lambda home: None)
    monkeypatch.setattr(cli, "installing_user", lambda: "mia")
    monkeypatch.setattr("rdp_kit_server.linux._group_members", lambda group: ["mia"])
    assert cli.desktop_to_set("sesman", True, True, "mia") is None          # GNOME default works: keep it
    assert "it is GNOME" in cli.pick_mode("headless")[2]


def test_a_plain_update_of_your_own_desktop_stays_your_own_desktop(here, monkeypatch):
    # PO: the mode never changes at an update; a "your own desktop" install over ssh with Plasma there stays
    # so and writes nothing (a plain re-run keeps the installed mode; user-unit never writes a desktop file).
    here("", installed=("user-unit",))
    monkeypatch.setattr(choice, "version_of", {"plasma": (6, 8)}.get)
    monkeypatch.setattr(choice, "chosen", lambda home: None)
    mode, headless, why = cli.pick_mode(None)
    assert mode == "user-unit"                                             # kept, never flipped to the session manager
    assert cli.desktop_to_set(mode, headless, True, "mia") is None          # user-unit writes no desktop file


def test_a_no_op_update_still_writes_the_desktop(here, home, monkeypatch, capsys):
    """freerdp-rev-g16 (2026-12-24): the same version again returns at "nothing to change" before the
    desktop is written. On a session-manager box with only Plasma and no choice, write it there too --
    no root, no restart -- and say it with the same line as a first install."""
    here("KDE", version=(6, 8))  # a new session a first install would start as KDE Plasma
    made = cli.rec.Record(mode="sesman", port=3388, server_version="1", kit_release="k1",
                          path=home / "sys" / "install.json")
    monkeypatch.setattr(cli.rec, "find", lambda: [made])
    monkeypatch.setattr(cli.rec, "load", lambda folder: made)         # before = a prior session-manager install
    monkeypatch.setattr(cli, "need_server", lambda: SimpleNamespace(path=home, version="1", kit_release="k1"))
    monkeypatch.setattr(cli, "installing_user", lambda: "mia")
    monkeypatch.setattr(cli, "camera_switch", lambda *a: None)
    monkeypatch.setattr(cli, "nothing_changes", lambda *a, **k: True)  # the same server and settings
    monkeypatch.setattr(cli, "browser_link", lambda *a, **k: None)
    p = SimpleNamespace(record_dir=lambda mode: home / "sys", needs_admin=lambda mode: False,
                        why_admin=lambda *a: ["", ""], connect_lines=lambda record: [])
    monkeypatch.setattr(cli, "plat", lambda: p)
    assert not choice.path(home).exists()
    assert cli.main(["install"]) == 0
    assert choice.chosen(home) == "plasma"                            # written even on the no-op path
    assert "Your new sessions start KDE Plasma" in capsys.readouterr().out
