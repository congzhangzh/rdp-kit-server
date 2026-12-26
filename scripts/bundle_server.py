"""Make one wheel per platform with the FreeRDP shadow server inside.

    uv build
    python scripts/bundle_server.py dist/rdp_kit_server-*-any.whl     # adds the wheels to dist/
    python scripts/bundle_server.py --pin 20261128.1                   # bump server.lock
    python scripts/bundle_server.py --from <folder> dist/...-any.whl   # archives already downloaded

The servers are rdp-release-kit's "host" archives: self-contained, so nothing
has to be repaired the way auditwheel or delocate do. server.lock pins the kit
release and the SHA-256 of every archive, and a file that does not match stops
the build. Each archive goes in whole, its file modes kept (the programs stay
executable, the macOS app keeps the bytes its signature covers), under
rdp_kit_server/server/. The plain wheel is repacked rather than built again, so
`uv build` stays pure and a source checkout never holds a binary. The shape is
rdp-kit-client's scripts/bundle_client.py. Standard library only.
"""

import argparse
import base64
import hashlib
import io
import re
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

KIT = "https://github.com/congzhangzh/rdp-release-kit/releases/download"
LOCK = Path(__file__).resolve().parent.parent / "server.lock"
# wheel platform tag: the end of the kit's file name. The floors are the kit's
# own: glibc 2.34 (built on AlmaLinux 9, MANIFEST) and macOS 13 (the app's
# LSMinimumSystemVersion).
PLATFORMS = {
    "manylinux_2_34_x86_64": "linux-x86_64.tar.xz",
    "manylinux_2_34_aarch64": "linux-aarch64.tar.xz",
    "macosx_13_0_arm64": "macos-arm64.zip",
    "win_amd64": "windows-x86_64.zip",
    "win_arm64": "windows-aarch64.zip",
}
MUST = PLATFORMS["manylinux_2_34_x86_64"]  # the one file every kit release has; any other may be missing
PREFIX = "rdp_kit_server/server/"
ZIP_TIME = (2020, 1, 1, 0, 0, 0)  # the same input gives the same wheel


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=300) as response:
        return response.read()


def read_lock(path: Path = LOCK) -> dict[str, str]:
    """{file name: SHA-256} of the kit's files."""
    pairs = (line.split() for line in path.read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#"))
    return {name: sha for sha, name in pairs}


def lock_release(path: Path = LOCK) -> str:
    """The kit release the files come from: its `# release` line (older file names
    carry the FreeRDP version, which is not the kit's release)."""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# release "):
            return line.split()[2]
    sys.exit(f"{path.name} has no '# release' line")


def pin(version: str, path: Path = LOCK, sums: str | None = None) -> None:
    if sums is None:
        sums = fetch(f"{KIT}/{version}/SHA256SUMS").decode("utf-8")
    # The file names carried FreeRDP's version up to 20261128.3 (freerdp-host-20261128.2-...) and
    # carry the kit release from B4a on (freerdp-host-<kit>-...): either form is taken; when a
    # release carries both for a platform, the one named by the kit release.
    lines = []
    for end in PLATFORMS.values():
        found = [line for line in sums.splitlines()
                 if line.split() and line.split()[-1].startswith("freerdp-host-") and line.endswith(end)]
        if len(found) > 1:
            found = [line for line in found if line.split()[-1].startswith(f"freerdp-host-{version}-")]
        if not found and end != MUST:  # the kit had no machine for that system, or it failed there
            print(f"release {version}: no server for {end}; its users keep the version before")
            continue
        if len(found) != 1:
            sys.exit(f"release {version}: {len(found)} servers end with {end}, not one")
        lines += found
    head = path.read_text(encoding="utf-8").partition("\n\n")[0].rstrip()
    path.write_text(head + "\n\n" + f"# release {version}\n"
                    + "\n".join(sorted(lines, key=lambda s: s.split()[1])) + "\n",
                    encoding="utf-8")
    print(f"{path.name}: release {version}")


def archive_files(data: bytes, name: str) -> dict[str, tuple[bytes, int]]:
    """{path: (contents, mode)} of every file of a kit archive, the path relative
    to the archive's one top folder."""
    found = {}
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                mode = (info.external_attr >> 16) & 0o7777
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    sys.exit(f"{name}: {info.filename} is a symbolic link; a wheel cannot hold one")
                found[info.filename] = (z.read(info), mode or 0o644)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as t:
            for member in t:
                if member.issym() or member.islnk():
                    sys.exit(f"{name}: {member.name} is a link; a wheel cannot hold one")
                if member.isfile():
                    found[member.name] = (t.extractfile(member).read(), member.mode & 0o7777)
    tops = {p.split("/", 1)[0] for p in found}
    if len(tops) != 1:
        sys.exit(f"{name}: expected one top folder, found {sorted(tops)}")
    return {p.split("/", 1)[1]: v for p, v in found.items()}


def record_line(path: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{path},sha256={digest},{len(data)}"


def bundle(wheel: Path, tag: str, files: dict[str, tuple[bytes, int]], out: Path) -> Path:
    """The wheel again, tagged for one platform, with the server in
    rdp_kit_server/server/ (package data, not the wheel's scripts: the server's
    programs must not land on PATH)."""
    name, version = wheel.name.split("-")[:2]
    info = f"{name}-{version}.dist-info"
    target = out / f"{name}-{version}-py3-none-{tag}.whl"
    if "MANIFEST" not in files:
        sys.exit(f"{tag}: the archive has no MANIFEST")
    with zipfile.ZipFile(wheel) as z:
        entries = {i.filename: (z.read(i), 0o644) for i in z.infolist()
                   if i.filename != f"{info}/RECORD"}
    text = entries[f"{info}/WHEEL"][0].decode("utf-8")
    text = re.sub(r"^Tag: .*$", f"Tag: py3-none-{tag}", text, flags=re.MULTILINE)
    entries[f"{info}/WHEEL"] = (text.replace("Root-Is-Purelib: true",
                                             "Root-Is-Purelib: false").encode("utf-8"), 0o644)
    server = {PREFIX + path: value for path, value in files.items()}
    merged = {**entries, **server}
    ordered = [*sorted(p for p in merged if not p.startswith(info)),
               *sorted(p for p in merged if p.startswith(info))]
    record = [record_line(p, merged[p][0]) for p in ordered] + [f"{info}/RECORD,,"]
    merged[f"{info}/RECORD"] = (("\n".join(record) + "\n").encode("utf-8"), 0o644)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in [*ordered, f"{info}/RECORD"]:
            data, mode = merged[path]
            entry = zipfile.ZipInfo(path, ZIP_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3  # Unix, so installers read the mode below
            entry.external_attr = (0o100000 | (0o755 if mode & 0o111 else 0o644)) << 16
            z.writestr(entry, data)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("wheel", nargs="?", type=Path, help="the plain wheel from uv build")
    parser.add_argument("--pin", metavar="RELEASE", help="write that kit release to server.lock")
    parser.add_argument("--from", dest="folder", type=Path,
                        help="take the archives from this folder instead of the kit's release")
    parser.add_argument("--only", metavar="TAG", action="append",
                        help="only this platform tag (repeatable)")
    args = parser.parse_args()
    if args.pin:
        return pin(args.pin)
    if not args.wheel:
        parser.error("name the wheel, or --pin a release")
    lock = read_lock()
    release = lock_release()
    for tag, end in PLATFORMS.items():
        if args.only and tag not in args.only:
            continue
        if end != MUST and not any(n.endswith(end) for n in lock):
            print(f"release {release} has no server for {end}: no wheel for it")
            continue
        name = next(n for n in lock if n.endswith(end))
        data = ((args.folder / name).read_bytes() if args.folder
                else fetch(f"{KIT}/{release}/{name}"))
        if hashlib.sha256(data).hexdigest() != lock[name]:
            sys.exit(f"{name}: not the file server.lock pins")
        files = archive_files(data, name)
        # the kit release, which MANIFEST cannot name (the kit picks it after the build)
        files["KIT_RELEASE"] = (f"{release}\n".encode("utf-8"), 0o644)
        files["ARCHIVE"] = (f"{name}\n".encode("utf-8"), 0o644)
        done = bundle(args.wheel, tag, files, args.wheel.parent)
        print(f"{done.name}: {done.stat().st_size / 1048576:.1f} MiB")


if __name__ == "__main__":
    main()
