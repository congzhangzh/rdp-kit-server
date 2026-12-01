"""Fixtures shared by the test modules: `box` (linux.install against folders in tmp_path, systemd
stubbed) lives in test_udp.py, where the units it installs are."""

from test_udp import box  # noqa: F401  (a fixture: pytest takes it from here for every module)
