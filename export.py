#!/usr/bin/env python3
"""Stage 7 export — deterministic assembly of the final enriched CSV.

Pure assembly, no LLM, no mutation. Reads the batch artifacts and the raw input
CSV (00_raw.csv) and writes 07_enriched.csv.

Column order (owner 2026-10-02 — emails first, then subject, then the ORIGINAL
input columns verbatim, then a small set of derived columns):

    email_1, email_2, email_3, email_4, subject,
    <every column from 00_raw.csv, in its original order>,
    status, business_type, top_opportunity, campaign_angle, offer, qc_notes,
    <segment column (assigned_tier) — ONLY when campaign_profile.routing exists>

The original input columns come straight from 00_raw.csv (the verbatim audit
copy ingest made of the raw CSV), joined by row position — lead_id i == raw
data row i. Nothing is invented, dropped, or reordered.

Usage:
    python3 export.py --batch runs/<batch> [--output runs/<batch>/07_enriched.csv]
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

# Derived columns appended after the original input columns. Confidence scoring
# and tier_confidence were removed as legacy (owner 2026-10-02); business_type,
# top_opportunity, campaign_angle and offer stay as the review-facing columns.
DERIVED = ["status", "business_type", "top_opportunity", "campaign_angle", "offer", "qc_notes"]
EMAIL_FIELDS = ["email_1", "email_2", "email_3", "email_4"]


def _load_json(path: Path):
    if not path.exists():
        print(f"error: missing artifact {path}", file=sys.stderr)
        sys.exit(1)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"error: cannot read {path}: {e}", file=sys.stderr)
        sys.exit(1)


def _read_raw_csv(path: Path):
    """Return (header, rows) from the raw CSV, preserving exact header + order."""
    if not path.exists():
        print(f"error: missing raw CSV {path}", file=sys.stderr)
        sys.exit(1)
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        rows = list(reader)
    if not rows:
        print(f"error: raw CSV {path} is empty", file=sys.stderr)
        sys.exit(1)
    return rows[0], rows[1:]


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 7 export (deterministic)")
    ap.add_argument("--batch", required=True, help="runs/<batch> directory")
    ap.add_argument("--output", default=None, help="output CSV path (default <batch>/07_enriched.csv)")
    args = ap.parse_args()

    batch = Path(args.batch)
    output = Path(args.output) if args.output else batch / "07_enriched.csv"

    leads = _load_json(batch / "01_leads.json")
    if not isinstance(leads, list):
        print("error: 01_leads.json must be a JSON array", file=sys.stderr)
        sys.exit(1)

    raw_header, raw_rows = _read_raw_csv(batch / "00_raw.csv")
    if len(raw_rows) != len(leads):
        print(f"error: 00_raw.csv has {len(raw_rows)} data rows but 01_leads.json "
              f"has {len(leads)} leads — order must match", file=sys.stderr)
        sys.exit(1)

    emails = _load_json(batch / "05_emails.json")
    classified = _load_json(batch / "03_classified.json")
    brainstorm = _load_json(batch / "04_brainstorm.json")
    qc = _load_json(batch / "06_qc.json")
    research = _load_json(batch / "02_research.json")
    profile = _load_json(batch / "campaign_profile.json")

    # Hard gate (owner 2026-10-03): never export a CSV that still carries QC
    # failures. A delivered CSV must be all qc_pass=true — the delivery contract
    # blocks a false row, so exporting one is always a bug (the 2026-10-02 w16
    # stray merged+exported 06_qc.json with qc_pass=false leads before
    # remediating). Remediate + re-merge 06_qc.json, then re-run export.
    failed = [lid for lid, r in qc.items()
              if isinstance(r, dict) and r.get("qc_pass") is False]
    if failed:
        shown = ", ".join(str(x) for x in failed[:20])
        print(
            f"error: refusing to export — {len(failed)} lead(s) still have "
            f"qc_pass=false in 06_qc.json (remediate + re-merge before stage 7). "
            f"Lead ids: {shown}{'...' if len(failed) > 20 else ''}",
            file=sys.stderr,
        )
        sys.exit(1)

    # Segment column only for multi-offer clients (routing present). A single
    # offer has a constant assigned_tier, so the column carries no information.
    has_routing = bool(profile.get("routing"))
    segment_col = None
    if has_routing:
        seg_cfg = profile.get("output", {}) or {}
        segment_col = seg_cfg.get("segment_column", "assigned_tier")

    header = EMAIL_FIELDS + ["subject"] + list(raw_header) + list(DERIVED)
    if segment_col:
        header.append(segment_col)

    def val(record, key, default=""):
        v = record.get(key)
        return "" if v is None else v

    out_rows = [header]
    for i, lead in enumerate(leads):
        lid = str(lead["lead_id"])
        em = emails.get(lid, {})
        cl = classified.get(lid, {})
        br = brainstorm.get(lid, {})
        qr = qc.get(lid, {})

        row = [val(em, f) for f in EMAIL_FIELDS]
        row.append(val(em, "subject"))
        # Original input columns, verbatim, in raw order.
        row += raw_rows[i]
        row.append(val(cl, "status"))
        row.append(val(research.get(lid, {}), "business_type"))
        row.append(val(research.get(lid, {}), "top_opportunity"))
        row.append(val(br, "campaign_angle"))
        row.append(val(br, "offer"))
        row.append(val(qr, "qc_notes"))
        if segment_col:
            row.append(val(cl, "assigned_tier"))
        out_rows.append(row)

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerows(out_rows)

    print(f"export OK: {len(leads)} leads -> {output} "
          f"({len(header)} columns, segment column: {'yes' if segment_col else 'no'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
