"""rdp-kit-server: install, check and remove rdp-release-kit's FreeRDP shadow server."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("rdp-kit-server")
except PackageNotFoundError:  # a source checkout
    __version__ = "0.0.0"

# The kit's shadow port on every OS: 3389 stays free for the system's own RDP servers.
DEFAULT_PORT = 3388

# The client the connect hint names (B4b: rdp-kit-client, the kit's client, once named freerdp-tk).
# This and the README change together (tests/test_record_and_cli.py guards that).
CLIENT_HINT = "uvx rdp-kit-client"


def _tool() -> str:
    """How the user runs this tool, for the commands it prints, so they can be pasted as they are:
    "rdp-kit-server" when it is a `uv tool install` (on PATH from uv's tools folder), else
    "uvx rdp-kit-server" (the README's way, and what works from anywhere). The product owner,
    2026-12-01: a printed command must work when pasted."""
    import sys

    return "rdp-kit-server" if f"{chr(47)}uv{chr(47)}tools{chr(47)}" in sys.prefix.replace(chr(92), chr(47)) \
        else "uvx rdp-kit-server"


# the command to print before install, uninstall, doctor, desktop, allow, deny
TOOL = _tool()
