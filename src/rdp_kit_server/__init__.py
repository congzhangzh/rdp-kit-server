"""rdp-kit-server: install, check and remove rdp-release-kit's FreeRDP shadow server."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("rdp-kit-server")
except PackageNotFoundError:  # a source checkout
    __version__ = "0.0.0"

# The kit's shadow port on every OS: 3389 stays free for the system's own RDP servers.
DEFAULT_PORT = 3388

# The client the connect hint names (the PO's words, 2026-11-28: it ships in the same release).
CLIENT_HINT = "uvx rdp-kit-client"
