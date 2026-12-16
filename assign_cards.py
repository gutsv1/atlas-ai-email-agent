#!/usr/bin/env python3
"""Case-study card assignment (OPTIONAL, profile-driven).

Only clients whose campaign_profile.json declares a `case_studies` block use
this feature. For every other client it is inert (`plan` prints enabled:false
and the conductor skips it).

WHY this exists (fixes a real drift failure): asking each write-emails chunk to
read the card library and pick its own match produced N independent — and
divergent — LLM judgments (chunks hallucinated card counts, picked wrong cards,
disagreed on "same kind"). The fix splits the judgment into TWO bounded LLM
passes upstream, then freezes the answer:

  classify   (stage 3)  -> `candidate_cards`: 2-5 closest card ids per lead
  brainstorm (stage 4)  -> `case_study`: the single best card, frozen as
                           {card_id, number, phrase} into 04_brainstorm.json
  write-emails (stage 5) -> consumes `case_study` VERBATIM (no card selection)

The LLM judgment therefore happens ONCE per lead, at the stage that already has
the richest per-lead context, and is frozen before stage 5 runs. `validate`
fail-closes on any missing/unknown/wrong card BEFORE copy is written, so a bad
assignment is caught at ~10s granularity, not after the whole wave.

Subcommands (both pure and mechanical — no LLM judgment):
  plan     -> whether the feature is enabled + the leads that need a card
  validate -> fail-closed check of 04_brainstorm.json case_study assignments
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _lead_ids(leads_path: Path) -> list[str]:
    leads = _load_json(leads_path)
    return [str(lead["lead_id"]) for lead in leads]


def _classified_status(classified_path: Path) -> dict[str, str]:
    classified = _load_json(classified_path)
    return {str(k): v.get("status") for k, v in classified.items()}


def _cards(profile: dict) -> list[dict]:
    block = profile.get("case_studies") or {}
    return block.get("cards") or []


def resolve_card(profile: dict, card_id: str) -> dict | None:
    """Resolve a card_id to {card_id, number, phrase}, or None if unknown."""
    if not card_id:
        return None
    for c in _cards(profile):
        if c.get("id") == card_id:
            return {
                "card_id": c["id"],
                "number": str(c.get("number")),
                "phrase": (c.get("phrase") or "").strip(),
            }
    return None


def generic_segment(lead: dict, profile: dict) -> dict:
    """Deterministic segment + frozen card for ONE needs_review lead.

    needs_review leads have no reachable site content, so the only match signal
    is the Apollo `Industry` label (ingest maps it to `company_description`) and
    the company name. The profile's `case_studies.generic_routing` table maps an
    Industry substring to a segment + a frozen `card_id` (closest-kind, NOT the
    biggest number). First matching rule wins. No match -> "other" (no card).

    Returns {segment, card_id, buyer_hint, card}. `card` is the resolved
    {card_id, number, phrase} or None (a null-card segment has no proof line —
    the honest move when no verified card matches, e.g. nonprofits).
    """
    routing = (profile.get("case_studies") or {}).get("generic_routing") or []
    industry = (lead.get("company_description") or "").strip().lower()
    for rule in routing:
        for m in rule.get("match") or []:
            if m and str(m).lower() in industry:
                card_id = rule.get("card_id")
                return {
                    "segment": rule.get("segment") or "other",
                    "card_id": card_id,
                    "buyer_hint": rule.get("buyer_hint"),
                    "card": resolve_card(profile, card_id) if card_id else None,
                }
    return {"segment": "other", "card_id": None, "buyer_hint": None, "card": None}


def cmd_plan(args) -> int:
    profile = _load_json(Path(args.profile))
    cards = _cards(profile)
    if not cards:
        print(json.dumps({"enabled": False}, ensure_ascii=False, indent=2))
        return 0

    lead_ids = _lead_ids(Path(args.leads))
    status = _classified_status(Path(args.classified))
    personalize = [lid for lid in lead_ids
                   if status.get(lid) != "needs_review"]
    generic = [lid for lid in lead_ids if status.get(lid) == "needs_review"]

    print(json.dumps({
        "enabled": True,
        "card_count": len(cards),
        "personalize_lead_ids": personalize,
        "generic_lead_ids": generic,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_plan_generic(args) -> int:
    """Group needs_review leads into segments with frozen cards (deterministic).

    The conductor authors ONE generic template per segment (thinking model),
    then `stage5.py stamp-generic` stamps every needs_review lead from its
    segment's template. This output tells the conductor exactly which segments
    exist, what card (if any) each carries, and which lead_ids belong to each.
    """
    profile = _load_json(Path(args.profile))
    cards = _cards(profile)
    routing = (profile.get("case_studies") or {}).get("generic_routing") or []
    if not cards or not routing:
        print(json.dumps({"enabled": False}, ensure_ascii=False, indent=2))
        return 0

    # Fail closed on a routing card_id that is not in the library (config bug).
    by_id = {c["id"] for c in cards}
    for rule in routing:
        cid = rule.get("card_id")
        if cid and cid not in by_id:
            print(f"plan-generic FAILED: generic_routing segment "
                  f"{rule.get('segment')!r} references unknown card_id {cid!r}",
                  file=sys.stderr)
            return 1

    leads = _load_json(Path(args.leads))
    status = _classified_status(Path(args.classified))

    segs: dict[str, dict] = {}
    order: list[str] = []
    for lead in leads:
        lid = str(lead["lead_id"])
        if status.get(lid) != "needs_review":
            continue
        s = generic_segment(lead, profile)
        key = s["segment"]
        if key not in segs:
            segs[key] = {
                "segment": key,
                "card": s["card"],
                "buyer_hint": s["buyer_hint"],
                "lead_ids": [],
                "template_file": f"05_emails_generic_{key}_template.json",
            }
            order.append(key)
        segs[key]["lead_ids"].append(lid)

    print(json.dumps({
        "enabled": True,
        "segments": [segs[k] for k in order],
    }, ensure_ascii=False, indent=2))
    print(f"# generic lead(s): {sum(len(segs[k]['lead_ids']) for k in order)} "
          f"across {len(order)} segment(s)", file=sys.stderr)
    return 0


def cmd_validate(args) -> int:
    profile = _load_json(Path(args.profile))
    cards = _cards(profile)
    if not cards:
        print("validate OK: no case_studies block (feature disabled)")
        return 0

    by_id = {c["id"]: c for c in cards}
    number_by_id = {c["id"]: str(c["number"]) for c in cards}
    phrase_by_id = {c["id"]: (c.get("phrase") or "").strip() for c in cards}

    lead_ids = _lead_ids(Path(args.leads))
    status = _classified_status(Path(args.classified))
    classified_raw = _load_json(Path(args.classified))
    personalize = [lid for lid in lead_ids
                   if status.get(lid) != "needs_review"]

    brainstorm_path = Path(args.brainstorm)
    if not brainstorm_path.exists():
        print(f"validate FAILED: {brainstorm_path} missing", file=sys.stderr)
        return 1
    brainstorm = _load_json(brainstorm_path)

    errors: list[str] = []
    no_card_count = 0
    for lid in personalize:
        # A qualified nonprofit is explicitly marked no-card by classify
        # (candidate_cards == []), so it must NOT carry a case_study.
        no_card = classified_raw.get(lid, {}).get("candidate_cards") == []
        entry = brainstorm.get(lid)
        cs = entry.get("case_study") if isinstance(entry, dict) else None
        if no_card:
            no_card_count += 1
            if cs is not None:
                errors.append(f"lead {lid}: nonprofit (candidate_cards=[]) "
                              f"must have NO case_study")
            continue
        if not isinstance(cs, dict):
            errors.append(f"lead {lid}: missing case_study")
            continue
        card_id = cs.get("card_id")
        if card_id not in by_id:
            errors.append(f"lead {lid}: unknown card_id {card_id!r}")
            continue
        if str(cs.get("number")) != number_by_id[card_id]:
            errors.append(f"lead {lid}: number {cs.get('number')!r} != "
                          f"profile {number_by_id[card_id]!r} for {card_id}")
        if (cs.get("phrase") or "").strip() != phrase_by_id[card_id]:
            errors.append(f"lead {lid}: phrase {cs.get('phrase')!r} != "
                          f"profile {phrase_by_id[card_id]!r} for {card_id}")

    # needs_review leads must NOT carry a card (they are generic-stamped)
    for lid in brainstorm:
        if lid in personalize:
            continue
        entry = brainstorm.get(lid)
        if isinstance(entry, dict) and entry.get("case_study"):
            errors.append(f"lead {lid}: needs_review lead has a case_study "
                          f"(should be generic)")

    if errors:
        print(f"validate FAILED ({len(errors)} problem(s)):", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    print(f"validate OK: {len(personalize)} personalize lead(s) "
          f"({len(personalize) - no_card_count} with a frozen case_study, "
          f"{no_card_count} nonprofit/no-card), {len(by_id)} card(s) in library")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="assign_cards.py",
        description="Optional case-study card assignment: plan / validate",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="print leads needing cards (enabled:false if no block)")
    p.add_argument("--profile", required=True, help="campaign_profile.json")
    p.add_argument("--leads", required=True, help="01_leads.json")
    p.add_argument("--classified", required=True, help="03_classified.json")
    p.set_defaults(func=cmd_plan)

    v = sub.add_parser("validate", help="fail-closed check of brainstorm case_study")
    v.add_argument("--profile", required=True, help="campaign_profile.json")
    v.add_argument("--leads", required=True, help="01_leads.json")
    v.add_argument("--classified", required=True, help="03_classified.json")
    v.add_argument("--brainstorm", required=True, help="04_brainstorm.json to check")
    v.set_defaults(func=cmd_validate)

    pg = sub.add_parser("plan-generic",
                        help="group needs_review leads into segments with frozen cards")
    pg.add_argument("--profile", required=True, help="campaign_profile.json")
    pg.add_argument("--leads", required=True, help="01_leads.json")
    pg.add_argument("--classified", required=True, help="03_classified.json")
    pg.set_defaults(func=cmd_plan_generic)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
