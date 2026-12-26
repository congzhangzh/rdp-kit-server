"""The script that puts the server into the wheels (no network, a fake server)."""

import hashlib
import importlib.util
import io
import sys
import tarfile
import zipfile
from base64 import urlsafe_b64encode
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "bundle_server.py"
spec = importlib.util.spec_from_file_location("bundle_server", SCRIPT)
bundle_server = importlib.util.module_from_spec(spec)
sys.modules["bundle_server"] = bundle_server
spec.loader.exec_module(bundle_server)

INFO = "rdp_kit_server-1.2.3.dist-info"


def plain_wheel(folder: Path) -> Path:
    wheel = folder / "rdp_kit_server-1.2.3-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("rdp_kit_server/cli.py", "pass\n")
        z.writestr(f"{INFO}/METADATA", "Name: rdp-kit-server\n")
        z.writestr(f"{INFO}/WHEEL", "Root-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(f"{INFO}/RECORD", "stale\n")
    return wheel


def tar_xz(files: dict[str, tuple[bytes, int]]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:xz") as t:
        for path, (data, mode) in files.items():
            info = tarfile.TarInfo(path)
            info.size = len(data)
            info.mode = mode
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


def zipped(files: dict[str, tuple[bytes, int]]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for path, (data, mode) in files.items():
            info = zipfile.ZipInfo(path)
            info.external_attr = (0o100000 | mode) << 16
            z.writestr(info, data)
    return out.getvalue()


HOST = {"top/MANIFEST": (b"FreeRDP's shadow server for Linux 20261128.2, x86_64", 0o644),
        "top/bin/freerdp-shadow-cli": (b"program", 0o755),
        "top/freerdp-shadow.service": (b"[Unit]", 0o644)}


@pytest.mark.parametrize("pack,name", [(tar_xz, "x.tar.xz"), (zipped, "x.zip")])
def test_an_archive_gives_every_file_with_its_mode(pack, name):
    files = bundle_server.archive_files(pack(HOST), name)
    assert files == {"MANIFEST": HOST["top/MANIFEST"], "bin/freerdp-shadow-cli": (b"program", 0o755),
                     "freerdp-shadow.service": (b"[Unit]", 0o644)}


def test_two_top_folders_stop_the_build():
    with pytest.raises(SystemExit, match="one top folder"):
        bundle_server.archive_files(tar_xz({**HOST, "other/x": (b"", 0o644)}), "x.tar.xz")


def test_a_symlink_stops_the_build():
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:xz") as t:
        link = tarfile.TarInfo("top/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "MANIFEST"
        t.addfile(link)
    with pytest.raises(SystemExit, match="link"):
        bundle_server.archive_files(out.getvalue(), "x.tar.xz")


def test_the_wheel_is_tagged_and_carries_the_server(tmp_path):
    files = bundle_server.archive_files(tar_xz(HOST), "x.tar.xz")
    files["KIT_RELEASE"] = (b"20261128.1\n", 0o644)
    done = bundle_server.bundle(plain_wheel(tmp_path), "manylinux_2_34_x86_64", files, tmp_path)
    assert done.name == "rdp_kit_server-1.2.3-py3-none-manylinux_2_34_x86_64.whl"
    with zipfile.ZipFile(done) as z:
        wheel = z.read(f"{INFO}/WHEEL").decode("utf-8")
        assert "Tag: py3-none-manylinux_2_34_x86_64" in wheel and "Root-Is-Purelib: false" in wheel
        cli = z.getinfo("rdp_kit_server/server/bin/freerdp-shadow-cli")
        assert cli.external_attr >> 16 == 0o100755
        assert z.getinfo("rdp_kit_server/server/MANIFEST").external_attr >> 16 == 0o100644
        assert z.read("rdp_kit_server/server/KIT_RELEASE") == b"20261128.1\n"
        # the RECORD lists every file with its hash, the wheel's own RECORD last
        record = z.read(f"{INFO}/RECORD").decode("utf-8").splitlines()
        assert record[-1] == f"{INFO}/RECORD,,"
        digest = urlsafe_b64encode(hashlib.sha256(b"program").digest()).rstrip(b"=").decode()
        assert f"rdp_kit_server/server/bin/freerdp-shadow-cli,sha256={digest},7" in record
        assert len(record) == len(z.namelist())


def test_a_wheel_without_manifest_stops(tmp_path):
    with pytest.raises(SystemExit, match="MANIFEST"):
        bundle_server.bundle(plain_wheel(tmp_path), "win_amd64", {"x": (b"", 0o644)}, tmp_path)


def test_the_lock_names_one_server_per_platform_and_its_release():
    lock = bundle_server.read_lock()
    ends = [e for e in bundle_server.PLATFORMS.values()
            if e == bundle_server.MUST or any(n.endswith(e) for n in lock)]  # it may lack any other
    assert len(lock) == len(ends)
    for end in ends:
        assert sum(name.endswith(end) for name in lock) == 1, end
    assert all(len(sha) == 64 for sha in lock.values())
    assert bundle_server.lock_release().count(".") == 1


def test_pin_keeps_the_head_and_takes_the_servers_only(tmp_path):
    lock = tmp_path / "server.lock"
    lock.write_text("# head\n# more\n\n# release 1\nold  freerdp-host-1-linux-x86_64.tar.xz\n", encoding="utf-8")
    sums = "\n".join(f"{'a' * 64}  freerdp-host-2-{end}" for end in bundle_server.PLATFORMS.values())
    sums += f"\n{'b' * 64}  sdl3-freerdp-2-linux-x86_64.tar.xz\n{'c' * 64}  freerdp-host-2-macos-x86_64.zip\n"
    bundle_server.pin("20261201.1", lock, sums)
    text = lock.read_text(encoding="utf-8")
    assert text.startswith("# head\n# more\n\n# release 20261201.1\n")
    assert "sdl3" not in text and "old" not in text
    assert len(bundle_server.read_lock(lock)) == len(bundle_server.PLATFORMS)


def test_pin_takes_either_name_form_and_prefers_the_kit_release(tmp_path):
    lock = tmp_path / "server.lock"
    lock.write_text("# head\n\n# release 1\n", encoding="utf-8")
    ends = list(bundle_server.PLATFORMS.values())
    # B4a's form only: freerdp-host-<kit>-...
    bundle_server.pin("20261201.1", lock, "\n".join(f"{'a' * 64}  freerdp-host-20261201.1-{e}" for e in ends))
    assert all(n.startswith("freerdp-host-20261201.1-") for n in bundle_server.read_lock(lock))
    # both forms in one release (the switch): the kit release's name wins
    both = [f"{'a' * 64}  freerdp-host-20261128.4-{e}" for e in ends]
    both += [f"{'b' * 64}  freerdp-host-20261201.2-{e}" for e in ends]
    bundle_server.pin("20261201.2", lock, "\n".join(both))
    names = bundle_server.read_lock(lock)
    assert len(names) == len(ends) and all(n.startswith("freerdp-host-20261201.2-") for n in names)
    # a platform missing is refused
    with pytest.raises(SystemExit):
        bundle_server.pin("20261201.3", lock, "\n".join(f"{'a' * 64}  freerdp-host-x-{e}" for e in ends[1:]))


def test_pin_goes_on_without_any_system_but_linux_x86_64(tmp_path, capsys, monkeypatch):
    """The kit had no machine for a system, or it failed there: the kit release has no file of
    it. The lock then lacks it, no wheel is made for it, and the others are made as ever. Only
    Linux x86_64's missing file stops the pin."""
    lock = tmp_path / "server.lock"
    lock.write_text("# head\n\n# release 1\n", encoding="utf-8")
    ends = list(bundle_server.PLATFORMS.values())
    sha = bundle_server.hashlib.sha256(b"x").hexdigest()

    def sums_without(missing):
        return "\n".join(f"{sha}  freerdp-host-20261223.2-{e}" for e in ends if e not in missing)

    with pytest.raises(SystemExit, match="0 servers end with linux-x86_64"):
        bundle_server.pin("20261223.2", lock, sums_without([bundle_server.MUST]))

    optional = {tag: end for tag, end in bundle_server.PLATFORMS.items() if end != bundle_server.MUST}
    assert len(optional) == len(ends) - 1
    read_lock = bundle_server.read_lock
    for gone in [[tag] for tag in optional] + [list(optional)]:
        files = [optional[tag] for tag in gone]
        bundle_server.pin("20261223.2", lock, sums_without(files))
        said = capsys.readouterr().out
        assert all(f"no server for {end}" in said for end in files)
        names = read_lock(lock)
        assert len(names) == len(ends) - len(gone)
        assert not any(n.endswith(end) for n in names for end in files)
        assert_wheels_without(gone, names, tmp_path, monkeypatch)


def assert_wheels_without(gone, names, tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(bundle_server, "read_lock", lambda: names)
    monkeypatch.setattr(bundle_server, "lock_release", lambda: "20261223.2")
    monkeypatch.setattr(bundle_server, "fetch", lambda url: b"x")
    monkeypatch.setattr(bundle_server, "archive_files", lambda data, name: {"MANIFEST": (b"", 0o644)})
    monkeypatch.setattr(bundle_server, "bundle", lambda wheel, tag, files, out: made.append(tag) or SCRIPT)
    monkeypatch.setattr(sys, "argv", ["bundle_server.py", str(plain_wheel(tmp_path))])
    bundle_server.main()
    assert made == [t for t in bundle_server.PLATFORMS if t not in gone]
