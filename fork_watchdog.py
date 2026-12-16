#!/usr/bin/env python3
"""Fork watchdog — periodic drift sweep during active pipeline work.

Closes the gap between the two existing guards:
  - runqueue.py drift guard fires at claim/mark (early, but only if the stray
    session actually goes through runqueue).
  - pipeline_lint.py fires at delivery (too late — hours after a fork).

This sweeps periodically and catches a fork AS it appears, even when a session
hand-rolls stage scripts and never calls runqueue.

Gated on activity: only reports while pipeline work is in flight. "Active" =
any state.json status in {queued, running}, OR any run dir touched within the
active window (default 30 min). When idle it prints "idle" and exits 0 — a
millisecond filesystem walk, nothing else.

Detects FIVE fork tells (the full filesystem-visible taxonomy):
  1. stage-reimpl scripts — NAME-matched via pipeline_lint._is_stage_reimpl
     (the same signatures the drift guard + delivery lint use, broadened to
     catch suffixed variants: author_p1, gen_emails, build_csv, ingest_v2...).
  2. renamed stage-reimpl scripts — CONTENT-matched: a non-allowlisted .py that
     WRITES a stage-output artifact (json.dump / csv.writer / open(...,"w") /
     write_text). Catches a fork that picks a fresh filename the name list has
     never seen.
  3. unmanaged batches — run dirs producing stage artifacts with no state.json
     (runqueue bypassed). Fresh-within-window via _unmanaged_fresh, plus the
     stale-tolerant any-artifact check reusing pipeline_lint.find_unmanaged
     (any stage artifact, owner
     2026-10-02).
  4. skip-stages forks — a dir whose LATER stage artifact exists while an
     EARLIER required artifact is missing (Blake: 05_emails + 07_enriched
     present, 03_classified/04_brainstorm/06_qc absent). Applies at any lead
     count.
  5. stray-location artifacts — stage-artifact files found OUTSIDE the repo
     (/root, /root/attachments, /root/projects) — a fork doing its work in a
     scratch dir instead of runs/.

Dedup: remembers the last-flagged fingerprint; re-reporting the SAME finding
within --dedup-min (default 60) prints "already flagged" and exits 0, so the
2-minute cron doesn't spam the owner with the same fork.

Exit 0 = idle / clean / already-flagged. Exit 1 = NEW fork signals while
active.

Usage:
    python3 fork_watchdog.py [--active-window-min 30] [--dedup-min 60]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from pipeline_lint import (
    REPO,
    RUNS,
    STAGE_ARTIFACTS,
    _is_stage_reimpl,
    find_stage_reimpl_in,
    find_unmanaged,
)

STATE_FILE = RUNS / ".fork_watchdog_state.json"

# STAGE_ARTIFACTS (imported from pipeline_lint.py, single source of truth) is the
# broad set of pipeline-batch markers used for the unmanaged and stray checks.

# Stage OUTPUTS a fork script might hand-roll (the content-match targets).
STAGE_OUTPUTS = (
    "01_leads.json", "02_research.json", "03_classified.json",
    "04_brainstorm.json", "05_emails.json", "06_qc.json", "07_enriched.csv",
)

# Repo-root tools that legitimately reference stage-output names. Anything else
# that writes a stage output is a hand-rolled reimpl (a renamed fork script).
ALLOWLIST_TOOLS = frozenset({
    "fetch.py", "export.py", "stage5.py", "stage6.py", "shard.py",
    "runqueue.py", "waves.py", "pipeline_lint.py", "validate_emails.py",
    "gdrive_publish.py", "email_checks.py", "check_owner.py", "copy_history.py",
    "expire_profiles.py", "drain.py", "resolve_client.py",
    "browser_semaphore.py", "fork_watchdog.py", "assign_cards.py",
    "pipeline_merge.py",
})

# The 7-stage artifact chain, in order, each with its required predecessors.
# A forward reference (later artifact present, earlier missing) is a skip-stage
# fork tell.
CHAIN = (
    ("01_leads.json", ()),
    ("02_research.json", ("01_leads.json",)),
    ("03_classified.json", ("01_leads.json", "02_research.json")),
    ("04_brainstorm.json", ("01_leads.json", "02_research.json", "03_classified.json")),
    ("05_emails.json", ("01_leads.json", "02_research.json", "03_classified.json", "04_brainstorm.json")),
    ("06_qc.json", ("01_leads.json", "02_research.json", "03_classified.json", "04_brainstorm.json", "05_emails.json")),
    ("07_enriched.csv", ("01_leads.json", "02_research.json", "03_classified.json", "04_brainstorm.json", "05_emails.json", "06_qc.json")),
)

# Owner directive 2026-10-02: every lead goes through the pipeline, even a
# single lead. Any skip-stage gap is a fork at any lead count.
MIN_LEADS_FORK = 1

# Stray locations any chat session (owner, AM, Command Center) might drop a
# hand-rolled stage script or its artifacts into — outside the repo. /tmp is
# deliberately excluded from the ARTIFACT scan (that is where forks get
# archived, and we must not flag our own archive); /tmp is still scanned for
# reimpl-named .py scripts at top level.
STRAY_DIRS = (
    Path("/root"),
    Path("/root/attachments"),
    Path("/tmp"),
    Path("/root/projects"),
)
# Subset of STRAY_DIRS where we also look for stray stage ARTIFACTS (not /tmp).
STRAY_ARTIFACT_DIRS = (Path("/root"), Path("/root/attachments"), Path("/root/projects"))


def _newest_mtime(directory: Path) -> float:
    """Newest file mtime under a directory (recursive), or 0 if empty."""
    newest = 0.0
    for p in directory.rglob("*"):
        if p.is_file():
            newest = max(newest, p.stat().st_mtime)
    return newest


def _active_batches(window_s: float) -> tuple[list[Path], list[Path]]:
    """Split run dirs into (state_active, recently_touched)."""
    state_active: list[Path] = []
    touched: list[Path] = []
    for d in RUNS.iterdir():
        if not d.is_dir() or d.name.startswith("."):
            continue
        st_file = d / "state.json"
        if st_file.exists():
            try:
                st = json.loads(st_file.read_text(encoding="utf-8"))
                if st.get("status") in ("queued", "running"):
                    state_active.append(d)
                    continue
            except (json.JSONDecodeError, OSError):
                pass
        if _newest_mtime(d) > time.time() - window_s:
            touched.append(d)
    return state_active, touched


def _repo_root_reimpl() -> list[Path]:
    """Stage-reimpl scripts dropped at the repo root (non-recursive).

    Canonical repo-root tools (ALLOWLIST_TOOLS) are exempt — a tool like
    export.py legitimately carries a stage name but is versioned in-repo.
    """
    out = []
    for p in REPO.iterdir():
        if p.is_file() and p.suffix in (".py", ".pyc") and _is_stage_reimpl(p.name):
            if p.name in ALLOWLIST_TOOLS:
                continue
            out.append(p)
    return sorted(out)


def _stray_reimpl() -> list[Path]:
    """Stage-reimpl scripts dropped OUTSIDE the repo (all-session sweep)."""
    out = []
    for d in STRAY_DIRS:
        if not d.is_dir():
            continue
        for p in d.iterdir():
            if p.is_file() and p.suffix in (".py", ".pyc") and _is_stage_reimpl(p.name):
                out.append(p)
    return sorted(set(out))


def _writes_stage_output(text: str) -> bool:
    """True if this .py source writes (not just reads) a stage-output artifact."""
    if not any(name in text for name in STAGE_OUTPUTS):
        return False
    if re.search(r"json\.dump\b", text):
        return True
    if re.search(r"csv\.writer\b", text):
        return True
    if re.search(r"\.write_text\(", text):
        return True
    # open(..., "w"/"a"/"x" [+ optional +/b]) — write/append/create mode, not a read.
    if re.search(r"open\([^)]*['\"][wax][+b]{0,2}['\"]", text):
        return True
    return False


def _content_reimpl() -> list[Path]:
    """Non-allowlisted .py scripts that WRITE a stage output (renamed fork)."""
    out = []
    files: list[Path] = []
    files += [p for p in REPO.iterdir() if p.is_file() and p.suffix == ".py"]
    files += [p for p in RUNS.rglob("*.py") if p.is_file()]
    for d in STRAY_DIRS:
        if d.is_dir():
            files += [p for p in d.iterdir() if p.is_file() and p.suffix == ".py"]
    seen: set[Path] = set()
    for p in files:
        if p.name in ALLOWLIST_TOOLS:
            continue
        if p in seen:
            continue
        seen.add(p)
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if _writes_stage_output(text):
            out.append(p)
    return sorted(set(out))


def _unmanaged_fresh(window_s: float) -> list[Path]:
    """Run dirs with stage artifacts but no state.json, fresh within the window."""
    out = []
    for d in RUNS.iterdir():
        if not d.is_dir() or d.name.startswith("."):
            continue
        if (d / "state.json").exists():
            continue
        has_artifact = any((d / a).exists() for a in STAGE_ARTIFACTS)
        if has_artifact and _newest_mtime(d) > time.time() - window_s:
            out.append(d)
    return sorted(out)


def _lead_count(d: Path) -> int:
    try:
        return len(json.loads((d / "01_leads.json").read_text(encoding="utf-8")))
    except Exception:
        return 0


def _chain_gaps(min_leads: int = MIN_LEADS_FORK) -> list[str]:
    """Dirs whose later artifact exists while an earlier required one is missing."""
    gaps: list[str] = []
    for d in sorted(RUNS.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        if _lead_count(d) < min_leads:
            continue
        for artifact, prereqs in CHAIN:
            if not (d / artifact).exists():
                continue
            missing = [p for p in prereqs if not (d / p).exists()]
            if missing:
                gaps.append(
                    f"{d.name}: {artifact} present but missing "
                    f"{', '.join(missing)} (stages skipped)"
                )
    return gaps


def _stray_artifacts() -> list[Path]:
    """Stage-artifact files outside the repo (scratch-dir fork), one level deep."""
    out = []
    for d in STRAY_ARTIFACT_DIRS:
        if not d.is_dir():
            continue
        for p in d.iterdir():
            if p.is_file() and p.name in STAGE_ARTIFACTS:
                out.append(p)
            elif p.is_dir():
                try:
                    p.relative_to(REPO)
                    continue  # skip the repo subtree entirely
                except ValueError:
                    pass
                for q in p.iterdir():
                    if q.is_file() and q.name in STAGE_ARTIFACTS:
                        out.append(q)
    return sorted(set(out))


def _fingerprint(findings: list[str]) -> str:
    return "|".join(findings)


def _read_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _write_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def collect_findings(window_s: float) -> list[str]:
    """All fork signals, as sorted human-readable lines."""
    findings: list[str] = []

    reimpl = find_stage_reimpl_in(RUNS) + _repo_root_reimpl() + _stray_reimpl()
    reimpl = sorted(set(reimpl))
    for p in reimpl:
        try:
            findings.append(f"stage-reimpl script: {p.relative_to(REPO)}")
        except ValueError:
            findings.append(f"stage-reimpl script (outside repo): {p}")

    for p in _content_reimpl():
        try:
            findings.append(f"renamed stage-reimpl script (writes a stage output): {p.relative_to(REPO)}")
        except ValueError:
            findings.append(f"renamed stage-reimpl script (outside repo): {p}")

    unmanaged = sorted(set(_unmanaged_fresh(window_s) + list(find_unmanaged())))
    for d in unmanaged:
        findings.append(f"unmanaged batch (no state.json): {d.relative_to(REPO)}")

    findings += _chain_gaps()

    for p in _stray_artifacts():
        findings.append(f"stray stage artifact (outside repo): {p}")

    return sorted(set(findings))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--active-window-min", type=int, default=30)
    ap.add_argument("--dedup-min", type=int, default=60)
    args = ap.parse_args()

    window_s = args.active_window_min * 60
    state_active, touched = _active_batches(window_s)
    active = bool(state_active or touched)

    if not active:
        print("idle")
        return 0

    findings = collect_findings(window_s)

    if not findings:
        print("active, no fork signals")
        return 0

    fp = _fingerprint(findings)
    prev = _read_state()
    if prev.get("fingerprint") == fp and (time.time() - prev.get("at", 0)) < args.dedup_min * 60:
        print(f"active, fork already flagged ({len(findings)} signal(s)) — no new action")
        return 0

    _write_state({"fingerprint": fp, "at": time.time()})

    print("FORK SIGNALS DETECTED (active pipeline work):")
    for f in findings:
        print(f"    {f}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
