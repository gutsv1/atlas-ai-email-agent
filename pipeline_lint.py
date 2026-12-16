#!/usr/bin/env python3
"""the agency pipeline lint — enforce the canonical pipeline, fail on stage-reimpl drift.

The canonical pipeline is: runqueue.py manages every batch (state.json present),
and each of the 7 stages is a skill-run sub-agent that writes its JSON artifact
directly. The only scripts that ever touch a run are the versioned repo-root
tools (runqueue.py, stage5.py, fetch.py, export.py, validate_emails.py, this one).

What is FORBIDDEN is a script that reimplements a stage. The Northwind campaign
(2026-09-16) silently forked the engine exactly this way: 98 per-wave scripts
(ingest.py, build_research.py, classify.py, brainstorm_medium_needs.py,
write_chunkNN.py / build_chunkNN.py / author.py, qc_deterministic.py / qc_check.py,
export_stage7.py, fixpass.py, verify_chunkNN.py) reimplemented all 7 stages,
bypassed runqueue.py (zero state.json), and shipped a bespoke QC that missed
14 missing greetings/signoffs + wall-of-text paragraphs.

What is ALLOWED is a transient, one-off helper/glue script that does NOT
reimplement a stage — e.g. a quick dedupe audit, a one-time CSV reformat, a
spot-check. Those are reported as ADVISORY (awareness), not errors, and should
be removed once their one-off job is done.

This script is the delivery gate. Run it before ANY final CSV leaves the repo.
It fails closed on stage-reimplementation drift so a diverged pipeline cannot
silently ship.

Checks:
  1. A `.py`/`.pyc` under runs/* whose NAME matches a known stage-reimpl
     signature (ingest / research / classify / brainstorm / qc / export /
     write_chunk / build_chunk / author / fixpass / verify_chunk) => ERROR.
  2. Any other `.py`/`.pyc` under runs/* => ADVISORY (allowed helper; flagged).
  3. (--require-state) a run dir with pipeline artifacts but no state.json
     (runqueue bypassed) => ERROR. Without --require-state this is advisory
     (legacy runs predate runqueue.py).
  4. (--validate <final.csv>) the final delivery CSV passes validate_emails.py.

Usage:
    python3 pipeline_lint.py                     # drift check only
    python3 pipeline_lint.py --require-state     # + runqueue state requirement
    python3 pipeline_lint.py --validate runs/<b>/07_enriched.csv

Exit 0 = clean (no stage-reimpl drift). Exit 1 = a stage-reimpl script or
(--require-state) an unmanaged batch, or (--validate) a failing CSV.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
RUNS = REPO / "runs"

# Stage artifacts whose presence (with no state.json) marks an unmanaged batch.
# Broad set: the fork signature is "pipeline output with runqueue bypassed", and
# a fork that skipped ingest (only 05_emails.json / 07_enriched.csv) must be
# caught too, not just one that hand-built 01_leads.json.
STAGE_ARTIFACTS = (
    "00_raw.csv", "01_leads.json", "02_fetch.json", "02_research.json",
    "03_classified.json", "04_brainstorm.json", "05_emails.json",
    "06_qc.json", "07_enriched.csv",
)

# Filename signatures of scripts that reimplement a PIPELINE STAGE. These are
# the tell of a fork — a hand-rolled replacement for a skill sub-agent.
# Matched against the filename STEM (extension + any __pycache__ '.cpython-NNN'
# infix stripped), so digit-suffixed variants (write_chunk05, build_chunk00,
# export_stage7, fix_pass1) and __pycache__ bytecode (qc_check.cpython-310.pyc)
# are all caught. Every pattern below is grounded in the actual 2026-09-16 Northwind
# fork filenames (see the archive /tmp/adhoc-archive/*.tar.gz).
_STAGE_REIMPL_STEM = re.compile(
    r"^(?:"
    r"ingest(?:_\w+)*|classify(?:_\w+)*|author(?:_\w+)*|fixpass(?:_\w+)*|"
    r"qc_check(?:_\w+)*|qc_deterministic(?:_\w+)*|qc_mech(?:_\w+)*|"
    r"build_research(?:_\w+)*|research(?:_\w+)*|"
    r"brainstorm(?:_\w+)*|"
    r"export_stage\d*|export(?:_\w+)*|"
    r"write_chunk\d*|build_chunk\d*|verify_chunk\d*|"
    r"write_emails(?:_\w+)*|make_emails(?:_\w+)*|gen_emails(?:_\w+)*|"
    r"build_csv(?:_\w+)*|"
    r"fix_pass\d*|"
    r"chunk\d+_(?:src|author|verify|content)|"
    r"chunk\d+|"
    r"_verify\d+|"
    r"fetch_shim"
    r")$"
)


def _stem(filename: str) -> str:
    """'qc_check.cpython-310.pyc' -> 'qc_check'; 'build_chunk05.py' -> 'build_chunk05'."""
    s = filename
    for ext in (".py", ".pyc"):
        if s.endswith(ext):
            s = s[: -len(ext)]
            break
    # strip the __pycache__ bytecode infix: 'qc_check.cpython-310' -> 'qc_check'
    s = re.sub(r"\.cpython-\d+$", "", s)
    return s


def _is_stage_reimpl(filename: str) -> bool:
    return bool(_STAGE_REIMPL_STEM.match(_stem(filename)))


def find_stage_reimpl_in(directory: Path) -> list[Path]:
    """Stage-reimpl scripts under one directory (recursive).

    Imported by runqueue.py so the drift check can fire at every stage
    transition (claim/mark), not just at delivery time. A reimpl script is a
    hand-rolled replacement for a skill sub-agent; a helper/glue script does NOT
    match here (see _STAGE_REIMPL_STEM).
    """
    if not directory.exists():
        return []
    return sorted(
        p for p in directory.rglob("*")
        if p.suffix in (".py", ".pyc") and p.is_file() and _is_stage_reimpl(p.name)
    )


def classify_scripts() -> tuple[list[Path], list[Path]]:
    """Split run-dir scripts into (stage_reimpl, helper)."""
    reimpl = find_stage_reimpl_in(RUNS)
    helper = sorted(
        p for p in RUNS.rglob("*")
        if p.suffix in (".py", ".pyc") and p.is_file()
        and not _is_stage_reimpl(p.name)
    )
    return reimpl, helper


_TMP_FORK_TELLS = (
    b"01_leads", b"02_fetch", b"02_research", b"03_classified",
    b"04_brainstorm", b"05_emails", b"06_qc", b"07_enriched", b"00_raw",
    b"campaign_profile", b"lead_id", b"runqueue", b"the agency",
)


def find_stage_reimpl_in_tmp() -> list[Path]:
    """Fork scripts that evade the batch-dir scan by living in /tmp.

    The 2026-10-01/02 forks wrote hand-rolled stage scripts to /tmp
    (chunk03.py / chunk04.py / brainstorm_chunk01.py) where the batch-dir scan
    cannot see them. /tmp is shared across the whole container, so to avoid
    false-positives from unrelated agents this only flags files whose NAME
    matches the reimpl signature AND whose CONTENT references the pipeline's
    artifacts — a real fork script must, by definition, touch them.
    """
    tmp = Path("/tmp")
    if not tmp.exists():
        return []
    out = []
    for p in sorted(tmp.rglob("*.py")):
        if not _is_stage_reimpl(p.name):
            continue
        # The fork archive is an INTENTIONAL, preserved copy of a prior fork
        # (the owner's "never hard-delete" rule) — not a live fork. Skip it.
        if any(part.startswith("fork-archive") for part in p.parts):
            continue
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if any(tell in data for tell in _TMP_FORK_TELLS):
            out.append(p)
    return out


def find_unmanaged() -> list[Path]:
    """Run dirs with pipeline artifacts but no state.json (bypassed runqueue).

    Broad artifact set — ANY stage artifact counts, so a fork that skipped
    ingest (hand-built 05_emails.json / 07_enriched.csv) is caught here, not
    only at delivery. Owner directive 2026-10-02: every lead goes through the
    pipeline, so there is no lead-count exemption. Imported by runqueue.py and
    fork_watchdog.py so the same (broad) check fires at claim/mark, in the
    periodic sweep, AND at delivery.
    """
    out = []
    for d in sorted(p for p in RUNS.iterdir() if p.is_dir()):
        if (d / "state.json").exists():
            continue
        if any((d / a).exists() for a in STAGE_ARTIFACTS):
            out.append(d)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--require-state", action="store_true",
                    help="fail if any run dir has artifacts but no state.json")
    ap.add_argument("--validate", default=None,
                    help="final delivery CSV to check via validate_emails.py")
    args = ap.parse_args()

    violations = 0

    reimpl, helper = classify_scripts()
    tmp_reimpl = find_stage_reimpl_in_tmp()
    if tmp_reimpl:
        reimpl += [p for p in tmp_reimpl if p not in reimpl]
    if reimpl:
        violations += len(reimpl)
        print("STAGE-REIMPL SCRIPTS FOUND (forbidden — these replace a skill "
              "sub-agent and fork the engine; delete them and re-run the stage "
              "through the canonical skill):")
        for p in reimpl:
            try:
                shown = p.relative_to(REPO)
            except ValueError:
                shown = p
            print(f"    {shown}")
    if helper:
        print("ADVISORY: transient helper scripts present (allowed if one-off, "
              "not stage replacements; remove once their job is done):")
        for p in helper:
            print(f"    {p.relative_to(REPO)}")

    unmanaged = find_unmanaged()
    if unmanaged and args.require_state:
        violations += len(unmanaged)
        print("UNMANAGED BATCHES (artifacts but no state.json — runqueue.py "
              "bypassed):")
        for d in unmanaged:
            print(f"    {d.relative_to(REPO)}")
    elif unmanaged:
        print(f"ADVISORY: {len(unmanaged)} run dir(s) have artifacts but no "
              f"state.json (legacy/pre-runqueue). Re-run with --require-state "
              f"to treat as violations.")

    if args.validate:
        rc = subprocess.run(
            [sys.executable, str(REPO / "validate_emails.py"), args.validate]
        ).returncode
        if rc != 0:
            violations += 1
            print(f"VALIDATE FAILED: {args.validate} did not pass "
                  f"validate_emails.py")

    if violations:
        print(f"\npipeline_lint: {violations} violation(s). Fix before delivering.")
        return 1
    print("pipeline_lint: clean — no stage-reimpl drift.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
