"""The record of what install put where: uninstall reverses it and nothing else.

One JSON file per scope: the system one (root's or an administrator's, readable by
everyone so doctor needs no rights) and the user one (Linux's user unit). It is
written after every step, so an install that stops half way can still be undone.
"""

from __future__ import annotations

import json
import os
import shutil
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
    # where it listens (listen.py): bind and port, or a Unix socket (then those are unused);
    # a record from before 20261129.4 has neither: 127.0.0.1. bind may be several addresses joined by
    # commas (install --bind a,b); missing_address "error" is the session manager's
    # --missing-address error ("": retry, its default; a record from before it has none)
    bind: str = "127.0.0.1"
    socket: str = ""
    missing_address: str = ""
    # Linux: the server offers RDP's UDP transport (the user unit's /multitransport, the session
    # manager's own --udp), asked for by install --enable-udp and kept by an update; a record from
    # before it has none: off
    udp: bool = False
    # Linux session manager: --disable-udp was chosen (True), so --enable-quic leaves UDP off; False: it was not;
    # None: a record from before this was kept, which counts as never chosen
    udp_off: bool | None = None
    # Linux: the UDP port the server takes RDP over QUIC on (quic.py: the session manager's --quic,
    # the user unit's /quic), asked for by install --enable-quic and kept by an update; the TCP port
    # = the one port (the bare form), 3387 in an older record = the old default, which an update moves
    # to the one port; 0 = off, by default and in older records
    quic: int = 0
    # the video codecs offered and the ceiling for colour and bit depth (codecs.Video, as a dict),
    # asked for by install --enable-<codec>[=<bits>:<colour>] / --disable-<codec> and kept by an
    # update; a record from before them has none: the defaults; one with 20261201's max_chroma /
    # max_bit_depth is turned into per-codec ceilings once (codecs.of)
    video: dict = field(default_factory=dict)
    # Linux: install --enable-camera loaded v4l2loopback as "FreeRDP Camera" and made it load at
    # every boot (camera.py; its files and the group are items); off by default and in older records
    camera: bool = False
    # Linux session manager: the unit asks for BBR on the clients' connections (congestion.py; the
    # default since 20261203; before, install --enable-bbr)
    bbr: bool = False
    # Linux session manager: install --tcp-congestion's explicit choice (bbr, cubic, system); "" = none
    # given, the default (congestion.DEFAULT), and in older records
    tcp_congestion: str = ""
    # Windows: install --disable-camera turned the server's virtual camera ("FreeRDP Camera") off,
    # FREERDP_SHADOW_CAMERA_SINK=off in the service's environment (windows.py); the camera is on by
    # default there, and in older records
    camera_off: bool = False
    # Linux: install --enable-usb=<vid:pid>,… lists the client's USB devices the server may take
    # (usb.py; its files, the group and the member are items, its environment is in the unit);
    # off ([]) by default and in older records
    usb: list = field(default_factory=list)
    # Linux session manager: install --disable-prestart kept the user who installs off its pre-start list
    # (prestart.py; the line install added is an item); on by default, and in older records
    prestart_off: bool = False
    # Linux session manager: install --free-memory-after's minutes (freememory.py); 0 = off, by default and in
    # older records
    free_memory_after: int = 0
    # Linux: install --disable-web-gateway (webgateway.py), and the pages the gateway lets in ("": not chosen yet).
    # On by default, also at the first update of an older record
    web_gateway_off: bool = False
    web_gateway_origins: str = ""
    tool_version: str = __version__
    # the rdp-kit-server whose install this one updated (rollback's "the earlier version" where none
    # is kept); "" for a first install and in older records
    updated_from: str = ""
    installed: str = field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S %z"))
    # when the last update over it ran (install over an install); "" for a first install and in
    # records older than 20261203 (doctor then says no update date)
    updated: str = ""
    # what was put where, in order; uninstall undoes them last first
    items: list[dict] = field(default_factory=list)
    path: Path | None = field(default=None, repr=False, compare=False)

    def updating_to(self, server_version: str, kit_release: str) -> None:
        """An update: the server it now has, and the rdp-kit-server that put it there."""
        if self.tool_version != __version__:
            self.updated_from = self.tool_version
        self.server_version, self.kit_release, self.tool_version = server_version, kit_release, __version__
        self.updated = time.strftime("%Y-%m-%d %H:%M:%S %z")

    def history(self) -> str:
        """doctor's words for who installed it when: the first install's date, and an update's own
        date beside the rdp-kit-server that made it (not the first install's: the product owner,
        2026-12-03, "by rdp-kit-server 20261203.2 on 2026-11-29", a version that didn't exist then)."""
        first = self.installed.split(" ")[0]
        if not self.updated and not self.updated_from:  # a first install: its own rdp-kit-server, its date
            return f"by rdp-kit-server {self.tool_version}" + (f" on {first}" if first else "")
        since = f" (from {self.updated_from})" if self.updated_from else ""
        when = f" on {self.updated.split(' ')[0]}" if self.updated else ""  # older records: no date known
        made = f"updated{when} by rdp-kit-server {self.tool_version}{since}"
        return f"installed on {first}; {made}" if first else made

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
    """The record goes last, then its folder if empty (and the system folder above a record kept
    in a folder of its own, such as the camera's, when that is empty too)."""
    assert record.path
    record.path.unlink(missing_ok=True)
    folders = [record.path.parent]
    if record.path.parent.parent == system_dir():
        folders.append(system_dir())
    for folder in folders:
        try:
            folder.rmdir()
        except OSError:
            break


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


def state_items(base: Path, state: Path) -> list[tuple[str, str]]:
    """The items for a folder the server makes itself on its first start (its TLS certificate):
    the folders under `base` above it that are not there yet ("emptydir", removed only when
    empty) and the folder itself ("state", removed with what is in it). Nothing when it is
    there already: then it was not ours to remove. Recorded before the service, so uninstall,
    in reverse order, removes it once the server is stopped."""
    if state.exists():
        return []
    items = [("emptydir", str(p)) for p in reversed(state.parents) if base in p.parents and not p.exists()]
    return [*items, ("state", str(state))]


# what the server makes in its folder: its TLS certificate on its first start (FreeRDP's
# shadow_server.c, CertificateFile and PrivateKeyFile), and since FreeRDP release-20261205.2 (kit
# 20261205.3) the quality floor's verdicts on the GPU's encoders (shadow_encode_floor.c,
# floor_saved_path: <config>/shadow/encode-floor.txt, the same folder on Linux, Windows and macOS).
# Since FreeRDP release-20261225.3 (kit 20261225.3) also .lock, empty: two first starts at once make one
# pair only (shadow_cert_pair.c).
# Anything else there is not ours: shadow.conf is its administrator's own settings (the USB switch,
# the camera, PipeWire).
SERVER_MADE = ("shadow.crt", "shadow.key", "encode-floor.txt", ".lock")
# and since FreeRDP release-20261206.5 (kit 20261206.5) its WebTransport certificates, a year ahead, with
# their hashes (shadow_quic_wt_certs: <config>/shadow/webtransport/): a folder only the server writes.
SERVER_MADE_DIRS = ("webtransport",)


def remove_state(kind: str, path: Path) -> bool:
    """Undo an "emptydir" or "state" item; True when the folder is gone. A "state" folder
    loses only the server's certificate; it goes only when nothing else is left in it."""
    if kind == "state":
        for name in SERVER_MADE:
            (path / name).unlink(missing_ok=True)
        for name in SERVER_MADE_DIRS:
            shutil.rmtree(path / name, ignore_errors=True)
    try:
        path.rmdir()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def undo_state(kind: str, path: Path) -> str | None:
    """remove_state, and the line to say about it (None: nothing to say)."""
    if remove_state(kind, path):
        return f"== removed {path} (the server's own certificate)" if kind == "state" else None
    if kind != "state":
        return None
    left = ", ".join(sorted(p.name for p in path.iterdir()))
    return f"   kept {path}: {left} (yours; the server's certificate removed)"
