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

from pathlib import Path

from rdp_kit_server import codecs
from rdp_kit_server import record as rec
from rdp_kit_server.bundle import Server
from rdp_kit_server.checks import FIX, INFO, OFF, OK, Check
from rdp_kit_server.util import Stop, listens, run, say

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
SITE_REMOVE = "sudo bash /Applications/FreeRDP-Shadow.app/Contents/Resources/uninstall-daemon.sh --app"
GRANTS = ("System Settings > Privacy & Security > Screen & System Audio Recording and Accessibility: "
          "allow FreeRDP Shadow (+, then Command-Shift-G: "
          f"{APP}/Contents/MacOS/freerdp-shadow-agent), then: "
          f"launchctl kickstart -k gui/$(id -u)/{AGENT} "
          "(if an old FreeRDP Shadow entry is listed, remove it with − first)")


def record_dir(mode: str) -> Path:
    return rec.system_dir()


def needs_admin(mode: str) -> bool:
    return True


def why_admin(mode: str, port: int, headless_user: str | None) -> list[str]:
    return [f"copy the server to {APP}", f"add the daemon {DAEMON} and its agent {AGENT}",
            "keep a record of what it added (so uninstall removes exactly that)"]

def install(mode: str, port: int, server: Server, headless_user: str | None = None,
            for_user: str | None = None, video: dict | None = None) -> rec.Record:
    folder = record_dir(mode)
    old = rec.load(folder)
    chosen = codecs.merged(codecs.of(old) if old else None, video or {})
    if not old:
        for there in (APP, DAEMON_PLIST, AGENT_PLIST, LEGACY_DAEMON_PLIST, LEGACY_AGENT_PLIST):
            if there.exists():
                raise Stop(f"{there} is there, but rdp-kit-server did not install it (an install by "
                           f"hand from the site?). Remove that one first: {SITE_REMOVE}")
        if listens(port):
            raise Stop(f"something already listens on 127.0.0.1:{port}. Stop it, or choose another "
                       "port: rdp-kit-server install --port <port> (never 3389)")
        record = rec.new(folder, mode=mode, port=port, server_version=server.version,
                         kit_release=server.kit_release)
        codecs.store(record, chosen)
        record.save()
        # the daemon's server runs as root and makes its certificate in root's home; recorded
        # before the daemon, so uninstall removes it once the daemon is stopped
        import pwd

        root_home = Path(pwd.getpwuid(0).pw_dir)
        for kind, path in rec.state_items(root_home, root_home / ".config" / "freerdp" / "shadow"):
            record.add(kind, path=path)
        record.add("daemon", app=str(APP), logs_were_there=LOGS.exists())
    else:
        record = old
        say(f"== updating {old.server_version} (kit {old.kit_release}) to {server.version} "
            f"(kit {server.kit_release})")
        if codecs.of(old) != chosen:
            say(f"== {codecs.summary(chosen)} now")
        record.updating_to(server.version, server.kit_release)
        record.port = port
        codecs.store(record, chosen)
        record.save()
    # it stops what it installed before, copies the app, starts both and says what to allow; the
    # codec options go after the kit's own in the daemon's plist, and win over them (codecs.py)
    say("== install-daemon.sh (the kit's own)")
    run(["/bin/bash", str(server.path / "install-daemon.sh"), "--port", str(port), "--",
         *codecs.args(chosen, "macos")], timeout=180)
    return record


def undo(item: dict, record: rec.Record, end_sessions: bool) -> None:
    if item["kind"] in ("emptydir", "state"):
        said = rec.undo_state(item["kind"], Path(item["path"]))
        if said:
            say(said)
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
        checks.append(Check("running", OK, f"the LaunchDaemon {DAEMON} is loaded"))
    elif _loaded(f"system/{LEGACY_DAEMON}") or LEGACY_DAEMON_PLIST.exists():
        checks.append(Check("running", FIX, f"an older install ({LEGACY}): run `uvx rdp-kit-server "
                            "install` to move it to the signed server"))
    else:
        checks.append(Check("running", FIX, f"the LaunchDaemon {DAEMON} is not loaded",
                            "rdp-kit-server install (it loads it again); its log: /var/log/freerdp-shadow/daemon.log"))
    have = _app_version()  # CFBundleShortVersionString: the server's version (20261128.2)
    if bundled and have and have != bundled.version:
        checks.append(Check("version", INFO, f"a newer server comes with this rdp-kit-server: {bundled.version} "
                            f"(kit {bundled.kit_release}), installed {have}",
                            "rdp-kit-server install (it updates in place; then allow the agent again)"))
    elif have:
        checks.append(Check("version", OK, f"the server is {have} (kit {record.kit_release})"))
    else:
        checks.append(Check("version", INFO, f"the server's version: not found in {APP}"))
    # The grants cannot be read without Full Disk Access; the daemon opens its port only once
    # an agent said hello, so a port that listens means the agent got that far.
    if listens(record.port):
        checks.append(Check("grants", INFO, "Screen Recording and Accessibility: the agent is up; if a "
                            "client sees a black screen or cannot type, allow them", GRANTS))
    else:
        checks.append(Check("grants", FIX, "the server isn't listening: most likely Screen Recording or "
                            "Accessibility isn't allowed yet", GRANTS))
    checks.append(Check("update", INFO, "signed with a Developer ID: later updates should keep Screen "
                        "Recording and Accessibility; after an update from an older, ad hoc signed "
                        "version, remove the old FreeRDP Shadow entry once and allow the new one"))
    checks.append(_encoder())
    checks.append(_ssh())
    checks.append(Check("video", INFO, codecs.summary(codecs.of(record))))
    return checks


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
    if "no hardware video encoder" in text or not text:
        return Check("encoder", OK, "video: AV1 and AV2 in software (no hardware video encoder found)")
    return Check("encoder", OK, f"video: AV1 on {text.splitlines()[0]} (hardware)")


def _ssh() -> Check:
    if listens(22):
        return Check("ssh", OK, "SSH server on port 22: ok (clients reach this server through it)")
    return Check("ssh", INFO, "no SSH server: clients can't reach this computer yet",
                 "System Settings > General > Sharing > Remote Login")


def connect_lines(record: rec.Record) -> list[str]:
    from rdp_kit_server import CLIENT_HINT
    return [f"To connect from another computer: ssh -L 13388:127.0.0.1:{record.port} <user>@<this Mac>,",
            f"then open 127.0.0.1:13388 in a client (e.g. {CLIENT_HINT}).",
            "It shows the login window too. First, once: " + GRANTS,]
