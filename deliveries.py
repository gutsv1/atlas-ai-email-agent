#!/usr/bin/env python3
"""Delivery ledger — idempotent ready -> posting -> posted state machine.

Every list deliverable (Sheet + CSV) is recorded keyed by (am_id, batch_id).
The AM front-of-house session: `list --status ready`, posts via slack_send,
then `mark-posted`. A context reset cannot double-post: mark-posted is
idempotent and `list --status ready` returns empty once posted.

    deliveries.py write  <am> <batch> --client <cid> --sheet <url> [--csv <path>] --leads N [--excluded N]
    deliveries.py read   <am> <batch>
    deliveries.py list   [--am <am>] [--status ready|posting|posted|all]
    deliveries.py claim  <am> <batch>      # ready -> posting
    deliveries.py mark-posted <am> <batch> # ready|posting -> posted (idempotent)
    deliveries.py release <am> <batch>     # posting -> ready (rollback)
"""
import json, sys, os, time, argparse
from pathlib import Path

ATLAS_HOME = os.environ.get("ATLAS_HOME", os.path.expanduser("~/.atlas"))

LEDGER = Path(os.environ.get("ATLAS_LEDGER", os.path.join(ATLAS_HOME, "deliveries")))
STATUS = ("ready", "posting", "posted")

def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def _path(am, batch):
    return LEDGER / am / f"{batch}.json"

def _load(am, batch):
    p = _path(am, batch)
    return json.loads(p.read_text()) if p.exists() else None

def _save(am, batch, d):
    p = _path(am, batch)
    p.parent.mkdir(parents=True, exist_ok=True)
    d["updated_at"] = _now()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2))
    os.replace(tmp, p)

def _out(d):
    print(json.dumps(d, ensure_ascii=False, indent=2))

def cmd_write(a):
    d = _load(a.am, a.batch) or {}
    d.update(
        schema_version=1, am_id=a.am, batch_id=a.batch, client_id=a.client,
        sheet_url=a.sheet, csv_path=a.csv, review_ask="Please review before upload.",
        counts={"leads": a.leads, "excluded": a.excluded or 0},
        created_at=d.get("created_at", _now()), posted_at=d.get("posted_at"),
    )
    if d.get("status") not in ("posted", "posting") or a.force:
        d["status"] = "ready"
    _save(a.am, a.batch, d)
    _out({"ok": True, "am": a.am, "batch": a.batch, "status": d["status"]})

def cmd_read(a):
    d = _load(a.am, a.batch)
    if d is None:
        _out({"ok": False, "error": f"no delivery for {a.am}/{a.batch}"})
        sys.exit(1)
    _out(d)

def cmd_list(a):
    ams = [a.am] if a.am else sorted(p.name for p in LEDGER.iterdir()) if LEDGER.exists() else []
    rows = []
    for am in ams:
        d = LEDGER / am
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                e = json.loads(p.read_text())
            except Exception:
                continue
            if a.status in ("all", e.get("status")):
                rows.append(e)
    _out({"ok": True, "count": len(rows), "deliveries": rows})

def _transition(a, frm, to):
    d = _load(a.am, a.batch)
    if d is None:
        _out({"ok": False, "error": f"no delivery for {a.am}/{a.batch}"}); sys.exit(1)
    if d.get("status") == to:
        _out({"ok": True, "am": a.am, "batch": a.batch, "status": to, "note": "already there"})
        return
    if d.get("status") not in frm:
        _out({"ok": False, "error": f"bad transition {d.get('status')} -> {to}"}); sys.exit(1)
    d["status"] = to
    if to == "posted":
        d["posted_at"] = _now()
    _save(a.am, a.batch, d)
    _out({"ok": True, "am": a.am, "batch": a.batch, "status": to})

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("write", "read", "claim", "mark-posted", "release"):
        s = sub.add_parser(name)
        s.add_argument("am"); s.add_argument("batch")
    w = sub.choices.get("write")
    if w is not None:
        w.add_argument("--client", required=True); w.add_argument("--sheet", required=True)
        w.add_argument("--csv"); w.add_argument("--leads", type=int, required=True)
        w.add_argument("--excluded", type=int); w.add_argument("--force", action="store_true")
    l = sub.add_parser("list")
    l.add_argument("--am"); l.add_argument("--status", default="ready", choices=("ready","posting","posted","all"))
    a = ap.parse_args()
    if a.cmd == "write": cmd_write(a)
    elif a.cmd == "read": cmd_read(a)
    elif a.cmd == "list": cmd_list(a)
    elif a.cmd == "claim": _transition(a, ("ready",), "posting")
    elif a.cmd == "mark-posted": _transition(a, ("ready","posting"), "posted")
    elif a.cmd == "release": _transition(a, ("posting",), "ready")

if __name__ == "__main__":
    main()
