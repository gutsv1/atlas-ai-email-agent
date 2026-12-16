#!/usr/bin/env python3
"""Delivery watchdog — periodic sweep for stale 'ready' deliverables.

Closes the delivery gap: the worker assembles + publishes + writes the delivery
ledger (`deliveries.py write`, status=ready), but the AM front-of-house session
is passive — nothing woke it to run its DELIVER job, so a finished list sat
'ready' for ~1h45m (agency-global, 2026-10-09) until a manual nudge.

This sweeps the ledger and reports any GENUINE 'ready' delivery older than
STALE_MIN so the sweep session can `session_send` the owning AM's front-of-house
session to run DELIVER (claim -> slack_send -> mark-posted). Deduped: the same
(am,batch) is reported once per DEDUP_MIN, so the 2-minute sweep cron never
spams.

A delivery is GENUINE only when its client is live (status == "live") and the
batch is not a review sample (batch id contains "sample"). Paused/sample clients
(e.g. Umbrella) and already-reviewed samples (agency-global-sample20) are skipped —
they are gated on AM/owner approval, never auto-posted.

Usage:
    python3 delivery_watchdog.py [--stale-min 5] [--dedup-min 30]

Exit 0 = nothing stale (or already reported). Exit 1 = NEW stale delivery(ies).

Output lines are machine-parseable, one per stale delivery:
    NUDGE <am_id> <batch_id> <session_id> <sheet_url>
"""
from __future__ import annotations

import os
import argparse
import json
import sys
import time
from pathlib import Path

ATLAS_HOME = os.environ.get("ATLAS_HOME", os.path.expanduser("~/.atlas"))

LEDGER = Path(os.path.join(ATLAS_HOME, "deliveries"))
CLIENTS = Path(__file__).resolve().parent / "clients.json"
STATE_FILE = Path(
    str(Path(__file__).resolve().parent / "runs" / ".delivery_watchdog_state.json")
)


def _now_epoch() -> int:
    return int(time.time())


def _load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            return {}
    return {}


def _save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    tmp.replace(STATE_FILE)


def _roster() -> dict:
    """am_id -> session_id, plus client_id -> status, from clients.json."""
    try:
        data = json.loads(CLIENTS.read_text())
    except Exception:
        return {}, {}
    sessions = {a["id"]: a.get("session") for a in data.get("ams", [])}
    statuses = {c["client_id"]: c.get("status") for c in data.get("clients", [])}
    return sessions, statuses


def _ready_deliveries() -> list[dict]:
    rows = []
    if not LEDGER.exists():
        return rows
    for am_dir in sorted(LEDGER.iterdir()):
        if not am_dir.is_dir():
            continue
        for p in sorted(am_dir.glob("*.json")):
            try:
                e = json.loads(p.read_text())
            except Exception:
                continue
            if e.get("status") == "ready":
                rows.append(e)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stale-min", type=int, default=5)
    ap.add_argument("--dedup-min", type=int, default=30)
    a = ap.parse_args()

    sessions, statuses = _roster()
    state = _load_state()
    now = _now_epoch()
    stale_cutoff = now - a.stale_min * 60
    dedup_cutoff = now - a.dedup_min * 60

    reported = False
    for d in _ready_deliveries():
        am = d.get("am_id")
        batch = d.get("batch_id") or ""
        client = d.get("client_id")

        # Skip non-genuine deliveries: not a live client, or a review sample.
        if statuses.get(client) != "live":
            continue
        if "sample" in batch.lower():
            continue

        key = f"{am}/{batch}"
        created = d.get("created_at", "")
        try:
            created_epoch = int(time.mktime(time.strptime(created, "%Y-%m-%dT%H:%M:%SZ")))
        except Exception:
            created_epoch = 0  # malformed -> treat as stale (already overdue)

        if created_epoch > stale_cutoff:
            continue  # too fresh; give the worker-nudge a chance to land

        last = state.get(key, 0)
        if last > dedup_cutoff:
            continue  # already reported recently; don't spam

        session_id = sessions.get(am, "")
        if not session_id:
            continue  # no session to nudge; skip (shouldn't happen)
        print(f"NUDGE {am} {batch} {session_id} {d.get('sheet_url', '')}")
        state[key] = now
        reported = True

    _save_state(state)
    return 1 if reported else 0


if __name__ == "__main__":
    sys.exit(main())
