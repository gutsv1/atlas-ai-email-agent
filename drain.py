#!/usr/bin/env python3
"""the agency parallel wave-drain scheduler (conductor-side).

The conductor's default drain runs ONE wave at a time. When the owner raises
ATLAS_MAX_LISTS_PER_AM > 1 (and optionally ATLAS_MAX_CONCURRENT_LISTS), multiple
waves may run concurrently. Tracking "which wave is on which stage, and which
stage already has a sub-agent in flight" by hand is exactly the thinned-context
bookkeeping that caused the 2026-09-16 fork. This script removes that burden:

  - It READS runqueue state + stage artifacts (ground truth) plus a small
    in-flight ledger to compute, deterministically, the exact actions the
    conductor should take THIS turn: complete finished waves, claim queued
    waves, and spawn the next stage of each ready wave.
  - It RECORDS spawns (spawning) and completions (landed) so the same stage is
    never double-spawned when two waves' sub-agents interleave.

It is a SCHEDULER, not a stage implementation: it never writes a stage artifact
and never reimplements any of the 7 stages. Stages still run through their
canonical skills (and stages 5/6 through their canonical fan-out).

Ledger lives at runs/.drain/<am_id>.json:
    {"in_flight": {"<batch_id>": {"stage": <stage_num>, "at": "<iso>"}}}

The ledger is a "don't double-spawn" HINT only — never the source of truth. The
stage ARTIFACTS are the ground truth. `plan` self-heals a stale in-flight entry
so a phantom record (a `landed` that was never called after the stage artifact
landed, or a sub-agent that died mid-stage) can never freeze the scheduler:
an entry is dropped when next_stage has advanced past its recorded stage, or
when the entry is older than STALE_AFTER_SECONDS (no stage, including a
20-chunk stage-5 fan-out, legitimately runs that long).

Commands:
    drain.py plan <am_id>            -> JSON {complete: [..], claim: [..], spawn: [..], assemble: [..]}
    drain.py spawning <am_id> <batch_id> <stage>   # record a stage as in flight
    drain.py landed <am_id> <batch_id>             # clear the in-flight entry
    drain.py reset <am_id>                         # clear the ledger (stale recovery)

`assemble` lists wave-prefixes whose full wave set is stage-7 done but whose
combined CSV is not yet built — the driver must run `waves.py combine <prefix>`
+ pre-delivery gate + publish + delivery ledger before going idle.

The conductor loop (documented in the conductor skill's "Parallel wave-drain"
section) is: plan -> complete -> claim -> spawning+spawn -> yield -> mark+landed
-> repeat. Zero per-wave progress is held in context; it all lives on disk.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import runqueue as rq

from datetime import datetime, timezone

# A stage legitimately runs at most ~30 min (a 20-chunk stage-5 fan-out at <=4
# thinking streams). Beyond this the in-flight sub-agent is gone — drop the
# entry and re-derive from disk instead of freezing.
STALE_AFTER_SECONDS = 45 * 60

WAVE_RE = re.compile(r"^(.*)-w\d+$")


def _assemble_targets(am_id: str) -> list[str]:
    """Prefixes whose full wave set is stage-7 done but not yet combined.

    A "client list" = every batch whose label is `<prefix>-wNN` for one prefix.
    When EVERY such wave is done (stage 7) and the combined CSV
    (`runs/<prefix>-combined-07_enriched.csv`) is still missing, the list is
    complete but unassembled. The driver must run `waves.py combine <prefix>`
    then the pre-delivery gate + publish + delivery ledger BEFORE going idle —
    this is what keeps a fully-drained list from silently stalling. Returns []
    when there is nothing left to assemble (idempotent once the CSV exists).
    """
    batches = [s for s in rq._all_batches() if s.get("am") == am_id]
    by_prefix: dict[str, list[dict]] = {}
    for s in batches:
        m = WAVE_RE.match(s.get("batch_id", "") or "")
        if m:
            by_prefix.setdefault(m.group(1), []).append(s)
    targets = []
    for prefix, ws in by_prefix.items():
        if all((s.get("status") == "done" and s.get("stage") == 7) for s in ws):
            combined = rq.RUNS / f"{prefix}-combined-07_enriched.csv"
            if not combined.exists():
                targets.append(prefix)
    return sorted(targets)


def _iso_age(at) -> float | None:
    """Seconds since an ISO-8601 timestamp, or None when unknown/absent."""
    if not at:
        return None
    try:
        dt = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - dt).total_seconds()


def _ledger_path(am_id: str):
    return rq.RUNS / ".drain" / f"{am_id}.json"


def _load_ledger(am_id: str) -> dict:
    p = _ledger_path(am_id)
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("in_flight"), dict):
                norm = {}
                for bid, v in data["in_flight"].items():
                    if isinstance(v, dict):
                        norm[bid] = {"stage": int(v.get("stage", 0)), "at": v.get("at")}
                    else:
                        # Legacy ledger: a bare int stage number, no timestamp.
                        norm[bid] = {"stage": int(v), "at": None}
                return {"in_flight": norm}
        except (json.JSONDecodeError, OSError, ValueError, TypeError):
            pass
    return {"in_flight": {}}


def _save_ledger(am_id: str, ledger: dict) -> None:
    p = _ledger_path(am_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(ledger, ensure_ascii=False, indent=2))


def plan(am_id: str) -> dict:
    """The exact actions for THIS turn: complete / claim / spawn.

    Pure read (ledger auto-prunes entries for batches that are no longer
    running). Returns:
        {
          "complete": [batch_id...],      # running waves with all 7 artifacts
          "claim":    [batch_id...],      # queued waves to claim (bounded by
                                          #   slots freed by `complete`)
          "spawn":    [{"batch","stage"}..]  # running waves ready to advance
        }
    """
    ledger = _load_ledger(am_id)
    in_flight = ledger.get("in_flight", {})

    running = [s for s in rq._running_batches() if s.get("am") == am_id]
    running.sort(key=lambda s: s.get("claimed_at") or "")

    # prune ledger entries for batches that are no longer running
    valid = {s.get("batch_id") for s in running}
    in_flight = {b: st for b, st in in_flight.items() if b in valid}
    if in_flight != ledger.get("in_flight", {}):
        ledger["in_flight"] = in_flight
        _save_ledger(am_id, ledger)

    complete: list[str] = []
    ready: list[dict] = []
    pruned = False
    for s in running:
        bid = s.get("batch_id")
        ns = rq.next_stage(bid)
        if ns is None:
            complete.append(bid)
            continue
        rec = in_flight.get(bid)
        if rec is None:
            ready.append({"batch": bid, "stage": ns})
            continue
        rec_stage = rec["stage"]
        # Self-heal a stale entry: (a) next_stage advanced past the recorded
        # stage -> the artifact landed but `landed` was never called; (b) the
        # entry outlived any legitimate stage -> the sub-agent is gone. Either
        # way drop it and surface the stage as ready (re-derive from disk).
        age = _iso_age(rec.get("at"))
        stale = (ns > rec_stage) or (age is not None and age > STALE_AFTER_SECONDS)
        if stale:
            in_flight.pop(bid, None)
            pruned = True
            ready.append({"batch": bid, "stage": ns})
        elif rec_stage != ns:
            ready.append({"batch": bid, "stage": ns})
    if pruned:
        ledger["in_flight"] = in_flight
        _save_ledger(am_id, ledger)

    # Slots freed by completing `complete` this turn, then capped by the global
    # ceiling. still_running = waves that will remain running after completion.
    still_running = len(running) - len(complete)
    free = max(0, rq.MAX_LISTS_PER_AM - still_running)
    all_running = rq._running_batches()
    if rq.MAX_CONCURRENT_LISTS > 0:
        free = min(free, max(0, rq.MAX_CONCURRENT_LISTS - (len(all_running) - len(complete))))

    queued = [s for s in rq._all_batches()
              if s.get("status") == "queued" and s.get("am") == am_id]
    queued.sort(key=lambda s: s.get("submitted_at") or "")
    claim = [s.get("batch_id") for s in queued[:free]]

    return {"complete": complete, "claim": claim, "spawn": ready,
            "assemble": _assemble_targets(am_id)}


def spawning(am_id: str, batch_id: str, stage: int) -> None:
    """Record that `stage` of `batch_id` now has a sub-agent in flight."""
    ledger = _load_ledger(am_id)
    ledger.setdefault("in_flight", {})[batch_id] = {
        "stage": int(stage),
        "at": rq.now_iso(),
    }
    _save_ledger(am_id, ledger)


def landed(am_id: str, batch_id: str) -> None:
    """Clear the in-flight entry after the stage is marked done."""
    ledger = _load_ledger(am_id)
    ledger.get("in_flight", {}).pop(batch_id, None)
    _save_ledger(am_id, ledger)


def reset(am_id: str) -> None:
    """Clear the ledger entirely. Stale recovery ONLY — safe when you are the
    sole driver and no sub-agents are live."""
    _save_ledger(am_id, {"in_flight": {}})


def main() -> int:
    ap = argparse.ArgumentParser(prog="drain.py",
                                 description="parallel wave-drain scheduler")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="print this turn's complete/claim/spawn actions")
    p.add_argument("am_id")

    p = sub.add_parser("spawning", help="record a stage as in flight")
    p.add_argument("am_id")
    p.add_argument("batch_id")
    p.add_argument("stage")

    p = sub.add_parser("landed", help="clear a batch's in-flight entry")
    p.add_argument("am_id")
    p.add_argument("batch_id")

    p = sub.add_parser("reset", help="clear the ledger (stale recovery)")
    p.add_argument("am_id")

    args = ap.parse_args()

    if args.cmd == "plan":
        print(json.dumps(plan(args.am_id), indent=2))
        return 0
    if args.cmd == "spawning":
        spawning(args.am_id, args.batch_id, args.stage)
        print(f"in-flight: {args.batch_id} stage {args.stage} ({args.am_id})")
        return 0
    if args.cmd == "landed":
        landed(args.am_id, args.batch_id)
        print(f"cleared in-flight for {args.batch_id} ({args.am_id})")
        return 0
    if args.cmd == "reset":
        reset(args.am_id)
        print(f"ledger reset for {args.am_id}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())


