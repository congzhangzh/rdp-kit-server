"""The system's libraries the server's programs are linked with: a small Debian or a container may lack some, and then a
desktop session ends before it starts. Named with the one command that installs them."""

from __future__ import annotations

import re
from pathlib import Path

from rdp_kit_server.checks import FIX, Check
from rdp_kit_server.util import Stop, run

PROGRAMS = ("freerdp-shadow-cli", "freerdp-shadow-sesman")
# library: its package for each package tool (drive.distro); PipeWire with its session manager, since the library alone
# carries no sound
TOOLS = ("apt", "dnf", "zypper", "pacman")
PACKAGES = {
    "libpipewire-0.3.so.0": ("pipewire wireplumber",) * 4,
    "libXtst.so.6": ("libxtst6", "libXtst", "libXtst6", "libxtst"),
    "libXdamage.so.1": ("libxdamage1", "libXdamage", "libXdamage1", "libxdamage"),
    "libXfixes.so.3": ("libxfixes3", "libXfixes", "libXfixes3", "libxfixes"),
    "libXinerama.so.1": ("libxinerama1", "libXinerama", "libXinerama1", "libxinerama"),
    "libXext.so.6": ("libxext6", "libXext", "libXext6", "libxext"),
    "libX11.so.6": ("libx11-6", "libX11", "libX11-6", "libx11"),
    "libxkbcommon.so.0": ("libxkbcommon0", "libxkbcommon", "libxkbcommon0", "libxkbcommon"),
    "libwayland-client.so.0": ("libwayland-client0", "libwayland-client", "libwayland-client0", "wayland"),
    "libpam.so.0": ("libpam0g", "pam-libs", "pam", "pam"),
}
NOT_FOUND = re.compile(r"^\s*(\S+) => not found\s*$", re.M)


def missing(opt: Path) -> list[str]:
    """What the loader doesn't find for the installed programs; empty when it can't be asked (no ldd)."""
    names: dict[str, None] = {}
    for program in PROGRAMS:
        path = opt / "bin" / program
        if path.is_file():
            out = run(["ldd", str(path)], check=False, quiet=True, timeout=20)
            names.update(dict.fromkeys(NOT_FOUND.findall(out.stdout)))
    return list(names)


def install_command(names: list[str], tool: str) -> str:
    """One command for all of them, or their names where the packages aren't known."""
    if tool not in TOOLS or any(name not in PACKAGES for name in names):
        return f"install the packages that have {', '.join(names)}"
    packages = dict.fromkeys(" ".join(PACKAGES[name][TOOLS.index(tool)] for name in names).split())
    return f"sudo {tool} {'-S' if tool == 'pacman' else 'install'} {' '.join(packages)}"


def stop_install(server: Path, tool: str) -> None:
    """Before install changes or asks anything: a program that can't start answers no question about what it can do,
    and was read as "this server has no QUIC" (a bare Debian 13, 2026-12-31); without a switch it was even installed."""
    if names := missing(server):
        raise Stop(f"this computer lacks {len(names)} system librar{'y' if len(names) == 1 else 'ies'} the server "
                   f"needs, so it can't start: {', '.join(names)}\n"
                   f"  {install_command(names, tool)}\n"
                   "Then run the same command again. Nothing was changed.")


def check(opt: Path, tool: str) -> Check | None:
    """doctor's and install's line; None when every library is there."""
    names = missing(opt)
    if not names:
        return None
    what = "A library is" if len(names) == 1 else "Libraries are"
    return Check("libraries", FIX, f"{what} missing on this computer, so the server can't start a desktop: "
                 f"{', '.join(names)}", install_command(names, tool))
