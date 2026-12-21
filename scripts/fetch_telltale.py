"""Download a TelltaleDNS release for the live tests, and verify it.

    python scripts/fetch_telltale.py <file> [version]

The checksums must carry the project's signature (minisign), as its installer requires.
"""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
import platform
import subprocess
import sys
from urllib.request import urlopen

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

RELEASES = "https://github.com/paimonsoror/telltaledns/releases"
# From deploy/systemd/install.sh in the TelltaleDNS repository.
PUBLIC_KEY = "RWQSVukPYI4mZximvuqnLSiH56cyTwz6uEWQEFyWDhqvpBHC8DdyYK5T"


def main() -> None:
    """Fetch, verify and save the binary for this machine."""
    target = Path(sys.argv[1])
    path = f"download/v{sys.argv[2]}" if len(sys.argv) > 2 else "latest/download"
    base = f"{RELEASES}/{path}"

    def fetch(name: str) -> bytes:
        with urlopen(f"{base}/{name}", timeout=60) as response:
            return response.read()

    asset = f"telltale-{platform.machine()}-linux"
    sums = fetch("SHA256SUMS")
    signature = base64.b64decode(fetch("SHA256SUMS.minisig").splitlines()[1])
    key = base64.b64decode(PUBLIC_KEY)
    if signature[2:10] != key[2:10]:
        sys.exit("signed with another key")
    signed = hashlib.blake2b(sums).digest() if signature[:2] == b"ED" else sums
    Ed25519PublicKey.from_public_bytes(key[10:]).verify(signature[10:], signed)

    binary = fetch(asset)
    wanted = {
        n.lstrip("*"): h for h, n in (x.split() for x in sums.decode().splitlines())
    }
    if hashlib.sha256(binary).hexdigest() != wanted[asset]:
        sys.exit("wrong checksum")
    target.write_bytes(binary)
    target.chmod(0o755)
    print(subprocess.check_output([target.resolve(), "--version"], text=True).strip())


if __name__ == "__main__":
    main()
