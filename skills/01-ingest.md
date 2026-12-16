# Atlas Ingest (Stage 1)

Validate a raw leads CSV and emit a canonical JSON lead list for downstream stages.

## Input
- The raw leads CSV is already at `/path/to/atlas-agent/runs/<batch>/00_raw.csv` (runqueue `submit` wrote it verbatim — this is the audit copy stage 7 reads). Read it from there; do NOT re-copy it.
- Required columns: `website`, `company_name`. Optional: `email`, `first_name`, `last_name`, `company_description`.
- Workspace dir: `/path/to/atlas-agent/runs/<batch>/` (create it if missing; `<batch>` is a timestamp or the user-provided label).

## Header aliases (Apollo and similar exports)
The client CSV may not use the canonical column names. Read by header name and recognize these aliases when the canonical name is absent:

- `website`      ← `Company Website Short` (fallback `Company Website Full`), then `Company URL`, then `Website`, then `Company Domain`
- `company_name` ← `Company Name` (fallback `Cleaned Company Name`)
- `email`        ← `Email`
- `first_name`   ← `First Name`
- `last_name`    ← `Last Name`
- `company_description` ← `Company Short Description` (fallback `Industry` when the source export has no description column — treat the industry label as a lead-provided category hint, never as a substitute for real site content)

A row with no website but a `Company LinkedIn Link` is NOT dropped — its `website` becomes empty and `website_blank` stays true. Research (Stage 2) will treat it as unreachable rather than inventing a URL.

## Output
- Write `/path/to/atlas-agent/runs/<batch>/01_leads.json` — a JSON array, one object per lead:
  `{ "lead_id": <0-based row index>, "website": str|"", "company_name": str, "email": str|null, "first_name": str|null, "last_name": str|null, "website_blank": bool, "company_description": str|null }`

`company_description` is the lead's own Apollo "Company Short Description" (a human-written blurb about what the company does). It is a SECONDARY fact source: when the website is unreachable, Stage 2 personalizes from this instead of writing a generic template. Treat it as real lead-provided copy, never as something we invented.

## Steps
1. Read `00_raw.csv`. Handle a UTF-8 BOM, quoted fields, and missing/extra columns gracefully (read by header name, not position). Resolve each canonical column through its aliases.
2. Normalize each row: strip whitespace; treat empty/whitespace-only strings as null; keep names exactly as given; for a non-empty `website` missing a scheme, prepend `https://`.
3. Set `website_blank = true` when website is null/empty after normalization.
4. Do NOT drop duplicates — keep every row (dedupe is a later decision, not ingest's). Preserve row order.
5. Print a one-line summary: row count, count with blank website, count with missing company_name.

## Rules
- Fail loudly (exit non-zero) if `website`/`company_name` are BOTH missing from the header AND none of their aliases are present.
- Missing company_name on a row → use `""` (export handles it). Never invent or repair data beyond adding the URL scheme.

## Handoff
Report the summary line + the output path. Stage 2 (`atlas-research`) consumes `01_leads.json`.
