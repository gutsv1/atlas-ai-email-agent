#!/usr/bin/env python3
"""
Atlas run queue + resume (deterministic state layer).

Why this exists: the 7-stage pipeline previously ran as an ad-hoc chat loop with
no machine-readable record of what a batch had done. That caused two failure
modes at 5-AM / 100+-client scale:

  1. No resume: a mid-run death meant restarting the whole batch from scratch
     (no record of which stages had already completed).
  2. No collision control: two sessions could drive the same batch, and a batch
     could be double-submitted, because nothing tracked who owned a run.

This script is the single source of truth for run state. It is ADDITIVE and
read-mostly: it never touches the stage artifacts themselves. The artifacts ARE
the ground truth for resume (next-stage derives the next stage from which output
files exist), so the state file can never contradict the real work.

State lives at runs/<batch>/state.json:

    {
      "batch_id": "northwind-20260915-221200",
      "client_id": "northwind",
      "am": "drew",
      "status": "queued | running | done | failed",
      "stage": 0,                 # highest stage recorded done (0 = not started)
      "driver": null,             # session/agent that claimed the run
      "claimed_at": null,
      "leads_file": "00_raw.csv",
      "submitted_at": "2026-09-15T22:12:00Z",
      "updated_at": "...",
      "history": [ {"stage": 1, "result": "done", "at": "...", "note": null} ],
      "note": null
    }

Stage -> completion artifact (ground truth for resume):

    1 -> 01_leads.json     2 -> 02_research.json   3 -> 03_classified.json
    4 -> 04_brainstorm.json 5 -> 05_emails.json    6 -> 06_qc.json
    7 -> 07_enriched.csv

Concurrency model (owner directive 2026-10-02): multi-wave draining is ON by
default. `submit` always stages as `queued` (never refuses on an active client —
a client can legitimately have waves, e.g. northwind-w01/w02/w03). `claim` is the
gate: it refuses to start a batch when doing so would breach a concurrency cap.
Two caps, owner-tunable via env: `ATLAS_MAX_LISTS_PER_AM` (default 3) and
`ATLAS_MAX_CONCURRENT_LISTS` (default 4, the global safety bound so the backend
stays near the ~12-stream measured ceiling — 3 waves x 4 thinking streams at
stage 5). Additional lists sit in the queue and drain FIFO as slots free.
`drain.py` is the single drain scheduler: with caps at their defaults it drains
waves concurrently; set `ATLAS_MAX_LISTS_PER_AM=1` to drain serially.

Commands:

    submit <client_id> <leads.csv> [am_id] [label]
        Stage a new batch: copy leads.csv -> 00_raw.csv (the verbatim audit
        copy stage-7 export reads), copy the client profile ->
        campaign_profile.json, write state.json (status=queued, stage=0).
        Always queues; never refuses on an already-active client.

    status [batch_id]
        Table of every batch with a state.json (or one batch). No registry file:
        status derives from the state.json files, so it can never drift.

    claim <batch_id> <driver> [--force]
        Mark a batch running and record the driving session. Refuses if the
        batch's AM is at its per-AM running cap (ATLAS_MAX_LISTS_PER_AM), or the
        global cap (ATLAS_MAX_CONCURRENT_LISTS) is reached, or a different driver
        holds a fresh claim (<60 min). --force overrides all three (stale
        recovery / explicit override only).

    next [am_id]
        Print the next QUEUED batch that can run (its AM is under its per-AM
        cap and the global cap is not full), FIFO by submitted_at. With [am_id],
        restrict to that AM. Prints "none" when nothing is runnable. This is the
        queue-drain signal for the conductor.

    running [am_id]
        Print batch_id(s) currently status=running (with [am_id], that AM only),
        one per line. "none" when empty. Used by the conductor to resume an
        in-flight batch before draining the queue.

    next-stage <batch_id>
        Print the next stage number + name to run, from the artifacts that
        exist. Prints "done" if all 7 artifacts are present. This is resume.

    mark <batch_id> <stage> <done|failed> [note]
        Record a stage transition. failed flips the batch to status=failed.

    complete <batch_id>          -> status=done (releases the AM's slot)
    fail <batch_id> <note>       -> status=failed (releases the AM's slot)

All commands are safe to re-run (idempotent where it matters) and never hard-delete.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent
RUNS = REPO / "runs"
PROFILES = REPO / "profiles"

# Drift guard: refuse to advance a batch whose dir contains a stage-reimpl
# script (a hand-rolled replacement for a skill sub-agent). Imported from
# pipeline_lint.py so the regex + logic live in exactly one place. Fires at
# claim + mark — the first stage transition of a fork, not a day later.
try:
    from pipeline_lint import find_stage_reimpl_in, find_stage_reimpl_in_tmp, find_unmanaged
except ImportError:  # pragma: no cover - only if pipeline_lint.py is missing
    def find_stage_reimpl_in(directory):  # type: ignore[no-redef]
        return []

    def find_stage_reimpl_in_tmp():  # type: ignore[no-redef]
        return []

    def find_unmanaged():  # type: ignore[no-redef]
        return []


# stage -> (name, artifact that proves it finished)
STAGES = [
    (1, "ingest", "01_leads.json"),
    (2, "research", "02_research.json"),
    (3, "classify", "03_classified.json"),
    (4, "brainstorm", "04_brainstorm.json"),
    (5, "write-emails", "05_emails.json"),
    (6, "qc", "06_qc.json"),
    (7, "export", "07_enriched.csv"),
]
STAGE_BY_NUM = {n: (name, art) for n, name, art in STAGES}

CLAIM_FRESH_SECONDS = 3600  # a claim younger than this blocks a different driver

# Concurrency knobs (owner-tunable via env). Multi-wave draining is ON by
# default: an AM may run up to 3 waves at once (3 x 4 thinking streams = ~12 at
# stage 5, the measured ceiling), bounded globally by MAX_CONCURRENT_LISTS so the
# whole backend stays near ~12-16 streams even with several AMs draining at once.
# Set ATLAS_MAX_LISTS_PER_AM=1 to drain serially. These are GATES ONLY — concurrent
# draining requires the conductor to drive `drain.py` (the single drain
# scheduler); see the conductor skill.
MAX_LISTS_PER_AM = int(os.environ.get("ATLAS_MAX_LISTS_PER_AM", "3"))
MAX_CONCURRENT_LISTS = int(os.environ.get("ATLAS_MAX_CONCURRENT_LISTS", "4"))  # global running-batch ceiling

# Circuit breaker: consecutive drift refusals (no successful mark between them)
# before the batch is hard-failed. Prevents the fork -> rerun -> fork -> rerun
# loop from running forever; a fork that survives one clean retry is a
# systematic failure and escalates to a human instead of burning time.
DRIFT_REFUSAL_LIMIT = 2

def _refuse_on_drift(batch_id: str) -> bool:
    """True (and prints) if the batch dir has stage-reimpl scripts. False = clean.

    Each refusal increments state.json `drift_refusals` (consecutive, reset by a
    successful mark). At DRIFT_REFUSAL_LIMIT the batch is hard-failed so the
    conductor cannot loop a fork indefinitely.
    """
    reimpl = find_stage_reimpl_in(_batch_dir(batch_id))
    reimpl += [p for p in find_stage_reimpl_in_tmp() if p not in reimpl]
    if not reimpl:
        return False

    st = _load_state(batch_id) or {}
    count = int(st.get("drift_refusals", 0) or 0) + 1
    st["drift_refusals"] = count
    if count >= DRIFT_REFUSAL_LIMIT:
        st["status"] = "failed"
        st["driver"] = None
        st["note"] = (f"drift guard triggered {count}x consecutively — "
                      f"stage reimplementation persists; escalation required")
        _save_state(batch_id, st)
        print(f"REFUSED (FINAL — batch hard-failed after {count} consecutive "
              f"drift refusals): batch '{batch_id}' keeps hand-rolling a stage. "
              f"Stop, report to the owner, and do NOT retry. Offending files:",
              file=sys.stderr)
    else:
        _save_state(batch_id, st)
        print(f"REFUSED (drift refusal {count}/{DRIFT_REFUSAL_LIMIT}): a skill was "
              f"hand-rolled (batch '{batch_id}' or /tmp). Delete the script(s) below "
              f"and re-run the stage through its canonical skill. Offending files:",
              file=sys.stderr)
    for p in reimpl:
        try:
            shown = p.relative_to(REPO)
        except ValueError:
            shown = p
        print(f"    {shown}", file=sys.stderr)
    return True


def _refuse_on_unmanaged(batch_id: str) -> bool:
    """True (and prints) if an unmanaged run dir exists (fork signature). False = clean.

    A run dir with ANY stage artifact but no state.json means a list was
    hand-rolled in an unregistered dir instead of routed through runqueue.py —
    the 2026-10-01 Blake 100-lead fork (runs/agency-sample-usca-100 had
    05_emails.json + 07_enriched.csv but no state.json, and skipped stages 3/4/6).
    Owner directive 2026-10-02: every lead goes through the pipeline, so there is
    no lead-count exemption. The artifact set is BROAD (any stage output), so a
    fork that skipped ingest is caught here, matching the delivery gate. This is a
    GLOBAL check (any dir under runs/), so a stale fork dir blocks advancement
    until it is registered or removed. Tied to the same drift_refusals circuit
    breaker.
    """
    unmanaged = find_unmanaged()
    if not unmanaged:
        return False

    st = _load_state(batch_id) or {}
    count = int(st.get("drift_refusals", 0) or 0) + 1
    st["drift_refusals"] = count
    if count >= DRIFT_REFUSAL_LIMIT:
        st["status"] = "failed"
        st["driver"] = None
        st["note"] = (f"unmanaged run dir persisted {count}x — runqueue "
                      f"bypassed; escalation required")
        _save_state(batch_id, st)
        print(f"REFUSED (FINAL — batch hard-failed): an unmanaged run dir with no "
              f"state.json persists. Stop, report to the owner, do NOT retry. "
              f"Unmanaged dir(s):", file=sys.stderr)
    else:
        _save_state(batch_id, st)
        print(f"REFUSED (runqueue bypass {count}/{DRIFT_REFUSAL_LIMIT}): a run "
              f"dir has pipeline artifacts but no state.json — this is the "
              f"fork signature (a list hand-rolled outside runqueue). "
              f"Register it via runqueue.py or delete it, then re-run through "
              f"the canonical pipeline. Unmanaged dir(s):", file=sys.stderr)
    for d in unmanaged:
        try:
            shown = d.relative_to(REPO)
        except ValueError:
            shown = d
        print(f"    {shown}", file=sys.stderr)
    return True


def now_iso() -> str:
    # Microsecond precision so FIFO ordering of same-second submissions is
    # deterministic (next-order tiebreaks would otherwise fall to glob order).
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_ts(s: str | None):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _batch_dir(batch_id: str) -> Path:
    return RUNS / batch_id


def _state_path(batch_id: str) -> Path:
    return _batch_dir(batch_id) / "state.json"


def _load_state(batch_id: str) -> dict | None:
    p = _state_path(batch_id)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _save_state(batch_id: str, state: dict) -> None:
    state["updated_at"] = now_iso()
    p = _state_path(batch_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _all_batches() -> list[dict]:
    """Every batch with a state.json, in filesystem order."""
    states = []
    if not RUNS.exists():
        return states
    for sp in RUNS.glob("*/state.json"):
        st = _load_state(sp.parent.name)
        if st:
            states.append(st)
    return states


def _running_batches() -> list[dict]:
    return [s for s in _all_batches() if s.get("status") == "running"]


def cmd_submit(args) -> int:
    client_id = args.client_id
    profile = PROFILES / f"{client_id}.json"
    if not profile.exists():
        print(f"error: no profile for client '{client_id}' "
              f"(looked for {profile})", file=sys.stderr)
        return 1
    leads = Path(args.leads_csv)
    if not leads.exists():
        print(f"error: leads csv not found: {leads}", file=sys.stderr)
        return 1

    # No per-client refusal. "One list per AM" is the concurrency rule; a client
    # can legitimately have multiple waves queued (northwind-w01/w02/w03). Serialization
    # happens at claim time via the AM gate, not at submit time.

    batch_id = args.label or f"{client_id}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    bdir = _batch_dir(batch_id)
    if (bdir / "state.json").exists():
        print(f"error: batch '{batch_id}' already exists", file=sys.stderr)
        return 1
    bdir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(leads, bdir / "00_raw.csv")
    shutil.copyfile(profile, bdir / "campaign_profile.json")

    state = {
        "batch_id": batch_id,
        "client_id": client_id,
        "am": args.am_id or None,
        "status": "queued",
        "stage": 0,
        "driver": None,
        "claimed_at": None,
        "leads_file": "00_raw.csv",
        "submitted_at": now_iso(),
        "updated_at": now_iso(),
        "history": [],
        "note": None,
        "drift_refusals": 0,
    }
    _save_state(batch_id, state)
    print(f"submitted batch '{batch_id}' (client={client_id}, am={args.am_id or '-'})")
    print(f"  state: {_state_path(batch_id)}")
    return 0


def cmd_status(args) -> int:
    if args.batch_id:
        st = _load_state(args.batch_id)
        if not st:
            print(f"no state.json for batch '{args.batch_id}'", file=sys.stderr)
            return 1
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0

    states = []
    if RUNS.exists():
        for sp in sorted(RUNS.glob("*/state.json")):
            st = _load_state(sp.parent.name)
            if st:
                states.append(st)
    if not states:
        print("no managed batches (no state.json files under runs/). "
              "Legacy runs predate this layer.")
        return 0
    print(f"{'BATCH':<34} {'CLIENT':<14} {'AM':<10} {'STATUS':<10} {'STAGE':<6} UPDATED")
    for st in states:
        print(f"{st['batch_id']:<34} {st.get('client_id',''):<14} "
              f"{str(st.get('am') or '-'):<10} {st.get('status','?'):<10} "
              f"{str(st.get('stage',0)):<6} {st.get('updated_at','')}")
    return 0


def cmd_claim(args) -> int:
    st = _load_state(args.batch_id)
    if not st:
        print(f"error: no batch '{args.batch_id}'", file=sys.stderr)
        return 1

    # Drift guard: never start driving a batch that already carries a fork.
    if _refuse_on_drift(args.batch_id):
        return 1
    # Fork guard (unmanaged dir): never advance while a list sits in an
    # unregistered dir (runqueue bypass). Owner 2026-10-02: any lead count.
    if _refuse_on_unmanaged(args.batch_id):
        return 1

    # Concurrency gates. Only meaningful when the batch carries an am_id; a batch
    # with no am_id is not gated (legacy / manual single-stage runs). Two knobs:
    #   - MAX_LISTS_PER_AM: an AM may hold at most this many running batches.
    #   - MAX_CONCURRENT_LISTS: global ceiling (0 = disabled) on total running
    #     batches across all AMs.
    am = st.get("am")
    if am and not args.force:
        my_id = args.batch_id
        running = _running_batches()
        others = [o for o in running if o.get("batch_id") != my_id]
        am_running = [o for o in others if o.get("am") == am]
        if len(am_running) >= MAX_LISTS_PER_AM:
            print(f"refusing: AM '{am}' already has {len(am_running)} running "
                  f"batch(es) (cap {MAX_LISTS_PER_AM}/AM). Batch '{my_id}' "
                  f"stays queued until one finishes.", file=sys.stderr)
            return 1
        if MAX_CONCURRENT_LISTS > 0 and len(running) >= MAX_CONCURRENT_LISTS:
            print(f"refusing: {len(running)} batch(es) running globally "
                  f"(cap {MAX_CONCURRENT_LISTS}). Batch '{my_id}' stays queued.",
                  file=sys.stderr)
            return 1

    if st.get("status") == "running" and not args.force:
        driver = st.get("driver")
        claimed = _parse_ts(st.get("claimed_at"))
        fresh = claimed is not None and \
            (datetime.now(timezone.utc) - claimed).total_seconds() < CLAIM_FRESH_SECONDS
        if fresh and driver and driver != args.driver:
            print(f"refusing: batch '{args.batch_id}' is claimed by '{driver}' "
                  f"(claimed {st.get('claimed_at')}). Use --force to take over.",
                  file=sys.stderr)
            return 1
    st["status"] = "running"
    st["driver"] = args.driver
    st["claimed_at"] = now_iso()
    _save_state(args.batch_id, st)
    print(f"claimed batch '{args.batch_id}' by '{args.driver}' (status=running)")
    return 0


def runnable_queued(am_id: str | None) -> list[dict]:
    """Queued batches that may START now, FIFO, respecting both concurrency caps.

    Bounded by the number of free slots (per-AM and global). Pure read — the
    returned list is exactly the set `claim` may act on without breaching a cap.
    """
    running = _running_batches()
    queued = [s for s in _all_batches() if s.get("status") == "queued"]
    if am_id:
        queued = [s for s in queued if s.get("am") == am_id]
    am_counts: dict[str, int] = {}
    for s in running:
        a = s.get("am")
        if a:
            am_counts[a] = am_counts.get(a, 0) + 1
    ready: list[dict] = []
    for s in queued:
        am = s.get("am")
        if am is None:
            ready.append(s)  # unassigned batches aren't per-AM gated
            continue
        used = am_counts.get(am, 0)
        if used < MAX_LISTS_PER_AM:
            ready.append(s)
            am_counts[am] = used + 1  # reserve the slot for FIFO fairness
    if MAX_CONCURRENT_LISTS > 0:
        ready = ready[: max(0, MAX_CONCURRENT_LISTS - len(running))]
    ready.sort(key=lambda s: s.get("submitted_at") or "")
    return ready


def cmd_next(args) -> int:
    """Print the next runnable queued batch (or all, with --all), FIFO,
    respecting both concurrency caps."""
    ready = runnable_queued(args.am_id)
    if not ready:
        print("none")
        return 0
    if args.all:
        for s in ready:
            print(s["batch_id"])
    else:
        print(ready[0]["batch_id"])
    return 0


def cmd_running(args) -> int:
    """Print running batch_id(s), optionally filtered to one AM. One per line."""
    running = _running_batches()
    if args.am_id:
        running = [s for s in running if s.get("am") == args.am_id]
    if not running:
        print("none")
        return 0
    running.sort(key=lambda s: s.get("claimed_at") or "")
    for s in running:
        print(s["batch_id"])
    return 0


def next_stage(batch_id: str) -> int | None:
    """First incomplete stage (1-7) by artifact, or None if all present.

    Pure read — the resume/drain ground truth. A stage is "done" iff its
    completion artifact exists, so this can never contradict the real work.
    """
    bdir = _batch_dir(batch_id)
    for num, name, artifact in STAGES:
        if not (bdir / artifact).exists():
            return num
    return None


def cmd_next_stage(args) -> int:
    st = _load_state(args.batch_id)
    if not st:
        print(f"error: no batch '{args.batch_id}'", file=sys.stderr)
        return 1
    if st.get("status") == "done":
        print("done")
        return 0
    ns = next_stage(args.batch_id)
    if ns is None:
        print("done")
        return 0
    print(f"{ns} {STAGE_BY_NUM[ns][0]}")
    return 0


def cmd_mark(args) -> int:
    st = _load_state(args.batch_id)
    if not st:
        print(f"error: no batch '{args.batch_id}'", file=sys.stderr)
        return 1
    try:
        stage = int(args.stage)
    except ValueError:
        print(f"error: stage must be 1-7, got '{args.stage}'", file=sys.stderr)
        return 1
    if stage not in STAGE_BY_NUM:
        print(f"error: stage must be 1-7, got {stage}", file=sys.stderr)
        return 1
    result = args.result
    if result not in ("done", "failed"):
        print(f"error: result must be done|failed, got '{result}'", file=sys.stderr)
        return 1

    # Drift guard: refuse to record a stage as done if its execution forked the
    # pipeline (a stage-reimpl script landed in the batch dir). This catches a
    # fork at the FIRST stage transition, not at delivery a day later.
    if result == "done" and _refuse_on_drift(args.batch_id):
        return 1
    # Fork guard (unmanaged dir): same early catch for a list that was
    # hand-rolled in an unregistered dir (any lead count, owner 2026-10-02).
    if result == "done" and _refuse_on_unmanaged(args.batch_id):
        return 1

    st.setdefault("history", []).append({
        "stage": stage, "result": result, "at": now_iso(), "note": args.note,
    })
    st["stage"] = max(st.get("stage", 0), stage)
    # A successful stage reset the consecutive drift-refusal counter: the fork
    # was cleared, so a future refusal is a NEW incident, not a loop.
    st["drift_refusals"] = 0
    if result == "failed":
        st["status"] = "failed"
        st["note"] = args.note
    _save_state(args.batch_id, st)
    print(f"marked stage {stage} ({STAGE_BY_NUM[stage][0]}) = {result} "
          f"on batch '{args.batch_id}'")
    return 0


def cmd_complete(args) -> int:
    st = _load_state(args.batch_id)
    if not st:
        print(f"error: no batch '{args.batch_id}'", file=sys.stderr)
        return 1
    st["status"] = "done"
    st["driver"] = None
    _save_state(args.batch_id, st)
    print(f"batch '{args.batch_id}' complete (status=done)")
    return 0


def cmd_fail(args) -> int:
    st = _load_state(args.batch_id)
    if not st:
        print(f"error: no batch '{args.batch_id}'", file=sys.stderr)
        return 1
    st["status"] = "failed"
    st["note"] = args.note
    st["driver"] = None
    _save_state(args.batch_id, st)
    print(f"batch '{args.batch_id}' failed: {args.note}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="runqueue.py",
                                 description="Atlas run queue + resume")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("submit", help="stage a new batch")
    s.add_argument("client_id")
    s.add_argument("leads_csv")
    s.add_argument("am_id", nargs="?")
    s.add_argument("label", nargs="?")

    s = sub.add_parser("status", help="show batch state")
    s.add_argument("batch_id", nargs="?")

    s = sub.add_parser("claim", help="claim a batch as running")
    s.add_argument("batch_id")
    s.add_argument("driver")
    s.add_argument("--force", action="store_true")

    s = sub.add_parser("next", help="next runnable queued batch (FIFO)")
    s.add_argument("am_id", nargs="?")
    s.add_argument("--all", action="store_true",
                   help="print ALL runnable batches (FIFO, bounded by free slots)")

    s = sub.add_parser("running", help="list running batches (optionally one AM)")
    s.add_argument("am_id", nargs="?")

    s = sub.add_parser("next-stage", help="next stage to run (resume)")
    s.add_argument("batch_id")

    s = sub.add_parser("mark", help="record a stage transition")
    s.add_argument("batch_id")
    s.add_argument("stage")
    s.add_argument("result", choices=["done", "failed"])
    s.add_argument("note", nargs="?")

    s = sub.add_parser("complete", help="mark batch done")
    s.add_argument("batch_id")

    s = sub.add_parser("fail", help="mark batch failed")
    s.add_argument("batch_id")
    s.add_argument("note", nargs="?")

    args = ap.parse_args()
    handlers = {
        "submit": cmd_submit, "status": cmd_status, "claim": cmd_claim,
        "next": cmd_next, "running": cmd_running, "next-stage": cmd_next_stage,
        "mark": cmd_mark, "complete": cmd_complete, "fail": cmd_fail,
    }
    return handlers[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
