# Atlas Brainstorm (Stage 4)

Produce `campaign_angle`, `offer`, and (for case-study clients) a frozen `case_study` for each lead, using ONLY `campaign_profile` (never invent product details).

## Input
- `/path/to/atlas-agent/runs/<batch>/02_research.json` + `03_classified.json` + `campaign_profile.json`.

## Output
- Write `/path/to/atlas-agent/runs/<batch>/04_brainstorm.json` — a JSON object mapping `lead_id -> { campaign_angle, offer, case_study? }`.
  - `case_study` is OPTIONAL: emitted ONLY when `campaign_profile.case_studies.cards` exists AND the lead is `qualified`. It is the SINGLE best card, frozen as `{ "card_id": str, "number": str, "phrase": str }` where `number` and `phrase` are COPIED VERBATIM from the chosen card in `case_studies.cards` (no reword, no rounding). Stage 5 consumes it verbatim and does not re-select.

## Rules
- **Read the lead's `key_details` digest as the PRIMARY personalization source** — it is the natural-language block of personalizable facts (what they sell, platform/stack, scale, content/marketing activity, the sharpest visibility signal per this client's offer). Also read `top_opportunity`, `summary`, `platform`, and any profile-declared assessment field. Do NOT look for a `website_content` field — it no longer exists.
- `campaign_angle`: one line framing the pitch, grounded in `key_details`:
  - `status == "qualified"` → a specific angle from `key_details` + `top_opportunity` (concrete, personal).
  - `status == "needs_review"` (no content) → a generic angle from `sender.what_we_do` (no lead-specific facts).
- `offer` (as internal plain text): look up by `assigned_tier`.
  - `assigned_tier` matches an offer `id` → use THAT offer's `internal_label` + `deliverables` + `proof_asset`.
  - `assigned_tier == "needs_review"` (no routing rule matched — the lead fits NO offer, e.g. an `other` segment) → use a GENERIC offer built from `sender.what_we_do` + `sender.program_gloss` ONLY: no `internal_label`, no segment-specific `deliverables`, no segment-specific `proof_asset`. NEVER silently fall back to `offers[0]` — a lead whose `assigned_tier` is not a real offer id must get the generic offer, not the first segment's proof.
- NEVER surface `internal_label` in the `campaign_angle`. The `offer` text handed downstream must be free of any name in `qc.internal_names` — Stage 5 must not leak internal names into copy.

## Case-study pick (OPTIONAL; case-study clients only)
Only when `campaign_profile.case_studies.cards` exists. For each `qualified` lead:

1. Read the lead's `candidate_cards` from `03_classified.json`. If the KEY is absent, fall back to the FULL `case_studies.cards` list. If `candidate_cards == []` (explicit empty — a `business_type == "nonprofit"` lead), emit NO `case_study`: nonprofits get sponsor/partner framing, never a proof card.
2. Pick the SINGLE card whose business is the closest kind to the lead's world, using `key_details` (the rich digest) as the deciding signal. Closest-kind wins over biggest number.
3. Freeze it into `case_study` as `{ "card_id": <id>, "number": <card.number>, "phrase": <card.phrase> }` — `number` and `phrase` copied VERBATIM from the card. Do NOT reword, do NOT round (keep "38+" as-is), do NOT change the phrase. Rewording toward the prospect's world is Stage 5's copywriting job, applied at write time — never here.
4. For `needs_review` leads, emit NO `case_study` (generic copy, no card).

This is the ONE place the card is chosen. Stage 5 must consume `case_study` verbatim and never re-pick.

## Chunked mode (conductor fan-out)
When the conductor shards brainstorm into per-chunk sub-agents, the task names a
specific lead-id list and a chunk output path like
`runs/<batch>/chunks/04_brainstorm_chunkNN.json`. In that case:

- Process ONLY the `lead_id`s named in the task, in the order given. Ignore
  every other lead in the inputs.
- Write them to the chunk path given, as `{lead_id: {campaign_angle, offer,
  case_study?}}`, `ensure_ascii=False`, `indent=2`. `case_study` only for
  case-study clients and only on qualified leads (see the case-study pick
  section).
- Do NOT write `04_brainstorm.json` yourself — the conductor merges chunks
  deterministically (`shard.py merge`). Writing the full file in chunked mode
  is a bug.
- All angle/offer/case-study rules above apply unchanged, within your chunk.

## Handoff
Report the output path. Stage 5 (`atlas-write-emails`) consumes `04_brainstorm.json`.
