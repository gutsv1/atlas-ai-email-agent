#!/usr/bin/env python3
"""Owner-identity verifier.

Reads the owner passphrase from an out-of-repo secret file and compares it to a
value supplied on stdin (constant-time). Exits 0 on match, 1 on mismatch,
2 if the secret file is missing.

The secret lives at ~/.atlas/owner_passphrase (chmod 600, never committed,
never stored in memory or the system prompt). This script holds no secret and is
safe to version.

Usage:
    printf '%s' '<passphrase>' | python3 check_owner.py && echo OWNER || echo NOT_OWNER
"""
import os
import hmac
import sys

ATLAS_HOME = os.environ.get("ATLAS_HOME", os.path.expanduser("~/.atlas"))

SECRET_PATH = os.path.join(ATLAS_HOME, "owner_passphrase")


def main() -> int:
    try:
        with open(SECRET_PATH, "r", encoding="utf-8") as fh:
            expected = fh.read().strip()
    except FileNotFoundError:
        print("NO_PASSPHRASE_FILE", file=sys.stderr)
        return 2

    provided = sys.stdin.read().strip()
    if provided and hmac.compare_digest(provided, expected):
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
