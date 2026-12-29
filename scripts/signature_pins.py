"""Make src/*/signature_check.txt again: the packages that check a signature, every version and SHA-256 fixed.

    python scripts/signature_pins.py                          # the newest pypi-attestations
    python scripts/signature_pins.py pypi-attestations==0.0.32

Then it asks uv, without installing anything, whether each kind of computer that updates.SIGNED_ON names has a
ready-made file of every package, for every Python that updates.signed takes. A kind that has none has to leave
SIGNED_ON. An update of an app that is out there reads the list it came with: a newer list helps only the
updates after it. rdp-kit-client and rdp-kit-server have the same script and the same list. Needs uv.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

LIST = next(Path(__file__).resolve().parent.parent.glob("src/rdp_kit_*/")) / "signature_check.txt"
INDEX = ["--no-config", "--default-index", "https://pypi.org/simple/"]
KINDS = {"linux-x86_64": "x86_64-manylinux_2_28", "linux-aarch64": "aarch64-manylinux_2_28",
         "macosx-arm64": "aarch64-apple-darwin", "win-amd64": "x86_64-pc-windows-msvc"}  # SIGNED_ON: uv's name
PYTHONS = ["3.11", "3.12", "3.13", "3.14", "3.15"]
HEAD = """\
# What checks the signature of an update (signature_check.py), fetched from PyPI by uv at the first update.
# Made by scripts/signature_pins.py; not to be changed by hand.
"""


def uv(*args: str, given: str = "") -> str:
    return subprocess.run(["uv", *args], input=given, check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout


def main() -> int:
    pins = uv("pip", "compile", *INDEX, "--universal", "--python-version", PYTHONS[0], "--generate-hashes",
              "--no-build", "--no-header", "--no-annotate", "-q", "-",
              given=sys.argv[1] if sys.argv[1:] else "pypi-attestations")
    LIST.write_text(HEAD + pins, encoding="utf-8", newline="\n")
    missing = 0
    for kind, name in KINDS.items():
        for python in PYTHONS:
            with tempfile.TemporaryDirectory() as empty:
                done = subprocess.run(["uv", "pip", "install", *INDEX, "--dry-run", "--require-hashes", "--no-build",
                                       "--no-deps", "--python-platform", name, "--python-version", python, "--target",
                                       empty, "-r", str(LIST)], capture_output=True, encoding="utf-8")
            missing += bool(done.returncode)
            print(f"{kind}, Python {python}: {'every package' if not done.returncode else done.stderr}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
