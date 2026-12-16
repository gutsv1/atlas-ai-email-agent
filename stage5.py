#!/usr/bin/env python3
"""Stage 5 (write-emails) planning, generic stamping, and deterministic merge.

Every subcommand is pure and mechanical — NO LLM judgment. The conductor drives
stage 5 with:

  1. plan          -> split leads: personalize chunks (thinking model) vs
                      generic leads (needs_review — stamped, no tokens spent)
  2. spawn one write-emails sub-agent per personalize chunk (<= concurrency in
     flight), each writing its chunk file in chunked mode; after each chunk
     lands, run email_checks.py --chunk as the early structural gate
  3. spawn ONE write-emails sub-agent for the generic template, then
     stamp-generic to materialize it across every needs_review lead
  4. merge         -> fail-closed assembly of 05_emails.json in canonical order

Why shard stage 5: it is the LLM bottleneck (thinking model, ~16K output
tokens per ~10-lead chunk). Deterministic passes (fetch.py, and stage 7's
export.py) already parallelize internally or run as pure assembly, so sharding
them buys nothing and adds overhead.

Why stamp generic leads: a needs_review lead (unreachable site, no description)
receives the SAME generic angle regardless of which lead it is, so running the
thinking model over 250 of them is pure waste. One generic template + a
deterministic first_name substitution replaces ~250 thinking-model calls.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
CHUNK_FILE_RE = re.compile(r"^05_emails_chunk(\d+)\.json$")
GENERIC_FILE = "05_emails_generic.json"
REQUIRED_FIELDS = ("subject", "email_1", "email_2", "email_3", "email_4")
NAME_PLACEHOLDERS = ("{first_name}", "{First name}", "{FIRST_NAME}")

from pipeline_merge import (
    load_lead_ids,
    load_classified_status,
    merge_chunks,
    write_ordered,
)
from assign_cards import generic_segment


def cmd_plan(args) -> int:
    leads_path = Path(args.leads)
    lead_ids = load_lead_ids(leads_path)
    classified = load_classified_status(Path(args.classified))

    personalize = [lid for lid in lead_ids
                   if classified.get(lid) != "needs_review"]
    generic = [lid for lid in lead_ids
               if classified.get(lid) == "needs_review"]

    chunk_size = max(1, args.chunk_size)
    chunks = []
    for i in range(0, len(personalize), chunk_size):
        ids = personalize[i:i + chunk_size]
        chunks.append({
            "index": len(chunks),
            "file": f"05_emails_chunk{len(chunks):02d}.json",
            "lead_ids": ids,
        })

    print(json.dumps({"chunks": chunks, "generic_lead_ids": generic},
                     ensure_ascii=False, indent=2))
    print(f"# {len(lead_ids)} leads -> {len(chunks)} personalize chunk(s) "
          f"(<= {args.concurrency} in flight) + {len(generic)} generic lead(s) "
          f"(stamped from one template, no thinking tokens).", file=sys.stderr)
    return 0


def _load_template(path: Path) -> dict:
    tpl = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(tpl, dict) or len(tpl) != 1:
        raise SystemExit(f"error: template must be a single-entry object, got "
                         f"{len(tpl) if isinstance(tpl, dict) else 'non-object'}")
    entry = next(iter(tpl.values()))
    missing = [f for f in REQUIRED_FIELDS if not entry.get(f)]
    if missing:
        raise SystemExit(f"error: template missing/empty {missing}")
    if not any(ph in entry.get("email_1", "") for ph in NAME_PLACEHOLDERS):
        raise SystemExit("error: template email_1 must contain a "
                         f"{NAME_PLACEHOLDERS[0]!r} placeholder in its greeting")
    return entry


def _load_profile(path: Path | None) -> dict | None:
    if not path or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _substitute(text: str, name: str) -> str:
    for ph in NAME_PLACEHOLDERS:
        text = text.replace(ph, name)
    return text


def cmd_stamp_generic(args) -> int:
    """Materialize per-segment generic templates across every needs_review lead.

    Each needs_review lead is routed to a SEGMENT deterministically (from the
    profile's `case_studies.generic_routing`, keyed on the lead's Industry
    label), and stamped from that segment's template (authored once per segment
    by a thinking-model sub-agent). This replaces the old ONE-template-for-all
    behaviour that shipped "buyers in your market" + the biggest card (342 /
    manufacturer) to banks and nonprofits alike.
    """
    profile = _load_profile(Path(args.profile))
    templates_dir = Path(args.templates_dir)
    leads = json.loads(Path(args.leads).read_text(encoding="utf-8"))
    classified = load_classified_status(Path(args.classified))

    by_id = {str(l["lead_id"]): l for l in leads}
    ordered_ids = [str(l["lead_id"]) for l in leads]

    templates: dict[str, dict] = {}
    missing: set[str] = set()
    out: dict[str, dict] = {}
    for lid in ordered_ids:
        if classified.get(lid) != "needs_review":
            continue
        seg = generic_segment(by_id.get(lid, {}), profile)["segment"]
        if seg not in templates:
            tp = templates_dir / f"05_emails_generic_{seg}_template.json"
            if not tp.exists():
                missing.add(seg)
                continue
            templates[seg] = _load_template(tp)
        first = (by_id.get(lid, {}).get("first_name") or "").strip()
        name = first if first else "there"
        tpl = templates[seg]
        out[lid] = {f: _substitute(tpl[f], name) for f in REQUIRED_FIELDS}

    if missing:
        print(f"error: missing generic segment template(s) for "
              f"{sorted(missing)} in {templates_dir}", file=sys.stderr)
        return 1

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(out, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print(f"stamp-generic OK: {len(out)} generic lead(s) -> {output} "
          f"({len(templates)} segment template(s))")
    return 0


_BOOKED_RE = re.compile(r"booked\s+(\d+(?:\+)?)")


def cmd_verify_generic(args) -> int:
    """Fail-closed card-number check on the stamped generic output.

    Stage 6 auto-passes needs_review leads (no facts to verify), so a hallucinated
    proof-line number in a generic segment template would otherwise slip through
    uncaught. This deterministic check pins every generic lead's "I recently
    booked {N}" number to its segment's frozen card (or requires NO proof line
    when the segment has no card, e.g. nonprofits).
    """
    profile = _load_profile(Path(args.profile))
    leads = json.loads(Path(args.leads).read_text(encoding="utf-8"))
    generic = json.loads(Path(args.generic).read_text(encoding="utf-8"))
    by_id = {str(l["lead_id"]): l for l in leads}

    errors: list[str] = []
    for lid, entry in generic.items():
        seg = generic_segment(by_id.get(str(lid), {}), profile)
        card = seg.get("card")
        body = " ".join(str(entry.get(f, "")) for f in REQUIRED_FIELDS)
        nums = _BOOKED_RE.findall(body)
        if card:
            expected = str(card["number"])
            if expected not in nums:
                errors.append(f"lead {lid} ({seg['segment']}): proof line must "
                              f"say 'booked {expected}', found {nums or 'none'}")
        elif nums:
            errors.append(f"lead {lid} ({seg['segment']}): no card assigned but "
                          f"proof line says 'booked {nums}' — drop the proof line")

    if errors:
        print(f"verify-generic FAILED ({len(errors)} problem(s)):", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print(f"verify-generic OK: {len(generic)} generic lead(s), proof-line numbers "
          f"match the frozen per-segment card (or correctly absent)")
    return 0


def cmd_merge(args) -> int:
    leads_path = Path(args.leads)
    chunks_dir = Path(args.chunks_dir)
    output_path = Path(args.output)

    lead_ids = load_lead_ids(leads_path)

    def chunk_key(p: Path) -> str:
        m = CHUNK_FILE_RE.match(p.name)
        return m.group(1) if m else ""

    chunk_files = sorted(chunks_dir.glob("05_emails_chunk*.json"), key=chunk_key)
    generic_file = chunks_dir / GENERIC_FILE
    if generic_file.exists():
        chunk_files.append(generic_file)

    if not chunk_files:
        print(f"error: no 05_emails_chunk*.json or {GENERIC_FILE} files in "
              f"{chunks_dir}", file=sys.stderr)
        return 1

    # empty_is_missing: an empty email body must fail merge, not just a missing key.
    ordered = merge_chunks(lead_ids, chunk_files, REQUIRED_FIELDS,
                           empty_is_missing=True)
    write_ordered(ordered, output_path)
    print(f"merge OK: {len(ordered)} leads -> {output_path} "
          f"({len(chunk_files)} files)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="stage5.py",
        description="Stage 5 write-emails: plan / stamp-generic / fail-closed merge",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="split leads into chunks + generic list")
    p.add_argument("--leads", required=True)
    p.add_argument("--classified", required=True, help="03_classified.json")
    p.add_argument("--chunk-size", type=int, default=10)
    p.add_argument("--concurrency", type=int, default=4)
    p.set_defaults(func=cmd_plan)

    g = sub.add_parser("stamp-generic",
                       help="materialize per-segment generic templates across needs_review leads")
    g.add_argument("--profile", required=True, help="campaign_profile.json (generic_routing)")
    g.add_argument("--templates-dir", required=True,
                   help="dir with 05_emails_generic_<segment>_template.json files")
    g.add_argument("--leads", required=True)
    g.add_argument("--classified", required=True, help="03_classified.json")
    g.add_argument("--output", required=True)
    g.set_defaults(func=cmd_stamp_generic)

    vg = sub.add_parser("verify-generic",
                        help="fail-closed check that stamped generic proof-line numbers match the frozen card")
    vg.add_argument("--profile", required=True, help="campaign_profile.json")
    vg.add_argument("--leads", required=True)
    vg.add_argument("--generic", required=True, help="stamped 05_emails_generic.json")
    vg.set_defaults(func=cmd_verify_generic)

    m = sub.add_parser("merge", help="merge chunks into 05_emails.json")
    m.add_argument("--leads", required=True)
    m.add_argument("--chunks-dir", required=True)
    m.add_argument("--output", required=True)
    m.set_defaults(func=cmd_merge)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
