"""Where the server listens: an address and a port (127.0.0.1:3388 by default), or, for the
Linux session manager, a Unix socket (access by its file permissions: root and one group).

Boss Cong's design (2026-11-29): install --socket | --bind --port, 127.0.0.1:3388 by default;
doctor accepts any of them and warns only when the listener is not local, i.e. neither a
loopback address (127.0.0.1, ::1) nor a socket.
"""

from __future__ import annotations

import errno
import ipaddress
import os
import posixpath
import socket
import stat
from dataclasses import dataclass

from rdp_kit_server import DEFAULT_PORT

DEFAULT_BIND = "127.0.0.1"
# the session manager's runtime folder (systemd's RuntimeDirectory=freerdp-sesman, mode 0755:
# users must pass through it to reach the socket); freerdp-shadow-sesman does not make it
DEFAULT_SOCKET = "/run/freerdp-sesman/sesman.socket"
SOCKET_DIR = posixpath.dirname(DEFAULT_SOCKET)  # the folder systemd makes for the unit
# who may connect to the socket (0660 root:<group>): the installing user is put in it
SOCKET_GROUP = "freerdp-sesman"
SUN_PATH_MAX = 107  # sockaddr_un.sun_path is 108 bytes on Linux, with its NUL


class ListenError(ValueError):
    """The options do not make a listener; the message says why."""


@dataclass(frozen=True)
class Listen:
    bind: str = DEFAULT_BIND
    port: int = DEFAULT_PORT
    socket: str = ""  # a path: then bind and port are not used

    def text(self) -> str:
        if self.socket:
            return self.socket
        return f"[{self.bind}]:{self.port}" if ":" in self.bind else f"{self.bind}:{self.port}"

    def local(self) -> bool:
        """Only this computer reaches it: a socket, or a loopback address."""
        return bool(self.socket) or ipaddress.ip_address(self.bind).is_loopback

    def probe_host(self) -> str:
        """The address to connect to from this computer: 0.0.0.0 and :: listen on loopback too."""
        if self.bind == "0.0.0.0":
            return "127.0.0.1"
        if self.bind == "::":
            return "::1"
        return self.bind

    def ssh_target(self) -> str:
        """What ssh -L 13388:<this> forwards to on the server's side."""
        if self.socket:
            return self.socket
        host = self.probe_host()
        return f"[{host}]:{self.port}" if ":" in host else f"{host}:{self.port}"

    def inner_args(self) -> list[str]:
        if self.socket:
            return ["--socket", self.socket]
        return ["--bind", self.bind, "--port", str(self.port)]


def from_options(bind: str | None, port: int | None, sock: str | None) -> Listen | None:
    """The listener the options ask for; None when they ask for none (then an update keeps the
    one it has, a first install takes 127.0.0.1:3388)."""
    if sock is not None:
        if bind is not None or port is not None:
            raise ListenError("--socket listens on a socket instead of an address and a port: "
                              "give --socket, or --bind/--port, not both")
        return Listen(socket=check_socket_path(sock))
    if bind is None and port is None:
        return None
    port = DEFAULT_PORT if port is None else port
    if port == 3389 or not 1 <= port <= 65535:
        raise ListenError("--port: 3389 stays free for the system's own RDP servers; "
                          "choose another (3388 is the kit's)")
    return Listen(bind=check_bind(DEFAULT_BIND if bind is None else bind), port=port)


def check_bind(bind: str) -> str:
    try:
        return str(ipaddress.ip_address(bind.strip("[]")))
    except ValueError as e:
        raise ListenError(f"--bind {bind}: an IP address (127.0.0.1, ::1, 0.0.0.0, or one of this "
                          "computer's), not a name") from e


def check_socket_path(path: str) -> str:
    if not path.startswith("/"):
        raise ListenError(f"--socket {path}: a full path, e.g. {DEFAULT_SOCKET}")
    if any(c.isspace() for c in path) or any(c in path for c in "%\"'\\$;"):
        raise ListenError(f"--socket {path}: no spaces, quotes or % in the path "
                          "(it goes into a systemd unit as is)")
    if len(os.fsencode(path)) > SUN_PATH_MAX:
        raise ListenError(f"--socket {path}: longer than a socket path can be "
                          f"({SUN_PATH_MAX} bytes)")
    return posixpath.normpath(path)  # a Linux path, also when checked elsewhere


# --- is anything there ---------------------------------------------------------------------

ANSWERS, REFUSED, DENIED, MISSING, NOT_A_SOCKET = "answers", "refused", "denied", "missing", "file"


def probe_socket(path: str, timeout: float = 1.0) -> str:
    """What a connect to the socket at path finds: ANSWERS, REFUSED (a socket nobody serves: a
    stale one), DENIED (its permissions keep this user out), MISSING, or NOT_A_SOCKET."""
    try:
        if not stat.S_ISSOCK(os.stat(path).st_mode):
            return NOT_A_SOCKET
    except FileNotFoundError:
        return MISSING
    except PermissionError:
        return DENIED
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            s.connect(path)
        except PermissionError:
            return DENIED
        except OSError as e:
            if e.errno in (errno.EACCES, errno.EPERM):
                return DENIED
            return REFUSED
    return ANSWERS


def of(record) -> Listen:
    """The listener a record says (one from before --bind/--socket: 127.0.0.1 and its port)."""
    if getattr(record, "socket", ""):
        return Listen(socket=record.socket)
    return Listen(bind=getattr(record, "bind", "") or DEFAULT_BIND, port=record.port)


def store(record, listen: Listen) -> None:
    record.bind, record.port, record.socket = (
        (DEFAULT_BIND, DEFAULT_PORT, listen.socket) if listen.socket
        else (listen.bind, listen.port, ""))


def udp_checks(where: Listen, on: bool) -> list:
    """doctor's UDP lines, the same on every system: off, or where it's offered, with a warning
    when no client can get it (UDP never crosses an SSH tunnel: ssh -L forwards TCP only)."""
    from rdp_kit_server.checks import OFF, OK, WARN, Check

    if not on:
        return [Check("udp", OFF, "UDP: off")]
    checks = [Check("udp", OK, f'UDP offered on {where.text()} (for clients that tick "Use UDP")')]
    if where.local():
        checks.append(Check("udp-tunnel", WARN, "UDP can't cross an SSH tunnel (ssh -L), so clients on the "
                            "tunnel stay on TCP. For UDP, bind an address they reach directly (your mesh)",
                            "uvx rdp-kit-server install --bind <mesh address>"))
    return checks
