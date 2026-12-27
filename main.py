#!/usr/bin/env python3
"""Sandbox entrypoint for predicted-options-all-week-01.

The grader runs this file offline. Its only job is to place the committed
bind receipt (PREDICTED.json) into the output directory, byte for byte, so
the scorer can read which predicted.gg agent this entry is bound to.
No network, no secrets, standard library only.
"""

import os
import shutil
import sys


def source_path():
    """Locate PREDICTED.json.

    In the sandbox the repository is mounted at $MAKEFUN_BOT_DIR (default
    /bot). When running locally that directory usually does not exist, so
    fall back to the directory containing this file.
    """
    bot_dir = os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    candidate = os.path.join(bot_dir, "PREDICTED.json")
    if os.path.isfile(candidate):
        return candidate
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "PREDICTED.json")


def main():
    src = source_path()
    if not os.path.isfile(src):
        # Fail loudly rather than writing an empty or partial receipt:
        # a missing bind file means the entry was never bound.
        print(f"PREDICTED.json not found (looked at {src})", file=sys.stderr)
        return 1
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "PREDICTED.json")
    # Copy raw bytes: the receipt must reach the scorer unchanged, and the
    # sandbox runs this twice expecting byte-identical output.
    shutil.copyfile(src, dst)
    print(f"copied {src} -> {dst} ({os.path.getsize(dst)} bytes)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
