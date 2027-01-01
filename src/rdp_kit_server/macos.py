"""macOS: the kit's daemon mode, by its own install-daemon.sh and uninstall-daemon.sh.

A root LaunchDaemon (the server) and a LaunchAgent in every session and at the login
window (the capture and the input); the app goes to /Applications/FreeRDP-Shadow.app.
The app is signed with a Developer ID; an update from an older, ad hoc signed install asks
once more for the grants (the name changed with the signature). The ids moved with that
signature, org.freerdp.shadow -> io.github.congzhangzh.freerdp-shadow: the kit's
install-daemon.sh moves an older install (its daemon and agent) to the new names, and its
uninstall-daemon.sh removes both; here the precheck and doctor know both.
"""

from __future__ import annotations

import os
import platform
import re
from dataclasses import dataclass
from pathlib import Path

from rdp_kit_server import TOOL, certpair, codecs, direct, previous, settings
from rdp_kit_server import listen as lis
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server
from rdp_kit_server.checks import FIX, INFO, OFF, OK, Check
from rdp_kit_server.util import Stop, listens, run, say, wait_listens

APP = Path("/Applications/FreeRDP-Shadow.app")
ID = "io.github.congzhangzh.freerdp-shadow"
DAEMON = f"{ID}.daemon"
AGENT = f"{ID}.agent"
DAEMON_PLIST = Path(f"/Library/LaunchDaemons/{DAEMON}.plist")
AGENT_PLIST = Path(f"/Library/LaunchAgents/{AGENT}.plist")
# the ids before the move (kit releases until 2026-11-29; rdp-kit-server 20261129.1 installed them)
LEGACY = "org.freerdp.shadow"
LEGACY_DAEMON = f"{LEGACY}.daemon"
LEGACY_DAEMON_PLIST = Path(f"/Library/LaunchDaemons/{LEGACY_DAEMON}.plist")
LEGACY_AGENT_PLIST = Path(f"/Library/LaunchAgents/{LEGACY}.agent.plist")
LOGS = Path("/var/log/freerdp-shadow")
# the daemon's program, the one that accepts the connections
SERVER_BINARY = APP / "Contents" / "MacOS" / "freerdp-shadow-cli"
# macOS's Application Firewall (System Settings > Network > Firewall; off by default) allows or
# blocks programs, not ports. --open-firewall (never by default) adds the server and unblocks
# it; uninstall removes it. The pf packet filter is left alone.
SOCKETFILTERFW = "/usr/libexec/ApplicationFirewall/socketfilterfw"
GRANTS = ("System Settings > Privacy & Security > Screen & System Audio Recording and Accessibility: "
          "allow FreeRDP Shadow (+, then Command-Shift-G: "
          f"{APP}/Contents/MacOS/freerdp-shadow-agent), then: "
          f"launchctl kickstart -k gui/$(id -u)/{AGENT} "
          "(if an old FreeRDP Shadow entry is listed, remove it with − first)")


def established_on(port: int, netstat: str | None = None) -> bool:
    """A TCP connection is established on this local port (macOS netstat writes 127.0.0.1.3388)."""
    if netstat is None:
        netstat = run(["netstat", "-an", "-p", "tcp"], check=False, quiet=True).stdout
    for line in netstat.splitlines():
        fields = line.split()
        if len(fields) >= 6 and fields[0].startswith("tcp") and fields[-1] == "ESTABLISHED" and \
                fields[3].rsplit(".", 1)[-1] == str(port):
            return True
    return False


def _bundle_id(app: Path) -> str:
    out = run(["/usr/libexec/PlistBuddy", "-c", "Print :CFBundleIdentifier", str(app / "Contents" / "Info.plist")],
              check=False, quiet=True)
    return out.stdout.strip() if out.returncode == 0 else ""


def _plist_port(plist: Path) -> int:
    out = run(["/usr/libexec/PlistBuddy", "-c", "Print :ProgramArguments", str(plist)], check=False, quiet=True)
    found = [int(m) for m in re.findall(r"/port:(\d+)", out.stdout)]
    return found[-1] if found else 3388


def take_over(found: list[Path]) -> list[Path]:
    """The kit's own daemon mode, installed by hand (the kit's ids, or its app): the kit's
    install-daemon.sh, which runs next, stops it and puts this release's in its place, so here
    only the checks: it is the kit's, and no client is connected (the release manager,
    2026-12-01: never a live session). Anything else is refused with the exact commands."""
    if APP in found and _bundle_id(APP) not in (ID, LEGACY):
        raise Stop(foreign_install(APP))
    plist = next((p for p in (DAEMON_PLIST, LEGACY_DAEMON_PLIST) if p in found), None)
    port = _plist_port(plist) if plist else 3388
    if established_on(port):
        raise Stop(f"the kit's own FreeRDP Shadow, installed here by hand, has a client connected on port {port}: "
                   "disconnect, then run install again (it replaces that server then)")
    return found


def foreign_install(there: Path) -> str:
    """The refusal for a kit install rdp-kit-server didn't make, with the exact commands: the app's
    own uninstaller when it has one, else what it would do (stop the jobs, remove them and the app)."""
    script = APP / "Contents" / "Resources" / "uninstall-daemon.sh"
    head = (f"{there} is there, but rdp-kit-server did not install it (an install by hand from the kit). "
            "Remove it first, in Terminal:\n")
    if script.exists():
        return head + f"  sudo bash {script} --app\nthen run: {TOOL} install"
    jobs = [p for p in (DAEMON_PLIST, LEGACY_DAEMON_PLIST) if p.exists()]
    agents = [p for p in (AGENT_PLIST, LEGACY_AGENT_PLIST) if p.exists()]
    lines = [f"  sudo launchctl bootout system/{p.stem}" for p in jobs]
    lines += [f"  launchctl bootout gui/$(id -u)/{p.stem}" for p in agents]
    files = " ".join(f"'{p}'" for p in [*jobs, *agents])
    if files:
        lines.append(f"  sudo rm -f {files}")
    if APP.exists():
        lines.append(f"  sudo rm -rf '{APP}'")
    return head + "\n".join(lines) + f"\nthen run: {TOOL} install"


PANES = (("Screen & System Audio Recording",
          "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"),
         ("Accessibility", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"))


def at_this_mac(env: dict | None = None, console_owner: str | None = None, me: str | None = None) -> bool:
    """A person sits at this Mac as this user: not over SSH, not in CI, and this user owns the
    screen (the console). Only then does install open System Settings (the release manager,
    2026-12-01); otherwise it prints the steps."""
    import getpass
    import os

    env = os.environ if env is None else env
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY") or env.get("CI"):
        return False
    if console_owner is None:
        out = run(["stat", "-f%Su", "/dev/console"], check=False, quiet=True)
        console_owner = out.stdout.strip()
    return bool(console_owner) and console_owner == (me or getpass.getuser())


def after_install(record: rec.Record, wait: float = 10.0) -> None:
    """C11: run as the user who installed, after the part with root rights. The daemon opens its
    port only once the agent has its grants, so a port that answers needs nothing. Otherwise:
    at the Mac, System Settings opens at each pane once; elsewhere, the exact steps."""
    import time

    where = lis.of(record)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if listens(record.port, host=where.probe_host()):
            return
        time.sleep(1)
    say("The server waits for two permissions: Screen & System Audio Recording, and Accessibility.")
    if at_this_mac():
        for name, url in PANES:
            say(f"== opening System Settings at {name}: allow FreeRDP Shadow there")
            run(["open", url], check=False, quiet=True)
        say(f"Then: launchctl kickstart -k gui/$(id -u)/{AGENT}")
    else:
        say(f"At this Mac: {GRANTS}")


def cert_folder(mode: str, user: str | None = None) -> tuple[Path | None, bool]:
    """The daemon's server runs as root: the certificate and key are in root's home, for root's eyes only."""
    return shadow_dir(), certpair.is_root()


def record_dir(mode: str) -> Path:
    return rec.system_dir()


def needs_admin(mode: str) -> bool:
    return True


def why_admin(mode: str, port: int, headless_user: str | None) -> list[str]:
    return [f"copy the server to {APP}", f"add the daemon {DAEMON} and its agent {AGENT}",
            "keep a record of what it added (so uninstall removes exactly that)"]

@dataclass
class Plan:
    """What install would do here, decided before anything changes (see linux.Plan)."""
    mode: str
    folder: Path
    server: Server
    old: rec.Record | None
    found: list[Path]
    listen: lis.Listen
    udp: bool
    chosen: codecs.Video
    firewall: bool | None
    clients: int
    unchanged: bool = False  # nothing would change: install says so and restarts nothing
    quic: direct.Direct = direct.OFF


def plan(mode: str, port: int, server: Server, headless_user: str | None = None,
         for_user: str | None = None, video: dict | None = None, listen: lis.Listen | None = None,
         udp: bool | None = None, firewall: bool | None = None, quic: int | None = None,
         web_origins: str | None = None, web_host: str | None = None) -> Plan:
    """listen: --bind/--port (None: an update keeps its own); udp: --enable-udp/--disable-udp,
    None keeps; firewall: --open-firewall (True) lets the server through the Application Firewall;
    quic, web_origins, web_host: direct.choose. Read-only: every refusal comes from here."""
    folder = record_dir(mode)
    old = rec.load(folder)
    certpair.stop_install(*cert_folder(mode))
    chosen = codecs.merged(codecs.of(old) if old else None, video or {})
    listen = listen or (lis.of(old) if old else lis.Listen(port=port))
    udp = (old.udp if old else False) if udp is None else udp
    found: list[Path] = []
    if not old:
        found = [p for p in (APP, DAEMON_PLIST, AGENT_PLIST, LEGACY_DAEMON_PLIST, LEGACY_AGENT_PLIST)
                 if p.exists()]
        if not found and listens(listen.port, host=listen.probe_host()):
            raise Stop(f"something already listens on {listen.text()}. Stop it, or choose another "
                       f"port: {TOOL} install --port <port> (never 3389)")
    quic_on = direct.choose(old, plist_arguments() if old else None, listen,
                            server.path / APP.name / "Contents" / "MacOS" / "freerdp-shadow-cli",
                            quic, web_origins, web_host)
    unchanged = bool(old) and previous.same_server(old, server, APP, server.path / APP.name) \
        and _same_arguments(listen, chosen, udp, quic_on) and lis.of(old) == listen and old.udp == udp \
        and old.quic == quic_on.port \
        and codecs.of(old) == chosen \
        and not (firewall and not any(i["kind"] == "appfirewall" for i in old.items)) and running()
    return Plan(mode, folder, server, old, found, listen, udp, chosen, firewall,
                connected_count(lis.of(old).port) if old and not unchanged else 0, unchanged, quic_on)


def status(record: rec.Record) -> tuple[bool, list[str]]:
    where = lis.of(record)
    up = running()
    return up, previous.status_lines(record, up, up and listens(where.port, host=where.probe_host()),
                                     clients(record), "macos")


def clients(record: rec.Record) -> previous.Clients:
    """The clients connected now; those over QUIC can't be counted here yet."""
    return previous.Clients(connected_count(lis.of(record).port), unsure=bool(record.quic) and running())


restart_clients = clients


def restart(record: rec.Record) -> None:
    """restart: the LaunchDaemon's server again (launchctl kickstart -k: stopped, then started)."""
    where = lis.of(record)
    say(f"== restarting {DAEMON}")
    if not _loaded(f"system/{DAEMON}") and DAEMON_PLIST.exists():  # doctor's fix for a daemon not loaded
        run(["launchctl", "bootstrap", "system", str(DAEMON_PLIST)], check=False)
    run(["launchctl", "kickstart", "-k", f"system/{DAEMON}"])
    if not wait_listens(where.port, 20, host=where.probe_host()):
        raise Stop(f"{DAEMON} started but does not listen on {where.text()}: {TOOL} doctor")
    say(f"Restarted: the server is running again, listening on {where.text()}.")


def _same_arguments(listen: lis.Listen, video: codecs.Video, udp: bool,
                    quic: direct.Direct = direct.OFF) -> bool:
    """The daemon's plist already runs the server so: install-daemon.sh sets its /port: in place and
    puts our options last (the kit's build/macos/install-daemon.sh, step 6)."""
    now, ours = plist_arguments(), daemon_args(listen, video, udp, quic)
    return now is not None and f"/port:{listen.port}" in now and now[len(now) - len(ours):] == ours


DAEMON_LOG = "/var/log/freerdp-shadow/daemon.log"
# only root sees the daemon's certificate and key; the log anyone may read (the kit's install-daemon.sh: 755, 644)
CERT_LOG = (f"If both are allowed, look into {DAEMON_LOG}: it says why the server doesn't start, for example because "
            "its certificate and its key don't belong together.")


def start_line(record: rec.Record) -> tuple[str, list[str]] | None:
    """The LaunchDaemon's ProgramArguments: (as a shell would write them, its words)."""
    import shlex

    argv = plist_arguments()
    return (shlex.join(argv), argv) if argv else None


def running() -> bool:
    """The daemon is loaded (launchctl print of the system domain may want root; its root server
    process does not)."""
    server = ["pgrep", "-U", "0", "-f", f"^{APP}/Contents/MacOS/freerdp-shadow-cli"]
    return _loaded(f"system/{DAEMON}") or run(server, check=False, quiet=True).returncode == 0


def install(mode: str, port: int, server: Server, headless_user: str | None = None,
            for_user: str | None = None, video: dict | None = None, listen: lis.Listen | None = None,
            udp: bool | None = None, firewall: bool | None = None, quic: int | None = None,
            web_origins: str | None = None, web_host: str | None = None) -> rec.Record:
    return apply(plan(mode, port, server, headless_user, for_user, video, listen, udp, firewall,
                      quic, web_origins, web_host))


def apply(p: Plan) -> rec.Record:
    if p.unchanged and p.old:  # the same server and settings, running: no restart, nothing written
        say(previous.nothing_to_change(p.old))
        return p.old
    old, server, listen, udp, chosen, firewall = p.old, p.server, p.listen, p.udp, p.chosen, p.firewall
    port = listen.port
    replaced: list[Path] = []
    if not old:
        if p.found:
            replaced = take_over(p.found)  # its daemon still listens: the kit's install-daemon.sh stops it
        record = rec.new(p.folder, mode=p.mode, port=port, server_version=server.version,
                         kit_release=server.kit_release, udp=udp, quic=p.quic.port)
        lis.store(record, listen)
        codecs.store(record, chosen)
        record.save()
        # the daemon's server runs as root and makes its certificate in root's home; recorded
        # before the daemon, so uninstall removes it once the daemon is stopped
        for kind, path in rec.state_items(root_home(), shadow_dir()):
            record.add(kind, path=path)
        record.add("daemon", app=str(APP), logs_were_there=LOGS.exists())
    else:
        record = old
        say(f"== updating {old.server_version} (kit {old.kit_release}) to {server.version} "
            f"(kit {server.kit_release})")
        if old.quic:
            say(previous.QUIC_UNCOUNTED)
        if codecs.of(old) != chosen:
            say(f"== {codecs.summary(chosen, 'macos')} now")
        if codecs.migrated_line(old, "macos"):  # 20261130.14's --max-chroma / --max-bit-depth, once
            say(f"== {codecs.migrated_line(old, 'macos')}")
        if lis.of(old) != listen:
            say(f"== it listened on {lis.of(old).text()}, now on {listen.text()}")
        if old.udp != udp:
            say("== UDP: offered now" if udp else "== UDP: off now")
        if old.quic != p.quic.port:
            say(direct.changed_line(old.quic, p.quic.port, listen.port))
        record.updating_to(server.version, server.kit_release)
        lis.store(record, listen)
        record.udp = udp
        record.quic = p.quic.port
        codecs.store(record, chosen)
        record.save()
    # it stops what it installed before, copies the app, starts both and says what to allow; these
    # options go after the kit's own in the daemon's plist, and win over them (each carries a
    # value: codecs.py)
    say("== install-daemon.sh (the kit's own)")
    run(["/bin/bash", str(server.path / "install-daemon.sh"), "--port", str(port), "--",
         *daemon_args(listen, chosen, udp, p.quic)], timeout=180)
    if replaced:
        say(f"== replaced the kit's own FreeRDP Shadow, installed here by hand ({', '.join(map(str, replaced))})")
    had = any(i["kind"] == "appfirewall" for i in record.items)
    if firewall and not had:
        if listen.local():
            say(f"== --open-firewall: nothing to open, the server listens on {listen.addresses()} only")
        else:
            say(f"== the Application Firewall: allowing {SERVER_BINARY}")
            record.add("appfirewall", app=str(SERVER_BINARY))
            run([SOCKETFILTERFW, "--add", str(SERVER_BINARY)], check=False)
            run([SOCKETFILTERFW, "--unblockapp", str(SERVER_BINARY)], check=False)
    return record


def connected_count(port: int, netstat: str | None = None) -> int:
    """Established TCP connections on this local port (macOS netstat: address.port)."""
    if netstat is None:
        netstat = run(["netstat", "-an", "-p", "tcp"], check=False, quiet=True).stdout
    return sum(1 for line in netstat.splitlines()
               if (f := line.split()) and len(f) >= 6 and f[0].startswith("tcp") and f[-1] == "ESTABLISHED"
               and f[3].rsplit(".", 1)[-1] == str(port))


def plist_arguments(plist: Path = DAEMON_PLIST) -> list[str] | None:
    import plistlib

    try:
        with plist.open("rb") as f:
            return list(plistlib.load(f).get("ProgramArguments", []))
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None


# the product owner's macOS refusal (drafts/safe-update-words.v1, B; the version filled in, v1a)
NO_ROLLBACK = "Going back isn't available on macOS yet."


def no_rollback(version: str | None) -> str:
    from rdp_kit_server.previous import older_install

    return f"{NO_ROLLBACK} {older_install(version, 'To install the earlier version')}"


def describe(p: Plan) -> list[str]:
    """install --dry-run on macOS (the product owner's headings, A1-A7)."""
    from rdp_kit_server.previous import DRY_FIRST, DRY_LAST, DRY_NOW, UNTOUCHED, record_lines, tree_lines

    old = p.old
    out = [DRY_FIRST, ""]
    if old:
        out.append(f"1. Server: FreeRDP {old.server_version} (kit {old.kit_release}) → {p.server.version} "
                   f"(kit {p.server.kit_release})")
    else:
        out.append(f"1. Server: FreeRDP {p.server.version} (kit {p.server.kit_release}), new here")
    out += tree_lines(APP, p.server.path / APP.name)
    out += ["", "2. The service's settings (its command line)", f"   {DAEMON_PLIST}"]
    now = plist_arguments()
    ours = daemon_args(p.listen, p.chosen, p.udp, p.quic)
    if now is not None:
        out.append(f"   now: {' '.join(now)}")
    out.append(f"   after: the kit's own options, then {' '.join(['/port:' + str(p.listen.port), *ours])}")
    out += ["", "3. Setting files beside the service", "   none", "", "4. Your saved choices",
            *record_lines(old, p.server, p.listen, p.udp, p.chosen, rec.path_in(p.folder), system="macos",
                          quic=p.quic.port), "",
            "5. Other changes (groups, camera, firewall)"]
    if p.found:
        out.append(f"   the kit's own install by hand is replaced: {', '.join(map(str, p.found))}")
    if p.firewall and not (old and any(i["kind"] == "appfirewall" for i in old.items)) and not p.listen.local():
        out.append(f"   the Application Firewall: allows {SERVER_BINARY}")
    if out[-1].startswith("5."):
        out.append("   none")
    out += ["", "6. Connected clients and sessions"]
    if p.unchanged:
        out.append(previous.DRY_NOTHING)
    elif old:
        out.append(f"   restarts {DAEMON} and {AGENT}")
        if p.clients:
            out.append(f"   {previous.clients_now(p.clients)}")
        if old.quic:
            out.append(f"   {previous.QUIC_UNCOUNTED}")
        out += [f"   {UNTOUCHED}", f"   {DRY_NOW}"]
    else:
        out.append(f"   starts {DAEMON} and {AGENT}")
    back = no_rollback(old.tool_version) if old else f"a first install: `{TOOL} uninstall` removes it again."
    out += ["", "7. The way back", f"   {back}", "", DRY_LAST]
    return out


def root_home() -> Path:
    return Path(os.path.expanduser("~root"))


def shadow_dir() -> Path:
    """The daemon's server's own folder (root's): its TLS certificate, and its WebTransport certificates."""
    return certpair.config_folder(root_home())


def link(record: rec.Record, user: str) -> tuple[list[str], int]:
    """`link` (cli.py): what a browser needs to reach this server directly."""
    return direct.link(plist_arguments(), shadow_dir(), user, "macos")


def link_after_install(record: rec.Record, user: str) -> tuple[list[str], bool]:
    return direct.link_after_install(plist_arguments(), shadow_dir(), user, "macos")


def install_hints(record: rec.Record) -> list[Check]:
    """What install says at its end: with QUIC, what may keep browsers out."""
    return firewall_checks(lis.of(record)) if record.quic else []


def firewall_checks(where: lis.Listen) -> list[Check]:
    if where.local() or not app_firewall_blocks():
        return []
    return [Check("firewall-app", INFO, "the Application Firewall is on and doesn't allow the "
                  "server yet: other computers may be blocked (macOS asks once at the first "
                  "connection)", f"{TOOL} install --bind {where.bind} --open-firewall")]


def daemon_args(listen: lis.Listen, video: codecs.Video, udp: bool,
                quic: direct.Direct = direct.OFF) -> list[str]:
    """The daemon's options after the kit's own: where it listens, the codecs, UDP, QUIC."""
    return [f"/bind-address:{listen.server_list()}", *codecs.args(video, "macos"),
            *(["/multitransport"] if udp else []), *quic.args(listen.port)]


def undo(item: dict, record: rec.Record, end_sessions: bool) -> None:
    if item["kind"] in ("emptydir", "state"):
        said = rec.undo_state(item["kind"], Path(item["path"]))
        if said:
            say(said)
        return
    if item["kind"] == "appfirewall":
        say(f"== the Application Firewall: removing {item['app']}")
        run([SOCKETFILTERFW, "--remove", item["app"]], check=False)
        return
    if item["kind"] != "daemon":
        say(f"   (unknown item {item['kind']}: left alone)")
        return
    script = APP / "Contents" / "Resources" / "uninstall-daemon.sh"
    if not script.exists():  # the app went first, by hand: the one this wheel carries
        from rdp_kit_server.bundle import SERVER
        script = SERVER / "uninstall-daemon.sh"
    args = ["--app"] + ([] if item.get("logs_were_there") else ["--logs"])
    say("== uninstall-daemon.sh (the kit's own)")
    run(["/bin/bash", str(script), *args], timeout=120)


def _loaded(target: str) -> bool:
    return run(["launchctl", "print", target], check=False, quiet=True).returncode == 0


def doctor(record: rec.Record | None, bundled: Server | None) -> list[Check]:
    if not record:
        return []
    checks = []
    # launchctl print of the system domain may want root; the daemon's root process does not
    root_server = run(["pgrep", "-U", "0", "-f", f"^{APP}/Contents/MacOS/freerdp-shadow-cli"],
                      check=False, quiet=True).returncode == 0
    if _loaded(f"system/{DAEMON}") or (root_server and not LEGACY_DAEMON_PLIST.exists()):
        # R4 (the product owner's words, item 9): loaded at boot, its server running
        checks.append(Check("running", OK, f"the server is running {previous.MODE_NAMES['daemon']}, and starts "
                            "with the Mac"))
    elif _loaded(f"system/{LEGACY_DAEMON}") or LEGACY_DAEMON_PLIST.exists():
        checks.append(Check("running", FIX, f"an older install ({LEGACY}): run `{TOOL} "
                            "install` to move it to the signed server"))
    else:
        checks.append(Check("running", FIX, "the server isn't loaded, so nothing listens",
                            f"{TOOL} restart   (why it stopped: {DAEMON_LOG})"))
    have = _app_version()  # CFBundleShortVersionString: the server's version (20261128.2)
    if bundled and have and have != bundled.version:
        checks.append(Check("version", INFO, f"a newer server comes with this rdp-kit-server: {bundled.version} "
                            f"(kit {bundled.kit_release}), installed {have}",
                            f"{TOOL} install (it updates in place; then allow the agent again)"))
    elif have:
        checks.append(Check("version", OK, f"the server is {have} (kit {record.kit_release})"))
    else:
        checks.append(Check("version", INFO, f"the server's version: not found in {APP}"))
    # The grants cannot be read without Full Disk Access; the daemon opens its port only once
    # an agent said hello, so a port that listens means the agent got that far.
    where = lis.of(record)
    pair = certpair.look(*cert_folder(record.mode))
    if pair.wrong:  # the server doesn't start with it: nothing to say about permissions yet
        checks.extend(certpair.doctor_checks(*cert_folder(record.mode)))
    elif listens(record.port, host=where.probe_host()):
        checks.append(Check("grants", INFO, "Screen Recording and Accessibility: the agent is up; if a "
                            "client sees a black screen or cannot type, allow them", GRANTS))
    else:
        checks.append(Check("grants", FIX, "the server isn't listening: most likely Screen Recording or "
                            "Accessibility isn't allowed yet", GRANTS,
                            note=CERT_LOG if pair.code == certpair.UNSEEN else ""))
    checks.append(Check("update", INFO, "signed with a Developer ID: later updates should keep Screen "
                        "Recording and Accessibility; after an update from an older, ad hoc signed "
                        "version, remove the old FreeRDP Shadow entry once and allow the new one"))
    checks.append(_encoder())
    checks.append(_ssh())
    checks.append(Check("video", INFO, codecs.summary(codecs.of(record), "macos")))
    checks.extend(lis.udp_checks(where, record.udp))
    checks.extend(direct.doctor_checks(where, plist_arguments(), shadow_dir(), "macos"))
    checks.extend(firewall_checks(where))
    return checks


def app_firewall_on() -> bool:
    return "enabled" in run([SOCKETFILTERFW, "--getglobalstate"], check=False, quiet=True).stdout.lower()


def in_app_firewall(program: Path) -> bool | None:
    """Is this program in the firewall's list, and allowed? None: macOS doesn't show the list.
    --getappblocked says "permitted" of every program that isn't in it, and those are kept out."""
    said = run([SOCKETFILTERFW, "--listapps"], check=False, quiet=True)
    if said.returncode != 0 or "number of apps" not in said.stdout:
        return None
    # "1 : <path> \n             (Allow incoming connections)"; a program in an app may stand there as the app
    listed = dict(re.findall(r"^\d+ : (.+?) *\n *\((\w+)", said.stdout, re.MULTILINE))
    return any(listed.get(str(path)) == "Allow"
               for path in (program, *(up for up in program.parents if up.suffix == ".app")))


def app_firewall_blocks() -> bool:
    """The Application Firewall is on and the server isn't allowed through it."""
    return app_firewall_on() and in_app_firewall(SERVER_BINARY) is False


def _app_version() -> str | None:
    out = run(["/usr/libexec/PlistBuddy", "-c", "Print :CFBundleShortVersionString",
               str(APP / "Contents" / "Info.plist")], check=False, quiet=True)
    return (out.stdout.strip() or None) if out.returncode == 0 else None


def _encoder() -> Check:
    cli = APP / "Contents" / "MacOS" / "freerdp-shadow-cli"
    if not cli.exists():
        return Check("encoder", OFF, "no server to ask")
    out = run([str(cli), "/codec-list"], check=False, quiet=True, timeout=20)
    text = (out.stdout + out.stderr).strip()
    # /codec-list names only AV1 hardware encoders (FreeRDP shadow_server.c: freerdp_av1_hardware_list);
    # HEVC goes through VideoToolbox, in hardware on every Apple Silicon Mac, the only Macs the kit's
    # server is built for (the product owner's D2, 4b)
    hevc = "in hardware (VideoToolbox)" if platform.machine() == "arm64" else "in software"
    return Check("encoder", OK, settings.encoders(av1=settings.codec_list_name(text), hevc=hevc))


def _ssh() -> Check:
    if listens(22):
        return Check("ssh", OK, "SSH server on port 22: ok (clients reach this server through it)")
    return Check("ssh", INFO, "no SSH server: clients can't reach this computer yet",
                 "System Settings > General > Sharing > Remote Login")


def connect_lines(record: rec.Record) -> list[str]:
    from rdp_kit_server import CLIENT_HINT
    return [f"To connect from another computer: ssh -L 13388:{lis.of(record).ssh_target()} <user>@<this Mac>,",
            f"then open 127.0.0.1:13388 in a client (e.g. {CLIENT_HINT}).",
            "It shows the login window too. First, once: " + GRANTS,]
