#!/usr/bin/env python3
"""Puts Apple's Firmware-4.3.1.1 where the catalog build can read it, for the workflow or a fresh checkout.

    python3 tools/fetch_stock.py --out PATH

The building needs Apple's firmware, which no repository may hold. This takes it from RAINBOS_STOCK_URL, a URL
kept as a secret: a presigned link to private storage, or a GitHub API asset URL of a private repository's release,
in which case RAINBOS_STOCK_TOKEN, also a secret, is a token that can read it. Without the URL it copies the file
named by RAINBOW_STOCK. Either way it refuses a file whose SHA-256 is not Apple's Firmware-4.3.1.1's, as the
firmware repository's core/build.py records it. Write it outside the repository, such as $RUNNER_TEMP.
"""

import argparse
import hashlib
import os
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def stock_sha256():
    sys.path.insert(0, str(ROOT))
    import firmware  # noqa: F401, puts the firmware's core/ on the import path
    from build import STOCK_SHA256
    return STOCK_SHA256


def fetch(out, url=None, token=None, local=None, expect=None):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if url:
        request = urllib.request.Request(url, headers={"Accept": "application/octet-stream"})
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(request) as response, open(out, "wb") as f:
            shutil.copyfileobj(response, f)
    elif local:
        shutil.copy(local, out)
    else:
        sys.exit("Set RAINBOS_STOCK_URL (and RAINBOS_STOCK_TOKEN if it needs one), or RAINBOW_STOCK to a local copy")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    if digest != (expect or stock_sha256()):
        out.unlink()
        sys.exit(f"The firmware fetched has SHA-256 {digest}, not Apple's Firmware-4.3.1.1's")
    print(f"Apple's Firmware-4.3.1.1 at {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, required=True, help="where to write it, outside the repository")
    a = ap.parse_args()
    fetch(a.out, os.environ.get("RAINBOS_STOCK_URL"), os.environ.get("RAINBOS_STOCK_TOKEN"),
          os.environ.get("RAINBOW_STOCK"))


if __name__ == "__main__":
    main()
