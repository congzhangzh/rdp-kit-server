"""The record of what install put where: uninstall reverses it and nothing else.

One JSON file per scope: the system one (root's or an administrator's, readable by
everyone so doctor needs no rights) and the user one (Linux's user unit). It is
written after every step, so an install that stops half way can still be undone.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from rdp_kit_server import __version__

# A folder install made carries this file: uninstall removes a folder only with it.
MARKER = ".rdp-kit-server"


def system_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "rdp-kit-server"
    if sys.platform == "darwin":
        return Path("/Library/Application Support/rdp-kit-server")
    return Path("/var/lib/rdp-kit-server")


def user_dir() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "rdp-kit-server"


@dataclass
class Record:
    mode: str  # linux: sesman | user-unit; windows: service; macos: daemon
    port: int
    server_version: str
    kit_release: str
    tool_version: str = __version__
    installed: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S %z"))
    # what was put where, in order; uninstall undoes them last first
    items: list[dict] = field(default_factory=list)
    path: Path | None = field(default=None, repr=False, compare=False)

    def add(self, kind: str, **what) -> None:
        self.items.append({"kind": kind, **what})
        self.save()

    def save(self) -> None:
        assert self.path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {k: v for k, v in asdict(self).items() if k != "path"}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if sys.platform != "win32":
            os.chmod(tmp, 0o644)
        os.replace(tmp, self.path)


def path_in(folder: Path) -> Path:
    return folder / "install.json"


def load(folder: Path) -> Record | None:
    path = path_in(folder)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise SystemExit(f"rdp-kit-server: cannot read its record {path}: {e}") from e
    fields = {k: data[k] for k in Record.__dataclass_fields__ if k in data and k != "path"}
    return Record(**fields, path=path)


def new(folder: Path, **fields) -> Record:
    return Record(**fields, path=path_in(folder))


def remove(record: Record) -> None:
    """The record goes last, then its folder if empty."""
    assert record.path
    record.path.unlink(missing_ok=True)
    try:
        record.path.parent.rmdir()
    except OSError:
        pass


def find() -> list[Record]:
    """Every record on this computer that this user can read: the system's, the user's."""
    found = []
    for folder in (system_dir(), user_dir()):
        try:
            record = load(folder)
        except SystemExit:
            continue
        if record:
            found.append(record)
    return found
