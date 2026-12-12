"""Fixtures shared by the test modules: `box` (linux.install against folders in tmp_path, systemd
stubbed) lives in test_udp.py, where the units it installs are."""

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
