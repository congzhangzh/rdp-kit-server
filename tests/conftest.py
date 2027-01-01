"""Fixtures shared by the test modules: `box` (linux.install against folders in tmp_path, systemd
stubbed) lives in test_udp.py, where the units it installs are."""

import os
import subprocess
import sys
from pathlib import Path

import pytest  # noqa: E402
from test_udp import box, bundled  # noqa: F401  (fixtures: pytest takes them from here for every module)


@pytest.fixture(autouse=True)
def no_real_wireplumber(monkeypatch, tmp_path_factory):
    """No test ever sees the host's real processes as the camera's WirePlumbers: the camera step restarts
    each one it finds, and a test that ran it unpatched restarted the developer's own WirePlumber
    (2026-12-06, 7 times, through test_the_camera_the_update_turned_off_is_turned_on_again). /proc is
    an empty folder here; a test that wants WirePlumbers patches PROC or wireplumbers again."""
    from rdp_kit_server import camera as cam

    monkeypatch.setattr(cam, "PROC", tmp_path_factory.mktemp("proc"))


@pytest.fixture(autouse=True)
def no_real_prestart_list(monkeypatch, tmp_path_factory):
    """No test ever reads or writes the host's /etc/freerdp/sesman/prestart (the session manager's pre-start
    list, prestart.py): every session manager install would put its user there. A folder of its own per test."""
    from rdp_kit_server import prestart

    monkeypatch.setattr(prestart, "FILE", tmp_path_factory.mktemp("etc") / "freerdp" / "sesman" / "prestart")


@pytest.fixture(autouse=True)
def no_real_session_manager_folders(monkeypatch, tmp_path_factory):
    """No test ever sees the host's /var/lib/freerdp-shadow-sesman and /run/freerdp-sesman: uninstall removes them,
    and test_only_the_session_managers_uninstall_sweeps, unpatched, tried that on a computer with a running server
    (2026-12-24; only the missing root rights kept its QUIC key). Empty places of its own per test."""
    if not sys.platform.startswith("linux"):
        return
    from rdp_kit_server import linux

    root = tmp_path_factory.mktemp("sesman")
    monkeypatch.setattr(linux, "SESMAN_STATE", root / "var-lib" / "freerdp-shadow-sesman")
    monkeypatch.setattr(linux, "SESMAN_RUN", root / "run" / "freerdp-sesman")


@pytest.fixture(autouse=True)
def no_real_session_hub(monkeypatch, tmp_path_factory):
    """No test ever reaches a real hub or a real helper: uninstall removes both (hub.py), and a computer where
    these tests run may be in a hub itself."""
    from rdp_kit_server import hub, hub_macos, hub_service, hub_windows
    from rdp_kit_server import record as rec

    root = tmp_path_factory.mktemp("hub")
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)  # HOME is a test's own already
    monkeypatch.setattr(hub, "STATE", root / "rdp-kit-hub")
    monkeypatch.setattr(hub_service, "STATE", root / "lib" / "rdp-kit-session-hub")
    monkeypatch.setattr(hub_service, "OPT", root / "opt" / "rdp-kit-session-hub")
    monkeypatch.setattr(hub_service, "UNITS", root / "units")
    if sys.platform == "win32":
        monkeypatch.setattr(hub_windows, "top", lambda: root / "program")
    if sys.platform == "darwin":
        monkeypatch.setattr(hub_macos, "top", lambda: root / "program")
    monkeypatch.setattr(hub, "_base", lambda scope: root / "system" if scope == "system" else rec.user_dir())


@pytest.fixture(autouse=True)
def no_real_web_gateway(monkeypatch, tmp_path_factory):
    """No test asks this computer's port 3390, or its systemd for the gateway's units (webgateway.py): the port is
    free and no unit runs here. test_webgateway.py has a systemd of its own."""
    from rdp_kit_server import webgateway

    monkeypatch.setattr(webgateway, "taken", lambda: False)
    monkeypatch.setattr(webgateway, "answers", lambda seconds=5.0: True)
    monkeypatch.setattr(webgateway, "_systemctl", lambda scope, *args, check=False: subprocess.CompletedProcess(
        args, 3, "inactive\n", ""))


# The developer's real home, read once when the tests start (before any fixture moves HOME).
REAL_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path(os.path.expanduser("~")) / ".config")


def _listing(root: Path) -> list[tuple[str, int, int]]:
    """Every path under root with its size and mtime, read only (nothing followed through links)."""
    if not root.is_dir():
        return []
    out = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in sorted(dirnames + filenames):
            st = os.lstat(os.path.join(dirpath, name))
            out.append((os.path.relpath(os.path.join(dirpath, name), root), st.st_size, st.st_mtime_ns))
    return sorted(out)


@pytest.fixture(autouse=True)
def no_real_user_stores(monkeypatch, tmp_path_factory):
    """No test ever reaches a real user's FreeRDP settings: on 2026-12-12 an uninstall in sesman mode
    (test_prestart.py) swept every user of the real /etc/passwd (web_config_dirs walks pwd.getpwall()) and
    deleted the developer's own shadow.crt/key and WebTransport certificates, so his clients saw a new
    server certificate after the next restart. HOME and XDG_CONFIG_HOME point into tmp_path, and the
    password database has no users; a test that wants users patches pwd.getpwall again. Windows has no
    password database (no pwd, no grp: linux.py does not import there), so only HOME moves."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    if os.name == "posix":
        from rdp_kit_server import linux

        monkeypatch.setattr(linux.pwd, "getpwall", lambda: [])


@pytest.fixture(autouse=True, scope="session")
def real_freerdp_settings_untouched():
    """The guard: the developer's real <config>/freerdp is the same after the whole run as before it."""
    root = REAL_CONFIG / "freerdp"
    before = _listing(root)
    yield
    assert _listing(root) == before, f"the tests changed {root}: a fixture's isolation has a hole"


@pytest.fixture(autouse=True)
def no_real_shadow_sockets(monkeypatch, tmp_path_factory):
    """No test ever sees the host's /run/user: `desktop <word>` stops the shadow server of another desktop it finds
    there, and test_the_command, unpatched, got as far as that `systemctl --user stop` on a computer in use
    (2026-12-31; only the test's own stand-in for shutil.which stopped it). An empty folder per test."""
    if not sys.platform.startswith("linux"):
        return
    from rdp_kit_server import linux

    monkeypatch.setattr(linux, "RUN_USER", tmp_path_factory.mktemp("run-user"))


@pytest.fixture(autouse=True)
def a_desktop_is_installed(monkeypatch, tmp_path_factory):
    """Every test's computer has a desktop: `link` and `install` say something else on one without, and GitHub's
    Linux machine is one without (2026-12-31). A test about a computer without a desktop patches none_installed."""
    from rdp_kit_server import desktop

    folder = tmp_path_factory.mktemp("wayland-sessions")
    (folder / "gnome.desktop").write_text("[Desktop Entry]\nName=GNOME\n", encoding="utf-8")
    monkeypatch.setattr(desktop, "SESSIONS", (folder,))
