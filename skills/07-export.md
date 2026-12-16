# Atlas Export (Stage 7)

Assemble the final enriched CSV from all stage artifacts. Pure deterministic assembly — no LLM, never mutate data. This stage is driven by the repo-root `export.py` script, NOT a sub-agent.

## Run it
```
cd /path/to/atlas-agent
python3 export.py --batch runs/<batch>
```
It writes `runs/<batch>/07_enriched.csv` and prints `export OK: <N> leads -> ...`.

## Input
- `/path/to/atlas-agent/runs/<batch>/00_raw.csv` — the verbatim audit copy of the raw leads CSV (original input columns, in original order).
- `01_leads.json`, `03_classified.json`, `04_brainstorm.json`, `05_emails.json`, `06_qc.json`, `campaign_profile.json` (same batch dir).

## Column layout (owner 2026-10-02 — emails first, then subject, then the original input verbatim, then derived)
```
email_1, email_2, email_3, email_4, subject,
<every column from 00_raw.csv, in its original order>,
status, business_type, top_opportunity, campaign_angle, offer, qc_notes,
<segment_column?>           # assigned_tier, ONLY when campaign_profile.routing exists
```

- `email_1..4` and `subject` come from `05_emails.json`.
- The original input columns are copied VERBATIM from `00_raw.csv` (the raw CSV ingest saved), joined by row position — lead_id i == raw data row i. Nothing invented, dropped, or reordered.
- `status` (qualified / needs_review) and `assigned_tier` come from `03_classified.json`; `business_type` and `top_opportunity` from `02_research.json`; `campaign_angle` and `offer` from `04_brainstorm.json`; `qc_notes` from `06_qc.json`.
- **`assigned_tier` is emitted ONLY when `campaign_profile.routing` exists** (a multi-offer client where the segment actually varies). For a single-offer client, `assigned_tier` is constant across every row and carries no information — omit the column entirely.
- There is NO `confidence_score`, `tier_confidence`, or `qc_pass` column. `qc_pass` is constant `true` on any delivered CSV (the delivery gate blocks a `false` row), so `qc_notes` carries the per-lead QC signal instead. Confidence scoring was removed as legacy.

## Rules
- Preserve row order from `01_leads.json`; one row per lead. Match by POSITION (row index = lead_id order), NOT by `website` — duplicate URLs exist across leads and must not cross-wire emails.
- Blank/missing values → empty string.
- Escape CSV properly (quote fields containing commas/quotes/newlines). UTF-8 output.
- Never invent or reorder data.

## Handoff
Deliver the CSV path. Report final counts (qualified/needs_review + per-segment) and list any leads with non-empty `qc_notes`.
