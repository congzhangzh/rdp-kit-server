"""Linux: --enable-bbr / --disable-bbr, the TCP congestion control of the session manager's client
connections (the product owner's decision, 2026-12-01; off by default until a fairness run decides).

The session manager (FreeRDP 0392c5767, next90) takes `--tcp-congestion <bbr|cubic|system>`,
default system: as root it sets TCP_CONGESTION on each client's connection before it drops its
rights, so it needs no entry in net.ipv4.tcp_allowed_congestion_control (sesman_tcp.h). A
controller the kernel hasn't is no error: the connection keeps the kernel's, and the session
manager logs "<peer>: TCP congestion control <got> (asked for <want>)". --enable-bbr adds
`--tcp-congestion bbr`; --disable-bbr leaves it out (the system's). The choice is recorded and
kept by an update. A user-unit server runs without root and can't choose per connection: install
prints the system-wide command instead.
"""

from __future__ import annotations

import re
from pathlib import Path

from rdp_kit_server import TOOL
from rdp_kit_server.checks import INFO, Check

OPTION = re.compile(r"[ \t]--tcp-congestion[ \t]+\S+")
SESMAN_BINARY = re.compile(r"\S*freerdp-shadow-sesman(?=\s|$)")
PROC = Path("/proc/sys/net/ipv4")
MISSING = ("this host's session manager can't choose the TCP congestion control (its --help has no "
           "--tcp-congestion): install a newer kit host (a newer rdp-kit-server carries it), or leave "
           "--enable-bbr out")
USER_UNIT = ("--enable-bbr: your own desktop's server runs without root and can't choose it for its "
             "connections; for the whole computer: sudo sysctl -w net.ipv4.tcp_congestion_control=bbr "
             "(at every start: echo net.ipv4.tcp_congestion_control=bbr | sudo tee "
             "/etc/sysctl.d/90-bbr.conf)")


def with_bbr(text: str, bbr: bool) -> str:
    """The session manager's unit with `--tcp-congestion bbr` just after its path, or without
    any --tcp-congestion (the system's): any earlier form taken out first, before its "--"."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("ExecStart="))
    head, sep, tail = lines[start].partition(" -- ")
    head = OPTION.sub("", head)
    if bbr:
        head = SESMAN_BINARY.sub(lambda m: f"{m[0]} --tcp-congestion bbr", head, count=1)
    lines[start] = head + sep + tail
    return "\n".join(lines)


def asks_bbr(text: str) -> bool:
    for line in text.split("\n"):
        if line.startswith("ExecStart="):
            m = re.search(r"[ \t]--tcp-congestion[ \t]+(\S+)", line.partition(" -- ")[0])
            return bool(m) and m[1] == "bbr"
    return False


def kernel(proc: Path = PROC) -> tuple[str, list[str]]:
    """(the kernel's default, the ones it has loaded) from /proc; ("", []) when they can't be read."""
    try:
        default = (proc / "tcp_congestion_control").read_text(encoding="utf-8").strip()
        loaded = (proc / "tcp_available_congestion_control").read_text(encoding="utf-8").split()
    except OSError:
        return "", []
    return default, loaded


def doctor_check(bbr: bool, proc: Path = PROC) -> Check:
    """Which controller the session manager's connections get (the release manager: doctor shows
    the controller in use)."""
    default, loaded = kernel(proc)
    system = default or "unknown"
    if not bbr:
        return Check("tcp-cc", INFO, f"TCP congestion control: the system's ({system})",
                     f"for BBR on the session manager's connections: {TOOL} install --enable-bbr")
    if "bbr" in loaded:
        return Check("tcp-cc", INFO, f"TCP congestion control: bbr for the session manager's connections "
                     f"(the system's: {system})")
    # not loaded: the connections keep the system's (sesman_tcp.h) until it is; whether the session
    # manager's own setsockopt as root loads the module isn't proven here, so the hint says load it
    return Check("tcp-cc", INFO, f"TCP congestion control: bbr asked for, but tcp_bbr isn't loaded: the "
                 f"connections get the system's ({system}) until it is",
                 "sudo modprobe tcp_bbr (at every start: echo tcp_bbr | sudo tee /etc/modules-load.d/bbr.conf)")
