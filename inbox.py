#!/usr/bin/env python3
"""AM -> worker inbox. One message = one file = idempotent intake.

The AM front-of-house session writes intakes/questions/feedback/instructions
here; the drain worker (or Detroit) drains them. Nothing is ever dropped: each
entry stays `new` until `mark-handled`.

    inbox.py add  <am> --kind intake|question|feedback|instruction --text "..." [--client <cid>] [--json '...']
    inbox.py list [--am <am>] [--status new|handled|all]
    inbox.py mark-handled <am> <id>
"""
import json, sys, os, time, argparse
from pathlib import Path

ATLAS_HOME = os.environ.get("ATLAS_HOME", os.path.expanduser("~/.atlas"))

INBOX = Path(os.environ.get("ATLAS_INBOX", os.path.join(ATLAS_HOME, "inbox")))
KINDS = ("intake", "question", "feedback", "instruction")

def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def _id():
    return f"{int(time.time()*1e6):016x}"

def cmd_add(a):
    d = {
        "schema_version": 1, "id": _id(), "am_id": a.am, "kind": a.kind,
        "text": a.text, "client_id": a.client, "created_at": _now(), "status": "new",
    }
    if a.json:
        try:
            d["payload"] = json.loads(a.json)
        except json.JSONDecodeError as e:
            print(json.dumps({"ok": False, "error": f"bad --json: {e}"})); sys.exit(1)
    p = INBOX / a.am / f"{d['id']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2))
    print(json.dumps({"ok": True, "am": a.am, "id": d["id"]}))

def cmd_list(a):
    ams = [a.am] if a.am else sorted(p.name for p in INBOX.iterdir()) if INBOX.exists() else []
    rows = []
    for am in ams:
        d = INBOX / am
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                e = json.loads(p.read_text())
            except Exception:
                continue
            if a.status in ("all", e.get("status")):
                rows.append(e)
    print(json.dumps({"ok": True, "count": len(rows), "items": rows}, ensure_ascii=False, indent=2))

def cmd_mark_handled(a):
    p = INBOX / a.am / f"{a.id}.json"
    if not p.exists():
        print(json.dumps({"ok": False, "error": f"no inbox item {a.am}/{a.id}"})); sys.exit(1)
    d = json.loads(p.read_text())
    d["status"] = "handled"
    d["handled_at"] = _now()
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2))
    print(json.dumps({"ok": True, "am": a.am, "id": a.id, "status": "handled"}))

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ad = sub.add_parser("add"); ad.add_argument("am")
    ad.add_argument("--kind", choices=KINDS, required=True)
    ad.add_argument("--text", required=True); ad.add_argument("--client"); ad.add_argument("--json")
    ls = sub.add_parser("list"); ls.add_argument("--am"); ls.add_argument("--status", default="new", choices=("new","handled","all"))
    mh = sub.add_parser("mark-handled"); mh.add_argument("am"); mh.add_argument("id")
    a = ap.parse_args()
    if a.cmd == "add": cmd_add(a)
    elif a.cmd == "list": cmd_list(a)
    elif a.cmd == "mark-handled": cmd_mark_handled(a)

if __name__ == "__main__":
    main()
