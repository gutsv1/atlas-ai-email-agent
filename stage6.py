#!/usr/bin/env python3
"""Stage 6 (QC) planning, generic auto-pass stamping, and deterministic merge.

Mirrors stage5.py. Every subcommand is pure and mechanical — NO LLM judgment.
The conductor drives stage 6 with:

  1. plan          -> split leads: qualified chunks (LLM fact-check + soft
                      quality) vs needs_review (auto-pass — stamped, no tokens)
  2. spawn ONE atlas-qc sub-agent per chunk (<= concurrency in flight),
     each writing its chunk file in chunked mode; no per-chunk mechanical gate
     (structural checks already ran at stage 5 fan-out + rerun at delivery)
  3. stamp-generic -> materialize needs_review auto-pass entries
  4. merge         -> fail-closed assembly of 06_qc.json in canonical order

Why shard stage 6: a single QC pass over a 200-lead wave reads up to ~300K
tokens of raw fetch text (fact-check ground truth), which thins context and
slows the run. Chunking gives each sub-agent a ~25-lead slice it can hold fully,
and fan-out turns a serial pass into ~2 concurrent rounds.

Tradeoff (documented): the "varied CTAs" soft check becomes per-chunk (~25
leads) rather than all-200. Stage 5 already forbids shared sentence shapes /
CTAs within a chunk at authoring time, so cross-chunk exact-CTA duplication is
unlikely; the per-chunk window still catches the bulk of formula repetition.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
CHUNK_FILE_RE = re.compile(r"^06_qc_chunk(\d+)\.json$")
GENERIC_FILE = "06_qc_generic.json"
REQUIRED_FIELDS = ("qc_pass", "qc_notes")
AUTO_PASS_NOTE = "generic template (auto-pass)"

from pipeline_merge import (
    load_lead_ids,
    load_classified_status,
    merge_chunks,
    write_ordered,
)


def cmd_plan(args) -> int:
    leads_path = Path(args.leads)
    lead_ids = load_lead_ids(leads_path)
    classified = load_classified_status(Path(args.classified))

    # Fact-check applies to qualified leads only; needs_review leads are stamped
    # as auto-pass (no LLM tokens spent on a lead with no verifiable facts).
    qualify = [lid for lid in lead_ids
               if classified.get(lid) != "needs_review"]
    generic = [lid for lid in lead_ids
               if classified.get(lid) == "needs_review"]

    chunk_size = max(1, args.chunk_size)
    chunks = []
    for i in range(0, len(qualify), chunk_size):
        ids = qualify[i:i + chunk_size]
        chunks.append({
            "index": len(chunks),
            "file": f"06_qc_chunk{len(chunks):02d}.json",
            "lead_ids": ids,
        })

    print(json.dumps({"chunks": chunks, "generic_lead_ids": generic},
                     ensure_ascii=False, indent=2))
    print(f"# {len(lead_ids)} leads -> {len(chunks)} QC chunk(s) "
          f"(<= {args.concurrency} in flight) + {len(generic)} generic "
          f"auto-pass lead(s) (stamped, no LLM tokens).", file=sys.stderr)
    return 0


def cmd_stamp_generic(args) -> int:
    leads = json.loads(Path(args.leads).read_text(encoding="utf-8"))
    classified = load_classified_status(Path(args.classified))

    ordered_ids = [str(l["lead_id"]) for l in leads]
    out: dict[str, dict] = {}
    for lid in ordered_ids:
        if classified.get(lid) != "needs_review":
            continue
        out[lid] = {"qc_pass": True, "qc_notes": AUTO_PASS_NOTE}

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print(f"stamp-generic OK: {len(out)} needs_review lead(s) -> {output}")
    return 0


def cmd_merge(args) -> int:
    leads_path = Path(args.leads)
    chunks_dir = Path(args.chunks_dir)
    output_path = Path(args.output)

    lead_ids = load_lead_ids(leads_path)

    def chunk_key(p: Path) -> str:
        m = CHUNK_FILE_RE.match(p.name)
        return m.group(1) if m else ""

    chunk_files = sorted(chunks_dir.glob("06_qc_chunk*.json"), key=chunk_key)
    generic_file = chunks_dir / GENERIC_FILE
    if generic_file.exists():
        chunk_files.append(generic_file)

    if not chunk_files:
        print(f"error: no 06_qc_chunk*.json or {GENERIC_FILE} files in "
              f"{chunks_dir}", file=sys.stderr)
        return 1

    ordered = merge_chunks(lead_ids, chunk_files, REQUIRED_FIELDS)
    write_ordered(ordered, output_path)
    print(f"merge OK: {len(ordered)} leads -> {output_path} "
          f"({len(chunk_files)} files)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="stage6.py",
        description="Stage 6 QC: plan / stamp-generic / fail-closed merge",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="split leads into QC chunks + auto-pass list")
    p.add_argument("--leads", required=True)
    p.add_argument("--classified", required=True, help="03_classified.json")
    p.add_argument("--chunk-size", type=int, default=25)
    p.add_argument("--concurrency", type=int, default=8)
    p.set_defaults(func=cmd_plan)

    g = sub.add_parser("stamp-generic",
                       help="materialize needs_review auto-pass entries")
    g.add_argument("--leads", required=True)
    g.add_argument("--classified", required=True, help="03_classified.json")
    g.add_argument("--output", required=True)
    g.set_defaults(func=cmd_stamp_generic)

    m = sub.add_parser("merge", help="merge chunks into 06_qc.json")
    m.add_argument("--leads", required=True)
    m.add_argument("--chunks-dir", required=True)
    m.add_argument("--output", required=True)
    m.set_defaults(func=cmd_merge)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
