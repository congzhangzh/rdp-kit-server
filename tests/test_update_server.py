"""rdp-kit-server update: genuine or not touched, and a server that always answers in the end."""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fake_index import index  # noqa: F401  (a fixture)
from fake_releases import HAVE, NEW, fake  # noqa: F401  (a fixture)
from test_safe_update import newer, old_bundle, snapshot
from test_udp import linux_only

from rdp_kit_server import bundle, cli, previous, update, updates, util
from rdp_kit_server import record as rec

# the test wheels' install: instead of a server, a record with this version (or none), and an exit code
INSTALL = '''"""a stand-in"""
import json, os, sys
from rdp_kit_server import __version__
from rdp_kit_server import record as rec
def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["install"]:
        r = rec.find()[0]
        with open(os.environ["SEEN"], "w", encoding="utf-8") as f:
            json.dump({"argv": argv, "version": __version__}, f)
        r.tool_version = __version__
        r.save()
        return 0
    from rdp_kit_server.real_cli import main as real
    return real(argv)
if __name__ == "__main__":
    sys.exit(main())
'''


@pytest.fixture
def server(index):  # noqa: F811
    """A server of release HAVE that is installed for the user of the index's folders."""
    with open(cli.__file__, encoding="utf-8") as f:
        index.changed = {"cli.py": INSTALL, "real_cli.py": f.read()}
    index.env["SEEN"] = str(index.folder / "seen.json")
    record = rec.new(index.folder / "state" / "rdp-kit-server", mode="user-unit", port=1, server_version="20261229.1",
                     kit_release=HAVE)
    record.tool_version = HAVE
    record.save()
    index.publish(HAVE, index.changed)
    index.install(HAVE)
    index.record = record
    return index


@linux_only
def test_update_runs_the_new_versions_own_install_then_takes_the_command_along(server):
    server.publish(NEW, server.changed)
    done = server.run("update")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (server.folder / "seen.json").read_text(encoding="utf-8") == \
        f'{{"argv": ["install", "--go-back"], "version": "{NEW}"}}'
    assert update.DROPS in done.stdout and update.COMES_BACK in done.stdout
    assert server.version() == NEW and not list((server.folder / "state").rglob("update-*"))
    assert server.run("update").stdout == f"You have the newest version for this system ({NEW}).\n"


@linux_only
def test_update_from_uvx_leaves_the_new_version_for_the_next_uvx(server):
    server.uv("tool", "uninstall", updates.NAME)
    assert HAVE in server.uv("tool", "run", updates.NAME, "--version").stdout
    server.publish(NEW, server.changed)
    done = server.uv("tool", "run", updates.NAME, "update")
    assert done.returncode == 0, done.stdout + done.stderr
    assert NEW in server.uv("tool", "run", updates.NAME, "--version").stdout


@linux_only
@pytest.mark.parametrize("lie, words", [
    ({"pypi": "1" * 64}, "wrong checksum"), ({"publisher": {"repository": "somebody/x"}}, "wrong signature"),
    ({"served": {"__init__.py": "print('another file')"}}, "wrong checksum: what was downloaded"),
    ({"signer": ("somebody/x", "release.yml")}, "wrong signature: our own release did not sign"),
    ({"way": "crash"}, "the signature can't be checked"),
])
def test_a_file_that_is_not_ours_never_runs_and_the_server_is_not_stopped(server, lie, words):
    server.publish(NEW, server.changed, **lie)
    before = snapshot(server.folder / "tools"), server.record.path.read_bytes()
    done = server.run("update")
    assert done.returncode == 1 and words in done.stdout and "Nothing was changed." in done.stdout
    assert update.DROPS not in done.stdout and not (server.folder / "seen.json").exists()
    assert server.record.path.read_bytes() == before[1] and server.version() == HAVE


@linux_only
def test_nothing_installed_is_said(index):  # noqa: F811
    index.publish(HAVE)
    index.install(HAVE)
    index.server.requests.clear()
    done = index.run("update")
    assert done.returncode == 2 and "hasn't installed a server here" in done.stdout and index.server.requests == []


@pytest.mark.parametrize("platform, kind", [("darwin", updates.UVX), ("win32", updates.TOOL), ("linux", updates.OTHER)])
def test_where_it_cant_go_back_or_came_another_way_only_the_command_is_shown(monkeypatch, tmp_path, capsys, platform,
                                                                             kind):
    record = rec.new(tmp_path, mode="daemon", port=1, server_version="1", kit_release=HAVE)
    record.tool_version = HAVE
    monkeypatch.setattr(update.rec, "find", lambda: [record])
    monkeypatch.setattr(update.rec, "user_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(update.sys, "platform", platform)
    monkeypatch.setattr(updates, "way", lambda: (kind, "pip install --upgrade rdp-kit-server" if kind == updates.OTHER
                                                 else "uvx rdp-kit-server@latest"))
    monkeypatch.setattr(updates, "look", lambda have: updates.Newer(NEW))
    monkeypatch.setattr(updates, "get", lambda *a: pytest.fail("fetched"))
    assert cli.main(["update"]) == 1
    assert "To update: " in capsys.readouterr().out


@linux_only
@pytest.mark.parametrize("uv_can", [True, False], ids=["uv goes on", "uv then fails"])
def test_ctrl_c_or_a_closed_terminal_while_the_command_is_replaced(server, uv_can):
    """At the worst moment: uv has taken the old command away, the new one is not there yet. With its launcher
    still there uv refuses then ("Executable already exists")."""
    server.publish(NEW, server.changed)
    uv, launcher = server.folder / "uv", server.folder / "bin" / updates.NAME
    uv.write_text(f"""#!/bin/sh
if [ "$1 $2" = "tool install" ]; then
    rm -rf "$UV_TOOL_DIR/{updates.NAME}" {f"'{launcher}'" if uv_can else ""}
    kill -INT $PPID; kill -HUP $PPID; kill -TERM $PPID
fi
exec '{server.env["UV"]}' "$@"
""", encoding="utf-8")
    uv.chmod(0o755)
    server.env["UV"] = str(uv)
    done = server.run("update")
    assert done.returncode == (0 if uv_can else 1), done.stdout + done.stderr
    assert server.version() == (NEW if uv_can else HAVE)


# --- install --go-back: the new server has to answer --------------------------------------------------

# systemd, as far as an update sees it: "running" is a file; a transient unit is a process of its own
SYSTEMCTL = """#!/bin/sh
echo "$*" >> "$FAKE/log"
[ "$1" != --user ] || shift
case "$1 $*" in *"goback"*) exit 0;; esac
case "$1" in
    stop) rm -f "$FAKE/running";;
    start|restart|enable) echo > "$FAKE/running";;
esac
"""
SYSTEMD_RUN = """#!/bin/sh
while [ "$1" != /bin/sh ]; do shift; done
setsid "$@" > "$FAKE/watch.log" 2>&1 < /dev/null &
"""


@pytest.fixture
def old(box, monkeypatch):
    """An installed server of the version before, a bundle of the next one, and who answers: a server
    that runs, unless its folder has a file named silent."""
    linux, bin_ = box.linux, box.tmp / "fake-bin"
    linux.install("user-unit", None, old_bundle(box), listen=None)
    record = rec.load(box.tmp / "user")
    record.tool_version = "20261130.21"
    record.save()
    box.next = newer(box)
    bin_.mkdir()
    for name, text in {"systemctl": SYSTEMCTL, "systemd-run": SYSTEMD_RUN}.items():
        (bin_ / name).write_text(text, encoding="utf-8")
        (bin_ / name).chmod(0o755)
    monkeypatch.setenv("FAKE", str(bin_))
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(linux, "run", util.run)
    monkeypatch.setattr(linux, "connected_count", lambda listen: 0)  # not the clients of a real server on this computer
    box.running = bin_ / "running"
    box.running.write_text("", encoding="utf-8")

    def answering(record):
        live = linux.user_opt()
        return {"127.0.0.1"} if box.running.exists() and (live / "MANIFEST").exists() \
            and not (live / "silent").exists() else set()

    monkeypatch.setattr(update, "answering", answering)
    monkeypatch.setattr(update, "WITHIN", 0.2)
    monkeypatch.setattr(update, "STEADY", 0)
    monkeypatch.setattr(cli, "plat", lambda: linux)
    monkeypatch.setattr(cli, "need_server", lambda: box.next)
    monkeypatch.setattr(rec, "__version__", NEW)
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("nobody is there to answer"))
    box.before = {name: path.read_bytes() for name, path in
                  {"record": box.tmp / "user" / "install.json", "unit": box.unit}.items()}
    return box


def go(*more) -> int:
    return cli._do(cli._inner_parser().parse_args(["install", "--mode", "user-unit", "--go-back", *more]))


def as_it_was(box) -> bool:
    return (box.running.exists() and (box.tmp / "user" / "install.json").read_bytes() == box.before["record"]
            and box.unit.read_bytes() == box.before["unit"]
            and bundle.manifest_version(box.linux.user_opt()) == "20261130.6")


def left(box) -> list[str]:
    """What the guard must not leave."""
    ends = "server-old", "server-new", "server-failed", "server-swap"
    return [str(p.relative_to(box.tmp)) for p in box.tmp.rglob("*") if "goback" in p.name or p.name.endswith(ends)]


@linux_only
def test_a_new_server_that_answers_stays_with_every_setting(old):
    assert go() == 0
    record = rec.load(old.tmp / "user")
    assert (record.server_version, record.tool_version) == ("20261202.9", NEW)
    assert old.linux.kept_check(record) and left(old) == []  # rollback by hand stays


@linux_only
def test_a_new_server_that_is_silent_gives_way_to_the_old_one_with_nobody_asked(old, capsys):
    (old.next.path / "silent").write_text("", encoding="utf-8")
    assert go() == 2
    out = capsys.readouterr().out
    assert as_it_was(old) and left(old) == [] and "doesn't answer (127.0.0.1): the old one comes back" in out
    assert "Not updated: the server is version 20261130.21 again, as it was, and accepts connections." in out


@linux_only
def test_a_clients_no_changes_nothing(old, monkeypatch, capsys):
    monkeypatch.setattr(old.linux, "connected_count", lambda listen: 1)
    monkeypatch.setattr(old.linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *_: "n")
    assert go() == 2 and as_it_was(old) and left(old) == []
    assert "Not updated: the server you had runs on as before." in capsys.readouterr().out


@linux_only
def test_a_server_nobody_could_reach_before_is_not_judged_by_its_silence(old, monkeypatch, capsys):
    monkeypatch.setattr(update, "answering", lambda record: set())
    assert go() == 0
    assert rec.load(old.tmp / "user").server_version == "20261202.9" and left(old) == []
    assert "took no connection before the update" in capsys.readouterr().out


@linux_only
def test_the_keys_of_the_terminal_and_a_terminal_that_is_gone_stop_nothing(old, monkeypatch):
    """Two Ctrl-C, Ctrl-\\, Ctrl-Z, a closed terminal: each at the stop and again while it waits."""
    class Gone:
        def write(self, text):
            raise OSError(5, "Input/output error")

        def flush(self):
            self.write("")

    def keys():
        for s in (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP, signal.SIGHUP, signal.SIGTERM):
            os.kill(os.getpid(), s)

    keep, accepted = previous.keep, update.accepted
    monkeypatch.setattr(previous, "keep", lambda *a, **k: (keys(), keep(*a, **k))[1])
    monkeypatch.setattr(update, "accepted", lambda *a: (keys(), accepted(*a))[1])
    (old.next.path / "silent").write_text("", encoding="utf-8")
    with monkeypatch.context() as m:
        m.setattr(sys, "stdout", Gone())
        code = go()
    assert code == 2 and as_it_was(old) and left(old) == []
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


@linux_only
def test_one_ctrl_c_before_the_stop_ends_it_with_nothing_changed(old, monkeypatch):
    monkeypatch.setattr(old.linux, "copy_beside", lambda *a: os.kill(os.getpid(), signal.SIGINT) or time.sleep(1))
    assert go() == 130 and as_it_was(old) and left(old) == []


# --- cut off, or a full disk, at every single step -----------------------------------------------------

STEPS = {"os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.chmod", "os.link", "subprocess.Popen"}


def step_of(event, args) -> str:
    if event == "open" and isinstance(args[2], int) and args[2] & (os.O_WRONLY | os.O_RDWR) \
            and not str(args[0]).startswith("/dev/"):
        return "write"
    return event if event in STEPS else ""


def child(box, at: int, fault) -> tuple[int, int]:
    """The update in a process of its own, with the fault at its at-th step; (exit status, steps)."""
    count = box.tmp / "count"
    pid = os.fork()
    if not pid:
        seen = [0]

        def hook(event, args):
            step = step_of(event, args)
            if step and str(args[0]) != str(count):
                seen[0] += 1
                fault(step, seen[0], at)

        try:
            os.dup2(os.open(box.tmp / "said.txt", os.O_WRONLY | os.O_CREAT | os.O_APPEND), 1)
            sys.stdout = open(1, "w", encoding="utf-8", closefd=False)
            sys.addaudithook(hook)
            code = go()
            sys.stdout.flush()
            count.write_text(str(seen[0]), encoding="utf-8")
            os._exit(code)
        except BaseException:
            import traceback

            traceback.print_exc(file=sys.stdout)
            sys.stdout.flush()
            os._exit(99)
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), int(count.read_text(encoding="utf-8")) if count.exists() else 0


def put_down(box):
    """The box as installed again, for the next step."""
    kept = box.tmp.with_name(f"{box.tmp.name}-kept")
    if not kept.exists():
        shutil.copytree(box.tmp, kept, symlinks=True)
        return
    shutil.rmtree(box.tmp)
    shutil.copytree(kept, box.tmp, symlinks=True)


def settle(box, seconds=10):
    """The watcher, a process of its own, has done its work."""
    end = time.monotonic() + seconds
    while (box.tmp / "user" / "goback" / "armed").exists():
        assert time.monotonic() < end, (box.tmp / "fake-bin" / "watch.log").read_text(encoding="utf-8")
        time.sleep(0.02)
    end = time.monotonic() + 1
    while (box.tmp / "user" / "goback").exists() and time.monotonic() < end:
        time.sleep(0.02)


@linux_only
@pytest.mark.parametrize("silent", [False, True], ids=["good", "silent"])
def test_killed_at_any_step_the_old_server_or_the_new_one_runs(old, silent):
    if silent:
        (old.next.path / "silent").write_text("", encoding="utf-8")

    def kill(step, number, at):
        if number == at:
            os.kill(os.getpid(), signal.SIGKILL)

    put_down(old)
    _, steps = child(old, 0, kill)
    assert steps > 50
    for at in range(1, steps + 1, 4 if silent else 1):  # silent: longer, and the same but for its end
        put_down(old)
        code, _ = child(old, at, kill)
        assert code == -signal.SIGKILL
        settle(old)
        new = not silent and bundle.manifest_version(old.linux.user_opt()) == "20261202.9" \
            and rec.load(old.tmp / "user").tool_version == NEW and old.running.exists()
        assert new or as_it_was(old), f"step {at} of {steps}"


@linux_only
def test_killed_while_the_older_kept_version_goes_the_next_update_still_works(old, monkeypatch):
    """What is left of that folder must still be known as ours: every later install refused it."""
    assert go() == 0
    old.linux.rollback(old.linux.back_plan("user-unit"))  # at once: the watcher may still be cleaning up
    kept = previous.server_of(old.linux.user_opt())
    real, seen = shutil.rmtree, []

    def cut(path, *a, **k):
        if Path(path).parent == kept or Path(path) == kept:
            seen.append(path)
            raise KeyboardInterrupt
        return real(path, *a, **k)

    monkeypatch.setattr(shutil, "rmtree", cut)
    with pytest.raises(KeyboardInterrupt):
        util.remove_tree(kept)
    monkeypatch.setattr(shutil, "rmtree", real)
    assert seen and (kept / rec.MARKER).exists()
    assert go() == 0 and left(old) == []
    old.linux.rollback(old.linux.back_plan("user-unit"))
    real(kept)
    kept.mkdir()  # cut off between the marker and the folder itself
    assert go() == 0 and left(old) == [] and (kept / rec.MARKER).exists()


@linux_only
def test_a_folder_that_is_not_ours_stays(tmp_path):
    (tmp_path / "theirs").mkdir()
    (tmp_path / "theirs" / "file").write_text("x", encoding="utf-8")
    assert not util.remove_tree(tmp_path / "theirs") and (tmp_path / "theirs" / "file").exists()
    (tmp_path / "link").symlink_to(tmp_path / "theirs")
    (tmp_path / "theirs" / rec.MARKER).write_text("", encoding="utf-8")
    with pytest.raises(OSError):
        util.remove_tree(tmp_path / "link")
    assert (tmp_path / "theirs" / "file").exists()


@linux_only
def test_a_disk_that_is_full_from_any_step_on(old):
    """Every write fails from there on; what only renames or removes still works, as on a full disk."""
    def full(step, number, at):
        if at and number >= at and step in ("write", "os.mkdir"):
            raise OSError(28, "No space left on device")

    put_down(old)
    _, steps = child(old, 0, full)
    for at in range(1, steps + 1):
        put_down(old)
        code, _ = child(old, at, full)
        said = (old.tmp / "said.txt").read_text(encoding="utf-8")
        assert code == 0 or as_it_was(old), f"step {at} of {steps}: {said}"
        assert code in (0, 2) and old.running.exists() and left(old) == [], f"step {at} of {steps}: {said}"


@linux_only
def test_rollback_by_hand_on_a_full_disk_stops_nothing(old, monkeypatch):
    assert go() == 0
    before = snapshot(old.linux.user_opt().parent), (old.tmp / "user" / "install.json").read_bytes()
    (old.tmp / "fake-bin" / "log").unlink()

    def full(path, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(previous, "_write", full)
    with pytest.raises(util.Stop, match="No space left on device(?s:.*)Nothing was changed"):
        old.linux.rollback(old.linux.back_plan("user-unit"))
    assert before == (snapshot(old.linux.user_opt().parent), (old.tmp / "user" / "install.json").read_bytes())
    assert not (old.tmp / "fake-bin" / "log").exists() and not (old.tmp / "user" / "previous.new").exists()


@linux_only
def test_after_a_power_cut_the_old_one_is_there_before_the_server_starts(old):
    """Both end at once, the update and its watcher; the next start of the computer runs the unit's line."""
    def cut(step, number, at):
        if number == at:
            os.kill(os.getpid(), signal.SIGKILL)

    (old.tmp / "fake-bin" / "systemd-run").write_text("#!/bin/sh\n", encoding="utf-8")  # no watcher
    put_down(old)
    _, steps = child(old, 0, cut)
    cuts = 0
    for at in range(1, steps + 1, 3):
        put_down(old)
        child(old, at, cut)
        unit = old.unit.with_name("rdp-kit-server-goback.service")
        old.running.unlink(missing_ok=True)
        if unit.exists() and (old.tmp / "user" / "goback" / "goback.sh").exists():
            line = next(x for x in unit.read_text(encoding="utf-8").splitlines() if x.startswith("ExecStart="))
            armed = (old.tmp / "user" / "goback" / "armed").exists()
            subprocess.run(shlex.split(line.removeprefix("ExecStart=")), check=True)
            cuts += armed
            assert left(old) == [] and (as_it_was(old) or not armed)
        old.running.write_text("", encoding="utf-8")  # the server's own unit, enabled as ever
        assert as_it_was(old) or rec.load(old.tmp / "user").tool_version == NEW, f"step {at} of {steps}"
    assert cuts > 5


@linux_only
def test_an_update_that_hangs_is_ended_and_the_old_one_comes_back(old, monkeypatch):
    from rdp_kit_server import goback

    monkeypatch.setattr(goback, "LONGEST", 1)
    monkeypatch.setattr(previous, "keep", lambda *a, **k: time.sleep(30))
    code, _ = child(old, 0, lambda *a: None)
    settle(old)
    assert code == -signal.SIGKILL and as_it_was(old) and left(old) == []


@linux_only
def test_one_update_at_a_time_and_a_dead_ones_leftovers(old, monkeypatch, capsys):
    from rdp_kit_server import goback

    unit, record = old.unit, old.tmp / "user" / "install.json"
    (old.tmp / "fake-bin" / "systemd-run").write_text("#!/bin/sh\n", encoding="utf-8")  # no watcher
    first = goback.Guard("user", record, old.linux.user_opt(), unit)
    first.arm()
    assert go() == 2 and as_it_was(old) and (first.folder / "armed").exists()
    assert "An update is running here now." in capsys.readouterr().out
    first._open()  # it died, and its watcher too
    old.running.unlink()
    assert go() == 2 and as_it_was(old) and left(old) == []
    assert "the server from before it is back now. Run this once more." in capsys.readouterr().out
    first.arm()
    first._open()
    old.running.unlink()
    with pytest.raises(util.Stop, match="was cut off: the server from before it is back now"):  # by hand
        old.linux.install("user-unit", None, old.next, listen=None)
    assert as_it_was(old) and left(old) == []
    first.arm()
    (first.folder / "armed").unlink()
    first._open()
    old.linux.remove_previous("user-unit")  # uninstall
    assert left(old) == [] and go() == 0


@linux_only
def test_the_keys_reach_the_one_that_waits_too():
    code = ("import os, signal, subprocess, sys\nfrom rdp_kit_server import update\n"
            "with update.outlast():\n    os.kill(os.getpid(), signal.SIGINT); os.kill(os.getpid(), signal.SIGQUIT)\n"
            "    print(subprocess.call([sys.executable, '-c', 'import signal; "
            "print(signal.getsignal(signal.SIGINT) is signal.default_int_handler, flush=True)']))\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8")
    assert done.stdout.split() == ["True", "0"], done.stderr


# --- a drop-in that sets ExecStart= -------------------------------------------------------------------


def pinned(box, program="/bin/sh", port=3388):
    """The administrator's own command line, with the address people reach this computer at."""
    pin = box.unit.with_name(f"{box.unit.name}.d") / "pin.conf"
    pin.parent.mkdir(parents=True)
    pin.write_text(f"[Service]\nExecStart=\nExecStart={program} /bind-address:127.0.0.2 /port:{port}\n",
                   encoding="utf-8")
    return pin


@linux_only
@pytest.mark.parametrize("kept", [True, False], ids=["its program stays", "its program goes"])
def test_update_asks_nothing_about_a_drop_in_and_leaves_it(old, monkeypatch, capsys, kept):
    """A question while the server is stopped waited until the guard ended the good update, and a yes could
    take away the one address the person who types comes in at."""
    gone = old.linux.user_opt() / "bin" / "x-old"
    gone.write_text("", encoding="utf-8")
    pin = pinned(old, "/bin/sh" if kept else gone)
    text = pin.read_bytes()
    monkeypatch.setattr(old.linux, "asks", lambda: True)
    assert go() == (0 if kept else 2)
    out = capsys.readouterr().out
    assert list(pin.parent.iterdir()) == [pin] and pin.read_bytes() == text and left(old) == []
    if kept:
        assert rec.load(old.tmp / "user").tool_version == NEW and f"!! {pin} sets ExecStart= itself" in out
    else:  # the server is never stopped
        assert as_it_was(old) and "Nothing has been changed. Retire it by hand" in out
        assert not (old.tmp / "fake-bin" / "log").exists()


@linux_only
def test_killed_at_any_step_the_drop_in_is_where_it_was(old, monkeypatch):
    def kill(step, number, at):
        if number == at:
            os.kill(os.getpid(), signal.SIGKILL)

    pin = pinned(old)
    monkeypatch.setattr(old.linux, "asks", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *_: "y")
    put_down(old)
    _, steps = child(old, 0, kill)
    for at in range(3, steps + 1, 5):
        put_down(old)
        code, _ = child(old, at, kill)
        settle(old)
        assert code == -signal.SIGKILL and list(pin.parent.iterdir()) == [pin], f"step {at} of {steps}"
        assert as_it_was(old) or rec.load(old.tmp / "user").tool_version == NEW, f"step {at} of {steps}"


def dead(box, folder=None):
    """An update that was cut off after the stop, and its watcher with it."""
    from rdp_kit_server import goback

    (box.tmp / "fake-bin" / "systemd-run").write_text("#!/bin/sh\n", encoding="utf-8")
    record = (folder or box.tmp / "user") / "install.json"
    guard = goback.Guard("user", record, box.linux.user_opt(), box.unit)
    guard.arm()
    guard._open()
    box.running.unlink()
    return guard


@linux_only
def test_nobody_else_can_hold_the_guards_lock(old):
    """A file another user may open is a lock that user may hold: each step of the guard waited 60 seconds."""
    guard = dead(old)
    assert guard.folder.stat().st_mode & 0o777 == 0o700


@linux_only
def test_a_way_back_that_does_not_end_in_time_goes_on_without_the_update(old, monkeypatch, capsys):
    """The stop hangs longer than the command waits for its script (120 s; here 1)."""
    from rdp_kit_server import goback

    ctl, slow = old.tmp / "fake-bin" / "systemctl", old.tmp / "fake-bin" / "slow"
    ctl.write_text(ctl.read_text(encoding="utf-8").replace(
        "    stop) rm", '    stop) [ ! -e "$FAKE/slow" ] || sleep 3; rm'), encoding="utf-8")
    real = goback.run
    monkeypatch.setattr(goback, "run", lambda cmd, **k: real(cmd, **({"timeout": 1} | k)))

    def broken(*a, **k):
        slow.write_text("", encoding="utf-8")
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(old.linux, "write_whole", broken)
    assert go() == 2
    assert (old.tmp / "user" / "goback" / "armed").exists() and not old.running.exists()
    out = capsys.readouterr().out
    assert "is not back yet. That goes on by itself" in out and "Not updated: the server is version" not in out
    settle(old, 20)
    assert as_it_was(old) and left(old) == []


@linux_only
def test_a_way_back_that_fails_keeps_its_guard_for_the_next_try(old):
    guard = dead(old)
    kept = previous.server_of(old.linux.user_opt())  # cut off with the new server in place
    old.linux.user_opt().rename(kept)
    shutil.copytree(old.next.path, old.linux.user_opt())
    mv = old.tmp / "fake-bin" / "mv"
    mv.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    mv.chmod(0o755)
    script = guard.folder / "goback.sh"
    for word in "now", "watch", "boot":
        assert subprocess.run(["/bin/sh", str(script), word], check=False).returncode == 1
        assert (guard.folder / "armed").exists() and (kept / "MANIFEST").exists()
    with pytest.raises(util.Stop, match="is not back yet. Run this again in a few minutes"):
        old.linux.install("user-unit", None, old.next, listen=None)
    assert (guard.folder / "armed").exists() and (kept / "MANIFEST").exists()
    mv.unlink()
    assert subprocess.run(["/bin/sh", str(script), "boot"], check=False).returncode == 0
    assert as_it_was(old) and left(old) == []


@linux_only
def test_an_old_server_that_does_not_start_keeps_the_guard_until_a_person_is_there(old):
    guard = dead(old)
    ctl = old.tmp / "fake-bin" / "systemctl"
    text = ctl.read_text(encoding="utf-8")
    ctl.write_text(text.replace("    start|", "    start) exit 1;;\n    "), encoding="utf-8")
    assert not guard.restore() and (guard.folder / "armed").exists()
    with pytest.raises(util.Stop, match="in its place again, but it does not start. Run this once more"):
        old.linux.install("user-unit", None, old.next, listen=None)
    assert left(old) == []  # an install by hand may repair it
    ctl.write_text(text, encoding="utf-8")
    assert old.linux.install("user-unit", None, old.next, listen=None).tool_version == NEW


@linux_only
def test_after_a_power_cut_a_folder_name_with_a_space_is_no_hindrance(old):
    folder = old.tmp / 'my "own" 100% $HOME state'
    folder.mkdir()
    shutil.copy(old.tmp / "user" / "install.json", folder)
    guard = dead(old, folder)
    lines = guard.boot.read_text(encoding="utf-8").splitlines()
    words = shlex.split(next(x for x in lines if x.startswith("ExecStart=")).removeprefix("ExecStart="))
    assert words == ["/bin/sh", str(guard.folder / "goback.sh").replace("%", "%%").replace("$", "$$"), "boot"]
    mounts = shlex.split(next(x for x in lines if x.startswith("RequiresMountsFor=")).partition("=")[2])
    assert mounts == [str(p).replace("%", "%%") for p in (guard.folder, old.linux.user_opt())]
    subprocess.run([w.replace("%%", "%").replace("$$", "$") for w in words], check=True)  # as systemd reads it
    assert old.running.exists() and not guard.folder.exists()


@linux_only
def test_uninstall_beside_a_running_update_changes_nothing(old, monkeypatch, capsys):
    from rdp_kit_server import goback

    guard = goback.Guard("user", old.tmp / "user" / "install.json", old.linux.user_opt(), old.unit)
    guard.arm()
    try:
        before = snapshot(old.linux.user_opt().parent), snapshot(guard.folder)
        assert cli._do(cli._inner_parser().parse_args(["uninstall", "--mode", "user-unit"])) == 2
        assert "An update is running here now. Nothing was changed." in capsys.readouterr().out
        assert before == (snapshot(old.linux.user_opt().parent), snapshot(guard.folder)) and as_it_was(old)
    finally:
        guard.disarm()
    assert cli._do(cli._inner_parser().parse_args(["uninstall", "--mode", "user-unit"])) == 0


@linux_only
@pytest.mark.parametrize("mode", ["user-unit", "sesman"])
def test_with_both_kinds_installed_an_update_replaces_neither(old, capsys, mode):
    """`update` looks at the session manager's; whichever of the two install then picks, it refuses."""
    other = rec.new(rec.system_dir(), mode="sesman", port=3388, server_version="1", kit_release="k")
    other.add("unit", name="freerdp-shadow-sesman.service", scope="system")
    before = other.path.read_bytes()
    assert cli._do(cli._inner_parser().parse_args(["install", "--mode", mode, "--go-back"])) == 2
    assert "already installed the server here as" in capsys.readouterr().out
    assert as_it_was(old) and other.path.read_bytes() == before and left(old) == []


# --- who answers ----------------------------------------------------------------------------------


def listener(address, reply):
    """A port of this computer: reply None takes the connection and says nothing."""
    server = socket.create_server((address, 0) if isinstance(address, str) else address)

    def serve():
        while True:
            try:
                peer, _ = server.accept()
            except OSError:
                return
            asked = peer.recv(64)
            if reply is not None and asked == update.ASK:
                peer.sendall(reply)
                peer.close()

    threading.Thread(target=serve, daemon=True).start()
    return server


CONFIRM = bytes.fromhex("030000130ed000001234000201080002000000")


@linux_only
def test_only_rdps_own_answer_counts_and_every_address_that_answered(monkeypatch):
    first = listener("127.0.0.1", CONFIRM)
    port = first.getsockname()[1]
    second = listener(("127.0.0.2", port), None)
    record = rec.Record(mode="user-unit", port=port, server_version="1", kit_release="1", bind="127.0.0.1,127.0.0.2")
    monkeypatch.setattr(update, "STEADY", 0)
    real = update.speaks_rdp
    monkeypatch.setattr(update, "speaks_rdp", lambda a, p, m: real(a, p, m, 0.3))
    assert update.answering(record) == {"127.0.0.1"}  # the other takes the connection and is silent
    assert update.accepted(record, {"127.0.0.1"}, 0) and not update.accepted(record, {"127.0.0.1", "127.0.0.2"}, 0.5)
    first.close()
    second.close()


@linux_only
def test_the_session_manager_turns_a_request_without_a_name_away(monkeypatch, tmp_path):
    """What it does (freerdp-shadow-sesman, "the client named no user"): reads the request, closes."""
    port_of = listener("127.0.0.1", b"")
    mute = listener("127.0.0.1", None)
    assert update.speaks_rdp("127.0.0.1", port_of.getsockname()[1], True)
    assert not update.speaks_rdp("127.0.0.1", port_of.getsockname()[1], False)
    assert not update.speaks_rdp("127.0.0.1", mute.getsockname()[1], True, 0.3)
    from rdp_kit_server import linux

    monkeypatch.setattr(linux, "OPT", tmp_path)
    program = tmp_path / "bin" / "freerdp-shadow-cli"
    program.parent.mkdir()
    record = rec.Record(mode="sesman", port=port_of.getsockname()[1], server_version="1", kit_release="1")
    program.write_text("#!/bin/sh\necho /bind-address:..\n", encoding="utf-8")
    program.chmod(0o755)
    assert update.answering(record) == {"127.0.0.1", update.USERS}
    program.write_text("#!/bin/sh\necho 'error while loading shared libraries' >&2; exit 127\n", encoding="utf-8")
    assert update.answering(record) == {"127.0.0.1"}


def test_a_server_that_dies_at_once_does_not_count(monkeypatch):
    answers = iter([{"a"}, set(), {"a"}, {"a"}])
    monkeypatch.setattr(update, "answering", lambda record: next(answers))
    monkeypatch.setattr(update, "STEADY", 0)
    assert update.accepted(None, {"a"}, 5)
    assert next(answers, "all asked") == "all asked"


@linux_only
def test_the_address_in_a_drop_in_is_the_one_that_has_to_answer(box):
    server = listener("127.0.0.2", CONFIRM)
    pin = pinned(box, port=server.getsockname()[1])
    record = rec.Record(mode="user-unit", port=1, server_version="1", kit_release="1")
    assert update.answering(record) == {"127.0.0.2"}
    pin.write_text("[Service]\nExecStart=/bin/sh /bind-address:nowhere\n", encoding="utf-8")
    where = box.linux.lis.of(record)
    assert box.linux.listens_at(where, record.mode) == where
    pin.write_text("[Service]\nExecStart=/bin/sh /port:3390\n", encoding="utf-8")
    assert box.linux.listens_at(where, record.mode).text() == "127.0.0.1:3390"
