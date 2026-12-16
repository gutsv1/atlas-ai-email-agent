#!/usr/bin/env python3
"""Pre-delivery email gate for an agency final CSV.

Pipeline-agnostic backstop: runs on any enriched CSV (07_enriched.csv or a
combined delivery CSV). Shares its checks with email_checks.py — the same hard
rules that already ran per-chunk at stage 5 fan-out — so this is a second,
uniform enforcement at the delivery boundary, not the only one.

Exit 0 = clean (warnings allowed); exit 1 = one or more HARD structural
failures. Word-cap overages and possible company name-drops are WARNINGS
(content, judged by the LLM QC), never a delivery block.

Usage:
    python3 validate_emails.py <final.csv> [--profile profiles/<client>.json]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

from email_checks import FIELDS, check_entry, e1_opener, normalize

# a single subject/opener skeleton repeating on more than this fraction of
# QUALIFIED leads is a mass-mail signature and blocks delivery
VARIETY_MAX_FRACTION = 0.03

# a fixed 2-word sentence head (e.g. every E1 starting "I can", every proof line
# "I recently") on more than this fraction of QUALIFIED leads is a template
# collapse the exact-dup gate cannot see — the owner 2026-10-06 repetition bug
HEAD_MAX_FRACTION = 0.33


def first_words(s: str, n: int = 2) -> str:
    toks = normalize(s).split()
    return " ".join(toks[:n]) if toks else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_path")
    ap.add_argument("--profile", default=None,
                    help="optional campaign_profile.json for leak checks")
    args = ap.parse_args()

    rows = list(csv.DictReader(open(args.csv_path, encoding="utf-8-sig")))
    profile = None
    if args.profile and Path(args.profile).exists():
        profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))

    from email_checks import _internal_names
    names = _internal_names(profile)

    hard_total = 0
    warn_total = 0
    bad_rows = 0
    for r in rows:
        company = (r.get("company_name") or "").strip()
        entry = {f: (r.get(f) or "") for f in FIELDS}
        entry["subject"] = r.get("subject") or ""
        hard, warn = check_entry(entry, names, company)
        if hard:
            bad_rows += 1
            hard_total += len(hard)
            print(f"[{r.get('company_name') or r.get('website')}]")
            for x in hard:
                print(f"    HARD - {x}")
        for x in warn:
            warn_total += 1

    print(f"\nvalidate_emails: {len(rows)} leads, {bad_rows} rows with hard "
          f"failures, {hard_total} hard failure(s), {warn_total} warning(s)")

    # cross-lead variety gate (qualified leads only — needs_review leads are one
    # generic template per segment and legitimately share copy)
    subj_count: dict[str, int] = {}
    opener_count: dict[str, int] = {}
    head_count: dict[str, int] = {}
    proof_head_count: dict[str, int] = {}
    qualified = 0
    for r in rows:
        if (r.get("status") or "").strip().lower() != "qualified":
            continue
        qualified += 1
        s = normalize(r.get("subject") or "")
        if s:
            subj_count[s] = subj_count.get(s, 0) + 1
        opener = e1_opener(r.get("email_1") or "")
        o = normalize(opener)
        if o:
            opener_count[o] = opener_count.get(o, 0) + 1
        h = first_words(opener)
        if h:
            head_count[h] = head_count.get(h, 0) + 1
        for line in (r.get("email_1") or "").split("\n"):
            ls = line.strip()
            if re.search(r"\d+\s+(meetings?|calls?)", ls) or "meetings for" in ls:
                ph = first_words(ls)
                if ph:
                    proof_head_count[ph] = proof_head_count.get(ph, 0) + 1
                break

    variety_hard = 0
    if qualified:
        print(f"\ncross-lead variety (qualified leads only, {qualified} leads):")
        for label, counter in (("subject", subj_count),
                               ("E1 opener", opener_count)):
            for s, n in sorted(counter.items(), key=lambda kv: -kv[1])[:5]:
                pct = n / qualified
                print(f"    {label} x{n} ({pct:.1%}): {s[:60]!r}")
                # a string that appears only ONCE is not "repeating" — require an
                # actual repeat (n >= 2) before the fraction can trip. Without this
                # floor, a small sample (e.g. 14 qualified leads) flags every unique
                # subject/opener as >3% (1/14 = 7.1%).
                if n >= 2 and pct > VARIETY_MAX_FRACTION:
                    variety_hard += 1
                    print(f"        HARD - {label} repeated on "
                          f">{VARIETY_MAX_FRACTION:.0%} of qualified leads")
        for label, counter in (("E1 opener head", head_count),
                               ("proof-line head", proof_head_count)):
            if not counter:
                continue
            s, n = max(counter.items(), key=lambda kv: kv[1])
            pct = n / qualified
            print(f"    {label} top: {s!r} x{n} ({pct:.1%})")
            if n >= 2 and pct > HEAD_MAX_FRACTION:
                variety_hard += 1
                print(f"        HARD - {label} {s!r} on "
                      f">{HEAD_MAX_FRACTION:.0%} of qualified leads")
    else:
        print("\ncross-lead variety: skipped (no qualified leads)")

    return 1 if (hard_total or variety_hard) else 0


if __name__ == "__main__":
    sys.exit(main())
