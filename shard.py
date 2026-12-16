#!/usr/bin/env python3
"""Generic fan-out planner + fail-closed merge for the cheap LLM stages 2/3/4.

Stages 2 (research extraction), 3 (classify) and 4 (brainstorm) are uniform
LLM passes: every lead gets exactly one record, there are NO "generic"
(needs_review-stamped) leads. They differ only in chunk-file prefix and the
required fields per record. This one deterministic helper serves all three;
no LLM judgment lives here.

Why shard these stages (owner directive 2026-10-02 — shard wherever the LLM
is the bottleneck):
  - Stage 2 extraction reads up to ~6K chars of raw fetch text PER lead, so a
    200-lead wave is ~300K tokens of input in a single pass — same context-thin
    argument as stage 6 QC. Chunking gives each sub-agent a slice it can hold
    fully, and fan-out turns a serial pass into concurrent rounds.
  - Stages 3/4 are cheap per lead, but over a 5,000-lead list (25 waves) the
    single-pass minutes add up: classify ~30s + brainstorm ~3min per wave is
    ~1.5h across a full list. Sharding cuts that to a fraction for near-zero
    risk (merge is fail-closed).
NOT sharded, deliberately:
  - fetch.py (stage 2 step 0) is deterministic network I/O and ALREADY
    parallelizes internally (8 workers + shared Chromium semaphore).
  - Stage 7 export (`export.py`) is deterministic assembly of already-complete
    records (no LLM) — sharding buys nothing.

Conductor usage:
  python3 shard.py plan   --stage 2 --leads runs/<b>/01_leads.json \
        [--chunk-size 25] [--concurrency 8]
  # spawn ONE sub-agent per chunk (<= concurrency in flight), each in chunked
  # mode writing its chunk file; then:
  python3 shard.py merge  --stage 2 --leads runs/<b>/01_leads.json \
        --chunks-dir runs/<b>/chunks --output runs/<b>/02_research.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent

from pipeline_merge import load_lead_ids, merge_chunks, write_ordered

# stage -> (chunk glob prefix, chunk file name pattern, required record fields,
#           default chunk size, output artifact name)
STAGE_CONFIG = {
    2: {
        "prefix": "02_research_chunk",
        "required": [
            "website_alive", "website_content_chars", "key_details",
            "content_source", "platform", "business_type", "summary",
            "top_opportunity",
        ],
        "default_chunk_size": 25,
        "artifact": "02_research.json",
    },
    3: {
        "prefix": "03_classified_chunk",
        "required": [
            "status", "assigned_tier", "tiebreaker_rule",
        ],
        "default_chunk_size": 100,
        "artifact": "03_classified.json",
    },
    4: {
        "prefix": "04_brainstorm_chunk",
        "required": ["campaign_angle", "offer"],
        "default_chunk_size": 50,
        "artifact": "04_brainstorm.json",
    },
}


def _cfg(stage: int) -> dict:
    if stage not in STAGE_CONFIG:
        print(f"error: --stage must be one of {sorted(STAGE_CONFIG)}", file=sys.stderr)
        sys.exit(2)
    return STAGE_CONFIG[stage]


def _chunk_re(prefix: str) -> re.Pattern:
    return re.compile(rf"^{re.escape(prefix)}(\d+)\.json$")


def cmd_plan(args) -> int:
    cfg = _cfg(args.stage)
    lead_ids = load_lead_ids(Path(args.leads))
    chunk_size = max(1, args.chunk_size)

    chunks = []
    for i in range(0, len(lead_ids), chunk_size):
        ids = lead_ids[i:i + chunk_size]
        chunks.append({
            "index": len(chunks),
            "file": f"{cfg['prefix']}{len(chunks):02d}.json",
            "lead_ids": ids,
        })

    print(json.dumps({"chunks": chunks, "generic_lead_ids": []},
                     ensure_ascii=False, indent=2))
    print(f"# stage {args.stage}: {len(lead_ids)} leads -> {len(chunks)} chunk(s) "
          f"(<= {args.concurrency} in flight), {chunk_size}/chunk.",
          file=sys.stderr)
    return 0


def cmd_merge(args) -> int:
    cfg = _cfg(args.stage)
    leads_path = Path(args.leads)
    chunks_dir = Path(args.chunks_dir)
    output_path = Path(args.output)

    lead_ids = load_lead_ids(leads_path)

    def chunk_key(p: Path) -> str:
        m = _chunk_re(cfg["prefix"]).match(p.name)
        return m.group(1) if m else ""

    chunk_files = sorted(chunks_dir.glob(f"{cfg['prefix']}*.json"), key=chunk_key)
    if not chunk_files:
        print(f"error: no {cfg['prefix']}*.json files in {chunks_dir}",
              file=sys.stderr)
        return 1

    ordered = merge_chunks(lead_ids, chunk_files, tuple(cfg["required"]))
    write_ordered(ordered, output_path)
    print(f"merge OK: {len(ordered)} leads -> {output_path} "
          f"({len(chunk_files)} files)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="shard.py",
        description="Fan-out planner + fail-closed merge for stages 2/3/4",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, help_text in (("plan", "split leads into chunks"),
                            ("merge", "merge chunks into the stage artifact")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--stage", type=int, required=True, choices=[2, 3, 4])
        p.add_argument("--leads", required=True)
        if name == "plan":
            p.add_argument("--chunk-size", type=int, default=None)
            p.add_argument("--concurrency", type=int, default=8)
        else:
            p.add_argument("--chunks-dir", required=True)
            p.add_argument("--output", required=True)
        p.set_defaults(func=cmd_plan if name == "plan" else cmd_merge)

    args = ap.parse_args()
    if args.cmd == "plan" and args.chunk_size is None:
        args.chunk_size = _cfg(args.stage)["default_chunk_size"]
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
