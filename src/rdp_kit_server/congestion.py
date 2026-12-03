"""Linux: --tcp-congestion bbr|cubic|system, the TCP congestion control of the session manager's
client connections. BBR by default (Boss Cong's UX-first rule, now for TCP too, 2026-12-03; it
replaces the product owner's 2026-12-01 "the system's by default, --enable-bbr to opt in"); the
trade-off is TRADE_OFF, in install's help and the notes.

The session manager (FreeRDP 0392c5767, next90) takes `--tcp-congestion <bbr|cubic|system>`,
default system: as root it sets TCP_CONGESTION on each client's connection before it drops its
rights, so it needs no entry in net.ipv4.tcp_allowed_congestion_control (sesman_tcp.h). A
controller the kernel hasn't is no error: the connection keeps the kernel's, and the session
manager logs "<peer>: TCP congestion control <got> (asked for <want>)". bbr and cubic put
`--tcp-congestion <name>` in the unit; system leaves it out (the computer's own).

The record keeps the explicit choice (tcp_congestion; "" = none: the default) and, as before, bbr
= what the unit asks for. A record from before 20261203 has only bbr, and bbr: false was also its
default, so "never chose" can't be told from --disable-bbr: such an update takes the new default
(the release manager, 2026-12-03) and says so. --enable-bbr / --disable-bbr are gone, refused with
the new form (one name, no alias). A session manager without --tcp-congestion (an old kit host):
an explicit choice is refused; the default falls back to the system's, with a note. A user-unit
server runs without root and can't choose per connection: an explicit choice prints the
system-wide command instead; the default says nothing there.
"""

from __future__ import annotations

import re
from pathlib import Path

from rdp_kit_server import TOOL
from rdp_kit_server.checks import INFO, Check

CHOICES = ("bbr", "cubic", "system")
DEFAULT = "bbr"
OPTION = re.compile(r"[ \t]--tcp-congestion[ \t]+\S+")
SESMAN_BINARY = re.compile(r"\S*freerdp-shadow-sesman(?=\s|$)")
PROC = Path("/proc/sys/net/ipv4")
# Boss Cong's trade-off, in one line (the release manager's brief, 2026-12-03; cubic and system told apart
# after the product owner's check of 20261203.1)
TRADE_OFF = ("BBR keeps the picture smooth on a lossy link (Wi-Fi, mobile, long distance); on a slow link "
             "shared with others' downloads it takes most of it, there --tcp-congestion cubic leaves them room; "
             "system uses the computer's own setting (CUBIC on most Linux; sysctl net.ipv4.tcp_congestion_control "
             "shows it)")
OWN_BBR = "TCP congestion control: BBR (the computer's own default)"
GONE = {"--enable-bbr": "--enable-bbr is now --tcp-congestion bbr",
        "--disable-bbr": "--disable-bbr is now --tcp-congestion system"}
MISSING = ("this host's session manager can't choose the TCP congestion control (its --help has no "
           "--tcp-congestion): install a newer kit host (a newer rdp-kit-server carries it), or leave "
           "--tcp-congestion out")
FALLBACK = ("TCP congestion control: the system's: this host's session manager can't choose it (its --help "
            "has no --tcp-congestion); a newer kit host can")
ELSEWHERE = "--tcp-congestion is for Linux's session manager"
NOTHING_ELSEWHERE = ("--tcp-congestion system: nothing to change: rdp-kit-server sets the TCP congestion control "
                     "only for Linux's session manager")


def user_unit(name: str) -> str:
    """An explicit bbr or cubic for a user unit: its server can't choose per connection."""
    return (f"--tcp-congestion {name}: your own desktop's server runs without root and can't choose it for its "
            f"connections; for the whole computer: sudo sysctl -w net.ipv4.tcp_congestion_control={name} "
            f"(at every start: echo net.ipv4.tcp_congestion_control={name} | sudo tee "
            f"/etc/sysctl.d/90-{name}.conf)")


def with_cc(text: str, name: str) -> str:
    """The session manager's unit with `--tcp-congestion <name>` just after its path (bbr, cubic),
    or without any --tcp-congestion (system): any earlier form taken out first, before its "--"."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("ExecStart="))
    head, sep, tail = lines[start].partition(" -- ")
    head = OPTION.sub("", head)
    if name != "system":
        head = SESMAN_BINARY.sub(lambda m: f"{m[0]} --tcp-congestion {name}", head, count=1)
    lines[start] = head + sep + tail
    return "\n".join(lines)


def asked(text: str) -> str:
    """What the unit's session manager asks for: its --tcp-congestion, or system without one."""
    for line in text.split("\n"):
        if line.startswith("ExecStart="):
            m = re.search(r"[ \t]--tcp-congestion[ \t]+(\S+)", line.partition(" -- ")[0])
            return m[1] if m else "system"
    return "system"


def had(record) -> str:
    """What a record's session manager asked for: its explicit choice, else its bbr flag."""
    return getattr(record, "tcp_congestion", "") or ("bbr" if record.bbr else "system")


def name_of(name: str) -> str:
    return "the system's" if name == "system" else name


def now_line(name: str, by_default: bool) -> str:
    """An update's line when the controller changes; by default: how to go back."""
    if name == "system":
        return "== TCP congestion control: the system's now"
    return (f"== TCP congestion control: {name} for the clients' connections now"
            + (" (--tcp-congestion system goes back)" if by_default else ""))


def kernel(proc: Path = PROC) -> tuple[str, list[str]]:
    """(the kernel's default, the ones it has loaded) from /proc; ("", []) when they can't be read."""
    try:
        default = (proc / "tcp_congestion_control").read_text(encoding="utf-8").strip()
        loaded = (proc / "tcp_available_congestion_control").read_text(encoding="utf-8").split()
    except OSError:
        return "", []
    return default, loaded


def doctor_check(name: str, chosen: str = "", proc: Path = PROC) -> Check:
    """Which controller the session manager's connections get (the release manager: doctor shows
    the controller in use). chosen: the record's explicit choice ("" = the default). The system's on
    a computer whose own default is BBR already: said so, no hint (the release manager, 2026-12-03)."""
    default, loaded = kernel(proc)
    system = default or "unknown"
    if name == "system":
        if default == "bbr":
            return Check("tcp-cc", INFO, OWN_BBR)
        # a plain install sets BBR unless --tcp-congestion system was chosen: an update keeps that choice
        how = (f"{TOOL} install --tcp-congestion bbr" if chosen == "system"
               else f"a plain install sets it: {TOOL} install")
        return Check("tcp-cc", INFO, f"TCP congestion control: the system's ({system})",
                     f"for BBR on the session manager's connections, {how}")
    if name in loaded:
        return Check("tcp-cc", INFO, f"TCP congestion control: {name} for the session manager's connections "
                     f"(the system's: {system})")
    # not loaded: the connections keep the system's (sesman_tcp.h) until it is; whether the session
    # manager's own setsockopt as root loads the module isn't proven here, so the hint says load it
    return Check("tcp-cc", INFO, f"TCP congestion control: {name} asked for, but tcp_{name} isn't loaded: the "
                 f"connections get the system's ({system}) until it is",
                 f"sudo modprobe tcp_{name} (at every start: echo tcp_{name} | sudo tee "
                 f"/etc/modules-load.d/{name}.conf)")
