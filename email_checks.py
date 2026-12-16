#!/usr/bin/env python3
"""Deterministic email checks — the mechanical half of QC.

This is the shared source of truth for the STRUCTURAL/mechanical email rules
that don't need an LLM. Two consumers:

  1. Stage 5 fan-out (early gate): the conductor runs
       python3 email_checks.py --chunk <chunk.json> --leads <01_leads.json> \
           [--profile <campaign_profile.json>]
     on each 10-lead chunk the instant it lands, so a structural defect
     (missing greeting/signoff, crammed paragraphs, em-dash, internal-name
     leak, broken subject) is caught at the CHUNK boundary and re-spawned
     immediately — not after 200 chunks at the QC stage.
  2. validate_emails.py (delivery backstop): imports the same check_* functions
     to gate the final CSV.

Pure and mechanical — NO LLM judgment. The LLM QC stage (atlas-qc) is now
scoped to fact-verification and soft cross-lead checks only; it trusts that the
hard rules below have already been enforced here.

Hard failures (exit 1): greeting/signoff on all four emails, crammed paragraphs,
non-ASCII dashes/quotes, internal-name leak, subject shape (3-4 words, not an
AI formula), and a word-count over the HARD ceiling (60 for E1, 50 for E2,
40 for E3, 30 for E4).
Sign-off is `Best,` or `Regards,` — nothing after (the sending platform fills
the signature). Warnings (printed, never fail): word-count over the SOFT target
(50 for E1, 40 for E2, 30 for E3, 20 for E4), company name-drop.
"""
from __future__ import annotations

import argparse
import difflib
import itertools
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

# SOFT TARGETS — the authoring model should stay at or under these. Going over
# only WARNS (never fails): a 41-word line is a nudge, not a re-iteration.
# Owner 2026-10-13: emails were too long and got zero replies; E1 was cut to a
# two-line shape. Owner 2026-10-14: E1 restored to the 3-beat shape (customers
# -> offer -> proof + sample-ask CTA), so E1's budget loosened to 50/60.
WORD_CAPS = {"email_1": 50, "email_2": 40, "email_3": 30, "email_4": 20}
# HARD CEILINGS — the real cap. Going over HARD-fails (re-author required), so
# copy can never balloon. Deliberately looser than the soft target (owner: aim
# for 50, don't re-iterate until 60) to kill the trim churn.
HARD_WORD_CAPS = {"email_1": 60, "email_2": 50, "email_3": 40, "email_4": 30}
FIELDS = ["email_1", "email_2", "email_3", "email_4"]

# sentence boundary: .!? followed by whitespace + a capital, or end of string.
# The capital lookahead means an abbreviation period like "U.S. markets" is NOT
# counted as a sentence end.
_SENT = re.compile(r"[.!?](?=\s+[A-Z]|$)")
# em dash (U+2014) / en dash (U+2013)
_DASH = re.compile("[\u2013\u2014]")
# curly quotes and apostrophes (U+2018/2019/201C/201D)
_CURLY = re.compile("[\u2018\u2019\u201c\u201d]")
# greeting must be "Hi <name>," on its own line; <name> may not be empty
_GREET = re.compile(r"^Hi [^,]+,$")

# formulaic AI subject openings — banned patterns, matched case-insensitively
_SUBJECT_AI = re.compile(
    r"\b(quick question|15 minutes|re: your|following up|your website|"
    r"just checking in|touching base|i wanted to reach out|thinking of you|"
    r"hope this finds you)\b",
    re.IGNORECASE,
)

# meta-narration leaking the model's own instruction into copy — the observed
# "No proof line, just partner outreach handled for you" defect. Never appears
# in real copy; flag it as a warning (surfaced) and hard-fail it at the chunk
# authoring gate so it is re-authored immediately.
_META_NARRATION = re.compile(
    r"\b(no proof line|proof line|proof card|case[- ]study)\b", re.IGNORECASE,
)

# bare "More {noun}" count-phrase subject — the observed cross-list spam tell
# (e.g. "More corporate sponsors", "More freight shippers"). Banned: subjects
# must vary per lead, and this pattern reads as mass-mail.
_SUBJECT_MORE = re.compile(r"^more\b", re.IGNORECASE)

# --- cross-lead collision detection (the deterministic dedupe the LLM QC used
# to do, and the worker used to hand-roll per-wave /tmp scripts for). Ported
# here so there is ONE repo gate. Runs over a MERGED 05_emails.json on
# QUALIFIED leads only (needs_review leads legitimately share one template per
# segment). Hard failure when qualified leads share a sentence.
COLLIDE_FUZZ = 0.95         # difflib ratio for "near-identical line" across leads
COLLIDE_MIN_LEN = 25        # only lines this long are "personalized content" worth deduping —
                            # shorter lines are stock closers/softeners ("worth a look",
                            # "interested") that legitimately repeat across a large list.
COLLIDE_HEAD_WORDS = 4      # shared 4-word skeleton head = a phrase family
COLLIDE_HEAD_MIN_LEADS = 8  # skeleton head must recur on >= this many leads to HARD-fail
                            # (a 2-lead coincidence is not a collapse; a list-wide rut is)
EXACT_MIN_LEADS = 3         # an exact dupe must recur on >= this many leads to fail —
                            # two leads landing on the same sentence is noise, not a rut
CHUNK_HEAD_WORDS = 3        # per-chunk authoring gate: a shared 3-word sentence head
CHUNK_HEAD_MAX_LEADS = 3    # may open the same slot on at most this many leads in a chunk

_SIGNOFFS = {
    "best,", "regards,", "best regards,", "thanks,", "many thanks,",
    "cheers,", "kind regards,",
}


def paragraphs(body: str) -> list[str]:
    return [p.strip() for p in body.split("\n\n") if p.strip()]


def sentence_count(para: str) -> int:
    return len(_SENT.findall(para))


def normalize(s: str) -> str:
    """lowercase + strip punctuation + collapse whitespace, for dup detection."""
    s = re.sub(r"[^\w\s]", " ", (s or "").lower())
    return re.sub(r"\s+", " ", s).strip()


def e1_opener(body: str) -> str:
    """First body line after the greeting (the E1 opener)."""
    paras = paragraphs(body)
    for p in paras[1:]:
        if p.strip() and p.strip() not in ("Best,", "Regards,"):
            return p.strip()
    return ""


def _internal_names(profile: dict | None) -> list[str]:
    names = []
    if profile:
        names += [n for n in profile.get("qc", {}).get("internal_names", []) if n]
        for off in profile.get("offers", []):
            lbl = off.get("internal_label")
            if lbl:
                names.append(lbl)
    return names


def check_subject(subject: str) -> list[str]:
    """Hard failures for the subject line."""
    fails = []
    s = (subject or "").strip()
    words = s.split()
    if not (3 <= len(words) <= 4):
        fails.append(f"subject: {len(words)} word(s) (want 3-4): {s[:60]!r}")
    if _SUBJECT_AI.search(s):
        fails.append(f"subject: formulaic AI pattern: {s[:60]!r}")
    if _SUBJECT_MORE.search(s):
        fails.append(f"subject: formulaic 'More X' count phrase (must vary): {s[:60]!r}")
    return fails


def check_body(body: str, field: str, internal_names: list[str],
               company_name: str = "") -> tuple[list[str], list[str]]:
    """Return (hard_failures, warnings) for one email body."""
    hard: list[str] = []
    warn: list[str] = []
    paras = paragraphs(body)
    if not paras:
        return [f"{field}: empty body"], []

    if not _GREET.match(paras[0]):
        hard.append(f"{field}: bad greeting {paras[0][:30]!r}")
    if paras[-1].strip() not in ("Best,", "Regards,"):
        hard.append(f"{field}: missing signoff (ends {paras[-1][:30]!r})")

    # crammed paragraphs: 2+ sentences in one block between greeting and signoff
    mids = paras[1:-1] if len(paras) > 2 else paras[1:]
    for p in mids:
        if sentence_count(p) >= 2:
            hard.append(f"{field}: crammed paragraph "
                        f"({sentence_count(p)} sentences): {p[:60]!r}")

    if _DASH.search(body):
        hard.append(f"{field}: em/en dash present")
    if _CURLY.search(body):
        hard.append(f"{field}: curly quote present")

    m = _META_NARRATION.search(body)
    if m:
        warn.append(f"{field}: meta-narration leak {m.group(0)!r}")

    low = body.lower()
    for n in internal_names:
        if n and len(n) >= 3 and n.lower() in low:
            hard.append(f"{field}: internal-name leak {n!r}")

    # word budget — two tiers. SOFT target (aim for it): warn only, so a 51-word
    # line nudges but never loops. HARD ceiling (the real cap): fail, so copy
    # can never balloon. Owner rule: aim <=50, re-iterate only above 60 (E1).
    wc = len(body.split())
    if wc > WORD_CAPS[field]:
        warn.append(f"{field}: {wc} words > target "
                    f"{WORD_CAPS[field]} (hard cap {HARD_WORD_CAPS[field]})")
    if wc > HARD_WORD_CAPS[field]:
        hard.append(f"{field}: {wc} words > hard cap "
                    f"{HARD_WORD_CAPS[field]}")

    # company name-drop — warn; the LLM QC judges it with context (generic
    # company names like "Acme" are not always a true drop)
    cn = (company_name or "").strip()
    if cn and len(cn) >= 4 and cn.lower() in low:
        warn.append(f"{field}: possible company name-drop {cn!r}")

    return hard, warn


def check_entry(entry: dict, internal_names: list[str],
                company_name: str = "") -> tuple[list[str], list[str]]:
    """Check one {subject, email_1..4} entry. Returns (hard, warn)."""
    hard: list[str] = []
    warn: list[str] = []
    subject = entry.get("subject", "") if isinstance(entry, dict) else ""
    hard += check_subject(subject)
    for f in FIELDS:
        if f not in entry or not (entry.get(f) or "").strip():
            hard.append(f"{f}: missing/empty")
            continue
        h, w = check_body(entry[f], f, internal_names, company_name)
        hard += h
        warn += w
    return hard, warn


def _load_profile(path: Path | None) -> dict | None:
    if not path or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _body_core_lines(body: str) -> list[str]:
    """Body lines excluding the greeting and signoff, for cross-lead dedupe."""
    out = []
    for i, line in enumerate([l for l in body.split("\n") if l.strip()]):
        if i == 0 and re.match(r"^hi\b", line.strip(), re.IGNORECASE):
            continue
        if line.strip().lower().rstrip() in _SIGNOFFS:
            continue
        out.append(line.strip())
    return out


def _is_proof_line(line: str) -> bool:
    """A case-study proof line: the card's number + result word. Its facts are
    frozen by card assignment (honest, must match the card), so recurrence is NOT
    a spam tell — only the lead-in varies, and that is gated separately."""
    low = (line or "").lower()
    has_num = bool(re.search(r"\d+\+?", low))
    has_result = any(w in low for w in ("meeting", "conversation", "call", "booked", "book "))
    return has_num and has_result


def collide(emails: dict, qualified: set) -> dict:
    """Cross-lead collision report over a merged 05_emails.json.

    Returns {"exact_dupes": {label: [lead_ids]}, "fuzzy": [..], "head_families": {label: [lead_ids]}}.
    Only QUALIFIED leads are compared — needs_review leads share one template per segment.
    Short lines (stock closers) and proof lines (frozen card facts) are EXEMPT: at list
    scale those legitimately repeat. Everything else — opener, connector, offer line,
    sample offer, nudge, long close — must read freshly per lead, so a recurring
    full sentence there is a genuine tell and fires the gate. The offer is a MEANING
    said fresh each time, never a reusable string: restating sender.what_we_do
    verbatim across leads is exactly the failure this gate catches.
    """
    def key_of(x):
        return int(x) if str(x).isdigit() else 0

    lines = []  # (lead, eno, line)
    for lead in sorted(emails, key=key_of):
        if str(lead) not in qualified:
            continue
        rec = emails[lead]
        for ekey, eno in (("email_1", 1), ("email_2", 2), ("email_3", 3), ("email_4", 4)):
            for l in _body_core_lines(rec.get(ekey, "")):
                lines.append((lead, eno, l))

    # 1) exact normalized-line dupes within the same email number (long lines only)
    exact = defaultdict(list)
    for lead, eno, l in lines:
        nl = normalize(l)
        if len(nl) < COLLIDE_MIN_LEN or _is_proof_line(l):
            continue
        exact[(eno, nl)].append(lead)
    exact_dupes = {f"email_{eno}|{nl}": sorted(set(v), key=key_of)
                   for (eno, nl), v in exact.items()
                   if len(set(v)) >= EXACT_MIN_LEADS}

    # 2) near-identical (difflib >= 0.95) lines within the same email number (long lines only)
    fuzzy = []
    by_eno = defaultdict(list)
    for lead, eno, l in lines:
        if len(normalize(l)) >= COLLIDE_MIN_LEN and not _is_proof_line(l):
            by_eno[eno].append((lead, l))
    seen = set()
    for eno, items in by_eno.items():
        items = sorted(set(items), key=lambda x: (key_of(x[0]), x[1]))
        for (a, la), (b, lb) in itertools.combinations(items, 2):
            if a == b:
                continue
            na, nb = normalize(la), normalize(lb)
            if na == nb:
                continue
            r = difflib.SequenceMatcher(None, na, nb).ratio()
            if r >= COLLIDE_FUZZ:
                k = tuple(sorted([f"{a}|email_{eno}", f"{b}|email_{eno}"]))
                if k in seen:
                    continue
                seen.add(k)
                fuzzy.append({"email": eno, "leads": sorted([a, b], key=key_of),
                              "ratio": round(r, 3), "a": la, "b": lb})

    # 3) shared 4-word skeleton heads (phrase family) across >= HEAD_MIN_LEADS leads
    heads = defaultdict(set)
    for lead, eno, l in lines:
        if _is_proof_line(l):
            continue
        n = normalize(l)
        if len(n) < COLLIDE_MIN_LEN:
            continue
        words = n.split()
        if len(words) < COLLIDE_HEAD_WORDS:
            continue
        heads[(eno, " ".join(words[:COLLIDE_HEAD_WORDS]))].add(lead)
    head_families = {f"email_{eno}|{h}": sorted(v, key=key_of)
                     for (eno, h), v in heads.items() if len(v) >= COLLIDE_HEAD_MIN_LEADS}

    return {"exact_dupes": exact_dupes, "fuzzy": fuzzy, "head_families": head_families}


def chunk_head_families(chunk: dict) -> dict:
    """Per-chunk authoring gate: a shared 3-word sentence head may open the same
    slot on at most CHUNK_HEAD_MAX_LEADS leads within a chunk. This is PREVENTION —
    it fires while the authoring sub-agent still owns all 10 leads and can vary the
    head, before the cross-chunk merge ever sees the copy. Exempt: proof lines and
    short lines. The offer line is NOT exempt — it must vary per lead too."""
    heads = defaultdict(set)
    for k, entry in chunk.items():
        for f in FIELDS:
            for l in _body_core_lines(entry.get(f, "")):
                if _is_proof_line(l):
                    continue
                n = normalize(l)
                if len(n) < COLLIDE_MIN_LEN:
                    continue
                words = n.split()
                if len(words) < CHUNK_HEAD_WORDS:
                    continue
                heads[(f, " ".join(words[:CHUNK_HEAD_WORDS]))].add(k)
    return {f"{f}|{h}": sorted(v) for (f, h), v in heads.items()
            if len(v) > CHUNK_HEAD_MAX_LEADS}


def cmd_collide(args) -> int:
    emails = json.loads(Path(args.collide).read_text(encoding="utf-8"))
    classified = json.loads(Path(args.classified).read_text(encoding="utf-8"))
    qualified = {str(k) for k, v in classified.items()
                 if isinstance(v, dict) and (v.get("status") or "").strip().lower() == "qualified"}

    rep = collide(emails, qualified)
    n_exact = len(rep["exact_dupes"])
    n_fuzzy = len(rep["fuzzy"])
    n_heads = len(rep["head_families"])
    print(f"collide: {len(emails)} leads ({len(qualified)} qualified) -> "
          f"{n_exact} exact dupes, {n_fuzzy} fuzzy >= {COLLIDE_FUZZ}, {n_heads} skeleton families")
    for label, leads in sorted(rep["exact_dupes"].items()):
        print(f"  EXACT {label}: leads {leads}")
    for f in rep["fuzzy"]:
        print(f"  FUZZY email_{f['email']} ({f['ratio']}) leads {f['leads']}: {f['a'][:50]!r} ~ {f['b'][:50]!r}")
    for label, leads in sorted(rep["head_families"].items()):
        print(f"  FAMILY {label}: leads {leads}")
    return 1 if (n_exact or n_fuzzy or n_heads) else 0


def cmd_chunk(args) -> int:
    chunk_path = Path(args.chunk)
    leads_path = Path(args.leads)
    profile = _load_profile(Path(args.profile) if args.profile else None)

    leads = json.loads(leads_path.read_text(encoding="utf-8"))
    by_id = {str(l["lead_id"]): l for l in leads}
    chunk = json.loads(chunk_path.read_text(encoding="utf-8"))
    names = _internal_names(profile)

    total_hard = 0
    total_warn = 0
    for k, entry in chunk.items():
        lead = by_id.get(str(k), {})
        company = (lead.get("company_name") or "").strip()
        hard, warn = check_entry(entry, names, company)

        # meta-narration ("no proof line") is HARD at authoring: force a re-author
        # before this defect ever reaches a merge or the delivery CSV.
        for f in FIELDS:
            body = (entry.get(f) or "") if isinstance(entry, dict) else ""
            if _META_NARRATION.search(body):
                hard.append(f"{f}: meta-narration leak "
                            f"{_META_NARRATION.search(body).group(0)!r}")

        if hard:
            total_hard += len(hard)
            print(f"[lead {k}]")
            for x in hard:
                print(f"    HARD - {x}")
        if warn:
            total_warn += len(warn)
            for x in warn:
                print(f"    warn - {x}")

    # per-chunk head budget — PREVENTION: a shared 3-word sentence head on >3 leads
    # within this chunk is a rut the authoring model can still fix in place.
    fams = chunk_head_families(chunk)
    if fams:
        print("\nchunk head-budget failures:")
        for label, leads in sorted(fams.items()):
            total_hard += 1
            print(f"    HARD - shared head {label!r} on {len(leads)} leads: {leads}")

    print(f"\nemail_checks: {len(chunk)} lead(s), {total_hard} hard failure(s), "
          f"{total_warn} warning(s)")
    return 1 if total_hard else 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="email_checks.py",
        description="Deterministic email checks (stage-5 chunk gate OR cross-lead collision gate)",
    )
    ap.add_argument("--chunk", help="chunk JSON {lead_id: {...}} (structural gate)")
    ap.add_argument("--leads", help="01_leads.json for company_name (name-drop warn)")
    ap.add_argument("--profile", default=None, help="campaign_profile.json for leak checks")
    ap.add_argument("--collide", help="merged 05_emails.json (cross-lead collision gate)")
    ap.add_argument("--classified", help="03_classified.json (which leads are qualified)")
    args = ap.parse_args()

    if args.collide:
        if not args.classified:
            print("--collide requires --classified", file=sys.stderr)
            return 2
        return cmd_collide(args)
    if not args.chunk or not args.leads:
        print("--chunk requires --leads (or use --collide + --classified)", file=sys.stderr)
        return 2
    return cmd_chunk(args)


if __name__ == "__main__":
    sys.exit(main())
