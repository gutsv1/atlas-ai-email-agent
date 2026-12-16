#!/usr/bin/env python3
"""Read-only AM status aggregator — what the AM front-of-house session reads to
answer "what's my list / progress / output?" in its own voice.

Joins: clients.json (AM roster) + runs/*/state.json (runqueue progress) +
deliveries ledger (ready-to-post) + inbox (new items). Never mutates anything.

    am_status.py <am_id>       # one AM, JSON
    am_status.py --all         # every AM, JSON
"""
import os
import json, sys
from pathlib import Path

ATLAS_HOME = os.environ.get("ATLAS_HOME", os.path.expanduser("~/.atlas"))

REPO = Path(__file__).resolve().parent
RUNS = REPO / "runs"
LEDGER = Path(os.path.join(ATLAS_HOME, "deliveries"))
INBOX = Path(os.path.join(ATLAS_HOME, "inbox"))
ROUTING = Path(os.path.join(ATLAS_HOME, "routing.json"))

STAGE_LABEL = {
    0: "queued", 1: "ingest", 2: "research", 3: "classify",
    4: "brainstorm", 5: "write emails", 6: "quality check", 7: "export",
}
STATUS_LABEL = {
    "queued": "queued", "running": "in progress", "done": "delivered",
    "failed": "failed", "complete": "delivered",
}

def _load(p, default=None):
    try:
        return json.loads(p.read_text()) if p.exists() else default
    except Exception:
        return default

def am_roster():
    roster = _load(REPO / "clients.json", {}).get("ams", [])
    return {a["id"]: a for a in roster}

def batches_for(am):
    out = []
    if not RUNS.exists():
        return out
    for p in sorted(RUNS.iterdir()):
        s = _load(p / "state.json")
        if not s or s.get("am") != am:
            continue
        st = s.get("status", "?")
        stage = s.get("stage", 0)
        out.append({
            "batch": s.get("batch_id", p.name),
            "client": s.get("client_id"),
            "status": st,
            "status_label": STATUS_LABEL.get(st, st),
            "stage": stage,
            "stage_label": STAGE_LABEL.get(stage, str(stage)),
            "updated_at": s.get("updated_at"),
        })
    return out

def deliveries_for(am, statuses=("ready",)):
    out = []
    d = LEDGER / am
    if d.is_dir():
        for p in sorted(d.glob("*.json")):
            e = _load(p)
            if e and e.get("status") in statuses:
                out.append({
                    "batch": e.get("batch_id"), "status": e.get("status"),
                    "sheet_url": e.get("sheet_url"), "counts": e.get("counts"),
                    "client": e.get("client_id"),
                })
    return out

def inbox_for(am):
    n = 0
    d = INBOX / am
    if d.is_dir():
        for p in d.glob("*.json"):
            if _load(p, {}).get("status") == "new":
                n += 1
    return n

def summarize(am):
    roster = am_roster().get(am, {})
    batches = batches_for(am)
    running = [b for b in batches if b["status"] in ("running", "queued")]
    done = [b for b in batches if b["status"] in ("done", "complete")]
    failed = [b for b in batches if b["status"] == "failed"]
    ready = deliveries_for(am, ("ready", "posting"))
    return {
        "am": am,
        "name": roster.get("name"),
        "channel": roster.get("channel"),
        "session": roster.get("session"),
        "batches": batches,
        "summary": {
            "total": len(batches), "running_or_queued": len(running),
            "delivered": len(done), "failed": len(failed),
            "ready_to_post": len(ready), "inbox_new": inbox_for(am),
        },
        "deliveries_ready": ready,
    }

def main():
    ams = [a for a in am_roster()]
    if len(sys.argv) > 1 and sys.argv[1] != "--all":
        ams = [sys.argv[1]]
    out = {"routing": _load(ROUTING, {}), "ams": [summarize(a) for a in ams]}
    print(json.dumps(out, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
