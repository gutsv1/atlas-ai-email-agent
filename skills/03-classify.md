# Atlas Classify (Stage 3)

Classify each lead as `qualified` (personalize) or `needs_review` (generic), then segment assignment. Segment routing is profile-driven only for the rare multi-offer client. Every lead gets an email — no lead is disqualified or dropped. There is NO confidence scoring — the 0-100 rubric and high/medium/low bands were removed as legacy (owner 2026-10-02).

## Input
- `/path/to/atlas-agent/runs/<batch>/01_leads.json` + `02_research.json` + `campaign_profile.json` (same batch dir).

## Output
- Write `/path/to/atlas-agent/runs/<batch>/03_classified.json` — a JSON object mapping `lead_id -> { status, assigned_tier, tiebreaker_rule, candidate_cards? }`.
  (`assigned_tier` keeps its name for downstream/export compatibility.)
  - `candidate_cards` is OPTIONAL: emitted ONLY when `campaign_profile.case_studies.cards` exists AND the lead is `qualified`. It is a list of 2-5 card `id`s — the closest-kind candidates for the brainstorm stage to pick from. For a qualified `nonprofit` lead, emit `candidate_cards: []` (explicit empty list — no card, sponsor/partner framing). Omit it for `needs_review` leads (they get generic copy, no card).

## Step 1 — Personalize vs generic (binary, no scoring)
A lead is `qualified` (gets personalized copy) when the research stage produced usable, real content to personalize from:

- `content_source == "website"` (alive site with text), OR
- `content_source == "apollo_description"` (site unreachable but the lead's own description exists).

Otherwise (`content_source` is null — no site content AND no description) the lead is `needs_review` → generic stamped template, no invented facts.

That is the ONLY rule. Do not compute a 0-100 score, do not assign high/medium/low bands, do not add signal points.

## Step 2 — Segment assignment (profile-driven)
- **Single offer (default; no `routing` block present)**: every lead gets `assigned_tier = offers[0].id`, `tiebreaker_rule = "single_offer"`. This is the normal case — one client, one offer, no routing.
- **Multi-offer (RARE; `campaign_profile.routing.rules` present)**: evaluate rules in order; the first rule whose `when` expression matches the lead's research record wins; assign that offer's id. Log the rule in `tiebreaker_rule`. If NO rule matches, assign `needs_review` — NEVER fall through to the last rule. (A non-target lead silently pitched the last segment is worse than a generic email. If a client wants a catch-all segment, it must be an EXPLICIT rule, never an implicit fall-through.) Only a client that genuinely sells 2+ distinct offers uses this.
- Evaluate `when` expressions against the research record fields only (e.g. `business_type`, `platform`, and any profile-declared assessment field). Never route on an assumed ad budget or an unobserved field.

## Step 3 — Candidate case-study cards (OPTIONAL; case-study clients only)
Only when `campaign_profile.case_studies.cards` exists (most clients have no such block — skip this whole step for them). For each `qualified` lead:

- Read the lead's `business_type` and `summary` from `02_research.json` (coarse signal is enough here — the brainstorm stage does the fine pick).
- **Nonprofits never get a card.** If `business_type == "nonprofit"`, emit `candidate_cards: []` (an explicit empty list) and skip the pick — nonprofits get sponsor/partner framing with NO proof line (see brainstorm + write-emails), never a case-study card.
- Choose 2-5 candidate card `id`s from `case_studies.cards` whose business is plausibly closest to the lead's world. Order them closest-first. This is a COARSE filter, not the final pick — do not agonize; cast a slightly wide net (2-5) so brainstorm has the right card available.
- Write them as `candidate_cards: ["card_id", ...]` on the lead's record.
- NEVER emit a card id that is not present in `case_studies.cards`. NEVER emit more than 5 or fewer than 2.
- For `needs_review` leads, emit NO `candidate_cards` (they are generic-stamped, no card).

## Rules
- No ICP/size exclusions, no disqualification — every lead gets exactly one segment and an email. Leads with no usable content (unreachable, no description) become `needs_review` (generic copy), never dropped.
- Route ONLY on visible research signals.

## Chunked mode (conductor fan-out)
When the conductor shards classify into per-chunk sub-agents, the task names a
specific lead-id list and a chunk output path like
`runs/<batch>/chunks/03_classified_chunkNN.json`. In that case:

- Process ONLY the `lead_id`s named in the task, in the order given. Ignore
  every other lead in the inputs.
- Write them to the chunk path given, as `{lead_id: {status, assigned_tier,
  tiebreaker_rule, candidate_cards?}}`, `ensure_ascii=False`, `indent=2`.
  `candidate_cards` only for case-study clients and only on qualified leads (see Step 3).
- Do NOT write `03_classified.json` yourself — the conductor merges chunks
  deterministically (`shard.py merge`). Writing the full file in chunked mode
  is a bug.
- All classification/routing/candidate rules above apply unchanged, within your chunk.

## Handoff
Report counts (qualified/needs_review + per-segment) + the output path. Stage 4 (`atlas-brainstorm`) consumes `03_classified.json`.
