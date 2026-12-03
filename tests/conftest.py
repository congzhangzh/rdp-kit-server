"""Fixtures shared by the test modules: `box` (linux.install against folders in tmp_path, systemd
stubbed) lives in test_udp.py, where the units it installs are."""

from test_udp import box, bundled  # noqa: F401  (fixtures: pytest takes them from here for every module)
