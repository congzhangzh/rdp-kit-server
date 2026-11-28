"""The server this wheel carries (scripts/bundle_server.py put it in server/)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

# RDP_KIT_SERVER_BUNDLE: an unpacked kit host archive to use instead (tests, development)
SERVER = Path(os.environ.get("RDP_KIT_SERVER_BUNDLE") or Path(__file__).parent / "server")
VERSION = re.compile(r"\b(\d{8}\.\d+)\b")


@dataclass
class Server:
    path: Path
    version: str  # FreeRDP's, from MANIFEST's first line: 20261128.2
    kit_release: str  # the kit release that shipped it: 20261128.1
    archive: str  # the kit's file name


def manifest_version(folder: Path) -> str | None:
    """The server version in MANIFEST's first line, None without one."""
    try:
        first = (folder / "MANIFEST").read_text(encoding="utf-8", errors="replace").splitlines()[0]
    except (OSError, IndexError):
        return None
    match = VERSION.search(first)
    return match[1] if match else None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def bundled() -> Server | None:
    """The bundled server, None when this is the plain wheel (no server for this platform)."""
    version = manifest_version(SERVER)
    if not version:
        return None
    return Server(SERVER, version, _read(SERVER / "KIT_RELEASE") or "?", _read(SERVER / "ARCHIVE"))
