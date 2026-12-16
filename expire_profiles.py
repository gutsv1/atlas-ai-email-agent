#!/usr/bin/env python3
"""
the agency profile lifecycle — 6-month (configurable) inactivity expiry.

Profiles live in profiles/<client>.json. Each profile carries a "lifecycle"
block:

    "lifecycle": {
      "created_at": "2026-08-29T00:00:00Z",   # ISO-8601, set once at creation
      "last_used":   null,                     # ISO-8601, stamped at every run start
      "expire_after_days": 180                 # per-client override of the 6-month default
    }

Anchor = last_used if set, else created_at. A profile whose anchor is older
than expire_after_days is EXPIRED.

Only the profile JSON is ever archived. The client's copy-memory ledger
(<client>.history.jsonl) is NEVER touched by this script — it stays in profiles/
forever, even while the profile itself is archived.

Commands:
    stamp <profile.json>   set last_used = now (call at run start)
    check                  read-only report of every profile's age + status
    sweep                  ARCHIVE expired profiles to profiles/_expired/ (reversible)
    restore <profile.json> bring an archived profile back from profiles/_expired/
                           and re-stamp it as used (resets its clock)
    purge                  hard-delete everything under profiles/_expired/

sweep is a soft delete: the file is moved, not destroyed, and a tombstone is
appended to profiles/_expired/_log.jsonl. restore moves it back and re-stamps it.
purge is the only irreversible step. Never hard-delete from sweep; that is what
purge is for.
"""

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent
PROFILES = REPO / "profiles"
EXPIRED = PROFILES / "_expired"
TOMBSTONE = EXPIRED / "_log.jsonl"
DEFAULT_TTL_DAYS = 180  # 6 months


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def age_days(ts):
    dt = parse_ts(ts)
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0


def load_profile(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_profile(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def lifecycle(data):
    lc = data.get("lifecycle") or {}
    ttl = lc.get("expire_after_days", DEFAULT_TTL_DAYS)
    anchor = lc.get("last_used") or lc.get("created_at")
    return lc, ttl, anchor


def profile_files():
    return sorted(
        p for p in PROFILES.glob("*.json")
        if p.name not in {"_log.jsonl"}
    )


def stamp(path_str):
    path = Path(path_str)
    if not path.is_absolute():
        path = PROFILES / path
    data = load_profile(path)
    lc = data.setdefault("lifecycle", {})
    lc["last_used"] = now_iso()
    lc.setdefault("expire_after_days", DEFAULT_TTL_DAYS)
    if not lc.get("created_at"):
        lc["created_at"] = now_iso()
    save_profile(path, data)
    print(f"stamped {path.name}: last_used={lc['last_used']}")


def check():
    rows = []
    for p in profile_files():
        data = load_profile(p)
        lc, ttl, anchor = lifecycle(data)
        d = age_days(anchor)
        if d is None:
            status = "unknown-age (no created_at/last_used)"
        elif d > ttl:
            status = f"EXPIRED ({d:.0f}d > {ttl}d)"
        else:
            status = f"active ({ttl - d:.0f}d left)"
        rows.append((p.name, ttl, anchor or "-", status))
    if not rows:
        print("no profiles")
        return
    w = max(len(r[0]) for r in rows)
    for name, ttl, anchor, status in rows:
        print(f"{name:<{w}}  ttl={ttl:>4}d  anchor={anchor}  {status}")


def sweep():
    EXPIRED.mkdir(exist_ok=True)
    moved = []
    for p in profile_files():
        data = load_profile(p)
        lc, ttl, anchor = lifecycle(data)
        d = age_days(anchor)
        if d is None or d <= ttl:
            continue
        dest = EXPIRED / p.name
        shutil.move(str(p), str(dest))
        with open(TOMBSTONE, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "moved": p.name,
                "at": now_iso(),
                "anchor": anchor,
                "age_days": round(d, 1),
                "ttl_days": ttl,
            }) + "\n")
        moved.append((p.name, round(d, 1), ttl))
    if not moved:
        print("nothing expired")
        return
    for name, d, ttl in moved:
        print(f"archived {name} (unused {d:.0f}d > {ttl}d)")
    print(f"{len(moved)} profile(s) -> profiles/_expired/  (run 'purge' to delete permanently)")


def restore(name):
    src = EXPIRED / name
    dst = PROFILES / name
    if not src.exists():
        print(f"no archived profile named {name}")
        sys.exit(1)
    if dst.exists():
        print(f"{name} already exists in profiles/ — remove it first or restore to a different name")
        sys.exit(1)
    shutil.move(str(src), str(dst))
    # re-stamp so the restored profile is active again (client is back)
    data = load_profile(dst)
    lc = data.setdefault("lifecycle", {})
    lc["last_used"] = now_iso()
    save_profile(dst, data)
    with open(TOMBSTONE, "a", encoding="utf-8") as f:
        f.write(json.dumps({"restored": name, "at": now_iso()}) + "\n")
    print(f"restored {name} -> profiles/ (re-stamped last_used={lc['last_used']})")


def purge():
    if not EXPIRED.exists():
        print("nothing to purge")
        return
    n = 0
    for p in EXPIRED.glob("*.json"):
        if p.name == "_log.jsonl":
            continue
        p.unlink()
        n += 1
    # keep the tombstone log as the record of what was purged
    print(f"purged {n} archived profile(s) (tombstone log kept at {TOMBSTONE})")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "stamp":
        if len(sys.argv) != 3:
            print("usage: expire_profiles.py stamp <profile.json>")
            sys.exit(1)
        stamp(sys.argv[2])
    elif cmd == "check":
        check()
    elif cmd == "sweep":
        sweep()
    elif cmd == "restore":
        if len(sys.argv) != 3:
            print("usage: expire_profiles.py restore <profile.json>")
            sys.exit(1)
        restore(sys.argv[2])
    elif cmd == "purge":
        purge()
    else:
        print(f"unknown command: {cmd}")
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
