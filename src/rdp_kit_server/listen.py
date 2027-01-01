"""Where the server listens: an address and a port (127.0.0.1:3388 by default), or, for the
Linux session manager, a Unix socket (access by its file permissions: root and one group).

The owner's design (2026-11-29): install --socket | --bind --port, 127.0.0.1:3388 by default;
doctor accepts any of them and warns only when the listener is not local, i.e. neither a
loopback address (127.0.0.1, ::1) nor a socket.

Several addresses (plan-sesman-multi-bind step c, the owner's yes, 2026-12-02): --bind a,b,… (up to
5, one port), the same list the session manager's --bind and the shadow's /bind-address take
(listener.h: at most 5 sockets). bind keeps them as one comma-joined string, so the record's format
stays as it was and one address is byte-identical to before. The shadow server's UDP needs nothing
more: it answers on the TCP address each client reached (multitransport_server.c). --missing-address
(the session manager only): an address not there yet at start is retried every 5 s (the default) or
refuses the start (error).
"""

from __future__ import annotations

import errno
import ipaddress
import os
import posixpath
import socket
import stat
from dataclasses import dataclass

from rdp_kit_server import DEFAULT_PORT, TOOL

DEFAULT_BIND = "127.0.0.1"
# the session manager's runtime folder (systemd's RuntimeDirectory=freerdp-sesman, mode 0755:
# users must pass through it to reach the socket); freerdp-shadow-sesman does not make it
DEFAULT_SOCKET = "/run/freerdp-sesman/sesman.socket"
SOCKET_DIR = posixpath.dirname(DEFAULT_SOCKET)  # the folder systemd makes for the unit
# who may connect to the socket (0660 root:<group>): the installing user is put in it
SOCKET_GROUP = "freerdp-sesman"
SUN_PATH_MAX = 107  # sockaddr_un.sun_path is 108 bytes on Linux, with its NUL
MAX_BINDS = 5  # FreeRDP listener.h: at most 5 sockets; the session manager takes the same
EVERY = ("0.0.0.0", "::")
MISSING_CHOICES = ("retry", "error")  # the session manager's --missing-address; retry is its default


class ListenError(ValueError):
    """The options do not make a listener; the message says why."""


def bracketed(address: str) -> str:
    """IPv6 in brackets (in a list, or when a port follows: the product owner's joining rule)."""
    return f"[{address}]" if ":" in address else address


def joined(items: list[str]) -> str:
    """`A`, `A and B`, `A, B and C` (the product owner's words)."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


@dataclass(frozen=True)
class Listen:
    bind: str = DEFAULT_BIND  # one address, or several joined by commas (check_bind's form)
    port: int = DEFAULT_PORT
    socket: str = ""  # a path: then bind and port are not used
    missing: str = ""  # "error": the session manager refuses to start without every address ("": retry)

    @property
    def binds(self) -> tuple[str, ...]:
        return tuple(self.bind.split(","))

    def server_list(self) -> str:
        """The list the server takes (sesman --bind, the shadow's /bind-address): one address as it
        always was; several joined by commas, IPv6 in brackets (FreeRDP's list form)."""
        return self.bind if len(self.binds) == 1 else ",".join(bracketed(b) for b in self.binds)

    def text(self) -> str:
        """`127.0.0.1:3388`, or `127.0.0.1:3388 and [::1]:3388` (the session manager's own words)."""
        if self.socket:
            return self.socket
        return joined([f"{bracketed(b)}:{self.port}" for b in self.binds])

    def addresses(self) -> str:
        """`127.0.0.1`, `127.0.0.1 and 192.0.2.20`, IPv6 in brackets in a list."""
        return self.bind if len(self.binds) == 1 else joined([bracketed(b) for b in self.binds])

    def reachable(self) -> tuple[str, ...]:
        """The addresses other computers can reach: every one that isn't loopback."""
        return () if self.socket else tuple(b for b in self.binds if not ipaddress.ip_address(b).is_loopback)

    def local(self) -> bool:
        """Only this computer reaches it: a socket, or loopback addresses only."""
        return not self.reachable()

    def probe_host(self) -> str:
        """The addresses to connect to from this computer, joined by commas (util.listens tries
        each; loopback first): 0.0.0.0 and :: listen on loopback too."""
        hosts = [{"0.0.0.0": "127.0.0.1", "::": "::1"}.get(b, b) for b in self.binds]
        return ",".join(sorted(hosts, key=lambda h: not ipaddress.ip_address(h).is_loopback))

    def ssh_target(self) -> str:
        """What ssh -L 13388:<this> forwards to on the server's side: a loopback address first."""
        if self.socket:
            return self.socket
        return f"{bracketed(self.probe_host().split(',')[0])}:{self.port}"

    def inner_args(self) -> list[str]:
        if self.socket:
            return ["--socket", self.socket]
        return ["--bind", self.bind, "--port", str(self.port),
                *(["--missing-address", self.missing] if self.missing else [])]


def from_options(bind: str | None, port: int | None, sock: str | None,
                 missing: str | None = None, had: Listen | None = None) -> Listen | None:
    """The listener the options ask for; None when they ask for none (then an update keeps the
    one it has, a first install takes 127.0.0.1:3388). had: where the server listens now; --bind alone
    keeps its port and --port alone its addresses, as every other setting stays (a first install, or a
    server on a socket, has neither: the defaults). missing (--missing-address) alone is joined to the
    kept listener by the caller, which knows it."""
    if sock is not None:
        if bind is not None or port is not None:
            raise ListenError("--socket listens on a socket instead of an address and a port: "
                              "give --socket, or --bind/--port, not both")
        if missing is not None:
            raise ListenError(MISSING_SOCKET)
        return Listen(socket=check_socket_path(sock))
    if bind is None and port is None:
        return None
    if had is None or had.socket:
        had = Listen()
    port = had.port if port is None else port
    if port == 3389 or not 1 <= port <= 65535:
        raise ListenError("--port: 3389 stays free for the system's own RDP servers; "
                          "choose another (3388 is the kit's)")
    return Listen(bind=check_bind(had.bind if bind is None else bind), port=port,
                  missing=missing_value(missing))


MISSING_NOT_HERE = ("--missing-address is for the Linux session manager: here the server needs every address "
                    "at start")  # the product owner's words
MISSING_SOCKET = ("--missing-address works with --bind addresses; a socket (--socket) is a file that is always "
                  "there: leave --missing-address out")  # the product owner's words


def missing_value(missing: str | None) -> str:
    """What the record and the unit keep: "error", or "" for retry (the session manager's default,
    so a unit without the switch stays byte-identical)."""
    return "error" if missing == "error" else ""


def check_bind(bind: str) -> str:
    """One address or a comma list, each canonical (IPv6 without brackets), refused with the
    product owner's words: more than 5, one listed twice, 0.0.0.0/:: with others, not an address."""
    words = [w.strip() for w in bind.split(",")]
    addresses = []
    for word in words:
        try:
            addresses.append(str(ipaddress.ip_address(word.removeprefix("[").removesuffix("]"))))
        except ValueError as e:
            raise ListenError(f"--bind: {word or bind} is not an IP address (IPv6 may be written with or "
                              "without brackets)") from e
    if len(addresses) > MAX_BINDS:
        raise ListenError(f"--bind: at most {MAX_BINDS} addresses (the server opens one socket per address)")
    for i, address in enumerate(addresses):
        if address in addresses[:i]:
            raise ListenError(f"--bind: {address} is listed twice")
    if len(addresses) > 1 and any(a in EVERY for a in addresses):
        every = next(a for a in addresses if a in EVERY)
        raise ListenError(f"--bind: {every} already means every address: give it alone, or list the "
                          "addresses you want")
    return ",".join(addresses)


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
    return Listen(bind=getattr(record, "bind", "") or DEFAULT_BIND, port=record.port,
                  missing=getattr(record, "missing_address", ""))


def store(record, listen: Listen) -> None:
    record.bind, record.port, record.socket = (
        (DEFAULT_BIND, DEFAULT_PORT, listen.socket) if listen.socket
        else (listen.bind, listen.port, ""))
    record.missing_address = "" if listen.socket else listen.missing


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
                            f"{TOOL} install --bind <mesh address>"))
    return checks
