"""The way back that needs neither the update nor a person (Linux, for `rdp-kit-server update`).

From the moment an update stops the server until the new one has answered, anything may end the update:
kill -9, no memory, a full disk, a power cut. Who works on this computer from elsewhere could then never
come in again. So, before the stop (arm):
- the old server's folder gets a mark, its unit file and record a copy beside themselves;
- goback.sh is written beside the record. It puts all three back by renames only, which need no room on
  the disk, and starts the old server. It needs a shell and systemd, not this program;
- two units run it: rdp-kit-server-goback-watch waits for the end of the update (its lock, which the
  kernel opens however a process ends; after LONGEST seconds it ends the update itself), and
  rdp-kit-server-goback runs at a start of the computer, before the server.
Only a file named "armed" makes it act. It goes last (disarm), and only once the new server has answered or
the old one is back, so there is no moment in between. A way back that did not end is left to the watcher
(let_go), which has all the time it needs, and after it to the next start of the computer.

It puts back the program, the unit and the record. What an update set up besides (a camera driver's
files, a group) stays then; update's own way back, the usual one, is `rollback`, which undoes that too.
"""

from __future__ import annotations

import os
import secrets
import shlex
import shutil
import signal
import time
from contextlib import contextmanager
from pathlib import Path

from rdp_kit_server.util import NEW, Stop, run, which

NAME = "rdp-kit-server-goback"
WATCH = f"{NAME}-watch"
MARK = ".rdp-kit-server-goback"  # in the old server's folder
OLD = ".rdp-kit-server-old"  # beside the unit file and the record
LONGEST = 300  # seconds from the stop

# ${X:?}: with an empty name the shell stops instead of removing anything
SCRIPT = r"""#!/bin/sh
# Written by rdp-kit-server update before it stops the server, removed at its end: brings the server
# back that was here, when the update was cut off. goback.sh watch | boot | now | clean
D=@folder@ OPT=@opt@ UNIT=@unit@ UNITFILE=@unit_file@ RECORD=@record@ NOTES=@notes@ BOOT=@boot@ ID=@ident@
ctl() { @systemctl@ "$@"; }
back() {
    for d in "$OPT.previous" "$OPT.rdp-kit-server-swap"; do
        [ "$(cat "$d/@mark@" 2> /dev/null)" = "$ID" ] || continue
        rm -rf "${OPT:?}.rdp-kit-server-failed"
        [ ! -e "$OPT" ] || mv "$OPT" "$OPT.rdp-kit-server-failed" || return 1
        mv "$d" "$OPT" || return 1
        rm -rf "${NOTES:?}"  # they name a version that is not kept any more
        break
    done
    rm -rf "${OPT:?}.rdp-kit-server-swap"
    for f in "$UNITFILE" "$RECORD"; do
        [ ! -e "$f@old@" ] || mv -f "$f@old@" "$f" || return 1
    done
}
main() {
    if [ "$1" = watch ]; then
        flock -w @longest@ -E 75 "$D/lock" true
        case $? in
            0) ;;
            75) echo "the update takes too long: ending it"
                kill -9 "$(cat "$D/pid")"
                flock -w 10 "$D/lock" true;;
            *) return 1;;  # no lock there: the update has cleaned up
        esac
    fi
    exec 9< "$D/goback.sh" || exit 0  # one of these at a time (a lock that needs no room on the disk)
    flock 9  # however long: systemd ends every stop and start some time, and two at once could undo each other
    if [ "$1" != clean ] && [ -e "$D/armed" ]; then
        echo "the update did not end: bringing back the server that was here"
        [ "$1" = boot ] || ctl stop "$UNIT"
        failed=0
        back || failed=1
        ctl daemon-reload
        if [ "$1" = boot ]; then
            ctl start --no-block "$UNIT" || failed=1
        else
            ctl reset-failed "$UNIT" 2> /dev/null
            ctl start "$UNIT" || [ $failed = 1 ] || failed=2
        fi
        sync
        [ $failed = 0 ] || return $failed  # it stays armed: 1, not all is in its place; 2, it did not start
        [ "$1" != now ] || return 0  # the update is still there: it looks, and cleans up
    fi
    rm -f "${D:?}/armed" "${OPT:?}/@mark@" "${OPT:?}.previous/@mark@"
    rm -rf "${OPT:?}.rdp-kit-server-failed" "${OPT:?}@new@"
    rm -f "${UNITFILE:?}@old@" "${UNITFILE:?}@new@" "${RECORD:?}@old@" "${RECORD:?}@new@"
    ctl disable --quiet @name@.service
    rm -f "${BOOT:?}"
    ctl daemon-reload
    rm -rf "${D:?}"
}
main "$1"
"""
BOOT = """[Unit]
Description=Brings back the remote desktop server when its update was cut off
Before=@unit@
RequiresMountsFor=@mounts@

[Service]
Type=oneshot
ExecStart=/bin/sh @script@ boot

[Install]
WantedBy=@target@
"""

asked = False  # `install --go-back` (update.guarded): apply arms the guard before it stops the server
guard: Guard | None = None  # the armed one


def _word(path: Path) -> str:
    """A path as one word of a line in a unit file: a home folder may hold a space or a %."""
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def _filled(text: str, words: dict, quote=str) -> str:
    for name, value in words.items():
        text = text.replace(f"@{name}@", quote(str(value)))
    return text


class Guard:
    started = False  # the new server is in place and was started: from here on only its answer counts

    def __init__(self, scope: str, record: Path, opt: Path, unit_file: Path):
        self.scope, self.record, self.opt, self.unit_file = scope, record, opt, unit_file
        self.folder = record.parent / "goback"
        self.boot = unit_file.parent / f"{NAME}.service"
        self.systemctl = ["systemctl", "--user"] if scope == "user" else ["systemctl"]
        self.lock = -1
        self.kept: dict = {}
        self.since = time.monotonic()

    def arm(self) -> None:
        """Everything on the disk before the stop. An error here has changed nothing."""
        if not which("flock"):
            raise Stop("flock (util-linux) is not here: without it an update can't watch over itself.")
        import fcntl  # Linux: the package is imported on Windows too

        alone(self.record)
        ident = secrets.token_hex(8)
        paths = {"folder": self.folder, "opt": self.opt, "unit": self.unit_file.name}
        script = _filled(SCRIPT, paths | {
            "unit_file": self.unit_file, "record": self.record, "notes": self.record.parent / "previous",
            "boot": self.boot, "ident": ident}, shlex.quote)
        script = _filled(script, {"systemctl": " ".join(self.systemctl), "longest": LONGEST, "mark": MARK,
                                  "old": OLD, "new": NEW, "name": NAME})
        target = "default.target" if self.scope == "user" else "multi-user.target"
        try:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder.mkdir(mode=0o700)  # who can open a file in it can hold its lock, and so the way back
            self.lock = os.open(self.folder / "lock", os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            (self.folder / "pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
            (self.folder / "goback.sh").write_text(script, encoding="utf-8")
            (self.opt / MARK).write_text(f"{ident}\n", encoding="utf-8")
            for path in (self.unit_file, self.record):
                shutil.copy(path, f"{path}{OLD}")
            self.boot.write_text(_filled(BOOT, {
                "unit": self.unit_file.name, "mounts": f"{_word(self.folder)} {_word(self.opt)}", "target": target,
                "script": _word(self.folder / "goback.sh").replace("$", "$$")}, str), encoding="utf-8")
            run([*self.systemctl, "enable", "--quiet", self.boot.name], quiet=True)
            run([*self.systemctl, "stop", f"{WATCH}.service"], check=False, quiet=True)
            run(["systemd-run", *self.systemctl[1:], "--quiet", "--collect", f"--unit={WATCH}", "/bin/sh",
                 str(self.folder / "goback.sh"), "watch"], quiet=True)
            (self.folder / "armed").write_text("", encoding="utf-8")
            os.sync()  # a power cut in the next second finds all of it
        except BaseException:  # by hand: on a full disk the script may be half a script
            run([*self.systemctl, "stop", f"{WATCH}.service"], check=False, quiet=True)
            run([*self.systemctl, "disable", "--quiet", self.boot.name], check=False, quiet=True)
            for path in (self.opt / MARK, self.boot, *(Path(f"{p}{OLD}") for p in (self.unit_file, self.record))):
                path.unlink(missing_ok=True)
            shutil.rmtree(self.folder, ignore_errors=True)
            self._open()
            raise
        # from here to the end nothing at this terminal stops the update: a second Ctrl-C, or Ctrl-Z,
        # would leave the computer without a server
        self.kept = {s: signal.signal(s, signal.SIG_IGN) for s in
                     (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP, signal.SIGHUP, signal.SIGTERM)}
        self.since = time.monotonic()

    def restore(self) -> bool:
        """The old server back in its place, now. False: that did not end (run's 120 s, or an error)."""
        return self._script("now") == 0

    def let_go(self) -> None:
        """This command ends, the way back doesn't: the watcher goes on with it as soon as the lock is open."""
        self._open()

    def disarm(self) -> None:
        """The end: the new server has answered, or the old one is back."""
        os.sync()  # the new one is on the disk before the old one is given up
        (self.folder / "armed").unlink(missing_ok=True)
        run([*self.systemctl, "stop", f"{WATCH}.service"], check=False, quiet=True)
        self._script("clean")
        self._open()

    def _script(self, word: str) -> int:
        return run(["/bin/sh", str(self.folder / "goback.sh"), word], check=False, quiet=True).returncode

    def _open(self) -> None:
        if self.lock >= 0:
            os.close(self.lock)
            self.lock = -1
        for s, was in self.kept.items():
            signal.signal(s, was if was is not None else signal.SIG_DFL)
        self.kept = {}


def alone(record: Path) -> None:
    """Before anything changes here, an update or install or rollback typed by hand: no update runs beside
    it, and what one that was cut off left is brought to its end first."""
    folder = record.parent / "goback"
    if guard or not (folder / "lock").exists():
        return
    import fcntl

    with open(folder / "lock", "r+", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise Stop("An update is running here now. Nothing was changed.") from e
    armed, script, done = (folder / "armed").exists(), folder / "goback.sh", 0
    if armed and script.exists():
        done = run(["/bin/sh", str(script), "now"], check=False, quiet=True).returncode
        if done not in (0, 2):
            raise Stop("An update was cut off, and the server from before it is not back yet. Run this again in a "
                       "few minutes.")
    if script.exists():
        run(["/bin/sh", str(script), "clean"], check=False, quiet=True)
    if armed:
        raise Stop("An update was cut off: the server from before it is " + (
            "back now." if done == 0 else "in its place again, but it does not start.") + " Run this once more.")


def before_stop(scope: str, record: Path, opt: Path, unit_file: Path) -> None:
    """apply, right before it stops the server."""
    global guard
    if asked:
        new = Guard(scope, record, opt, unit_file)
        new.arm()
        guard = new


def sweep(record: Path) -> None:
    """uninstall: what an update left that was cut off before it stopped the server."""
    script = record.parent / "goback" / "goback.sh"
    if script.exists():
        run(["/bin/sh", str(script), "clean"], check=False, quiet=True)


def started() -> None:
    if guard:
        guard.started = True


@contextmanager
def wanted():
    global asked, guard
    asked, guard = True, None
    try:
        yield
    finally:
        asked, guard = False, None
