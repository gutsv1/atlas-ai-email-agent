# Atlas — Weekly Health Check

Runs every Monday 09:00 UTC (schedule `atlas-weekly-health-check`). Purpose: catch
discrepancies, issues, and inefficiencies before they bite a production run. Report to the
OWNER (dashboard chat, not an AM Slack channel) as a short ranked list — only flag things
that are actually wrong or drifting; don't restate green state at length.

## 1. Git hygiene

- `git status --short` — anything uncommitted beyond `profiles/northwind.json` (the runtime
  `last_used` stamp, which is intentionally uncommitted) is a flag.
- `git log --oneline origin/main..HEAD` — unpushed commits are a flag (push them or note why not).
- `skills/*.md` present (8 files, `00-conductor` … `07-export`) and non-trivial.

## 2. Run queue + resume state

- `python3 runqueue.py status` — any batch `running` with a stale driver, any `failed`,
  or a batch stuck mid-stage (next-stage between 1 and 7 with no activity) is a flag.
  NOTE: no managed batches is NORMAL — Northwind predates the runqueue layer; only post-Northwind lists
  will appear here.
- `python3 runqueue.py next <am_id>` per active AM — a queued batch that never drains is a flag.

## 3. Profile lifecycle

- `python3 expire_profiles.py check` — any profile with `last_used` null, any within ~30 days
  of expiry, or any already-expired-but-not-archived is a flag. 180-day TTL, not 365.

## 4. clients.json ↔ profiles consistency

For each client in `clients.json`:
- `profile_path` resolves and parses.
- `profile.am` matches `clients[].am` (no cross-wired ownership).
- `status` semantics: `sample` (only sample run done) vs `live` (production). `last_run.status`
  is the MOST-RECENT-RUN status and is independent of `status` — do NOT flag a live client
  whose last_run.status is `complete`; that is the correct end state.

## 5. Run artifacts + ad-hoc drift

- `runs/` — a batch is only "incomplete" if it was driven by THIS repo's runqueue/7-stage
  pipeline (expects `01_leads.json`…`07_enriched.csv`). The Northwind wave dirs (`runs/northwind-wNN/`)
  are LEGACY output from the pre-runqueue sharded fork and are not re-run.
  `runs/multi-offer-test/` is a validation fixture with one known `qc_fail=1` (lead 3 E1 57
  words) — expected, not a defect.
- **Stage-reimpl drift (the 2026-09-16 failure):** `python3 pipeline_lint.py` must come back
  clean. A `.py`/`.pyc` inside a run dir whose name matches a stage signature
  (`build_research.py`, `qc_deterministic.py`, `export_stage7.py`, `write_chunkNN.py`,
  `author.py`, `fixpass.py`, etc.) is a flag — it replaces a skill sub-agent and forks the
  engine. If found, archive + delete and re-route that run through `runqueue.py`. A
  differently-named one-off helper script is ADVISORY (allowed if transient), not a flag —
  but flag it if it lingers past the run or appears to duplicate a stage's logic.
  This is now caught EARLY, not just at delivery: `runqueue.py claim` and `mark … done`
  refuse (exit 1) when a reimpl script is in the batch dir, so a fork dies at its first
  stage transition. A run that advanced cleanly to `done` therefore cannot have forked.
- A stage-7 CSV row count that doesn't match `01_leads.json` is a flag.
- `python3 validate_emails.py <latest delivery CSV>` — missing greeting/signoff, wall-of-text
  paragraphs, or internal-name leaks are flags (word-cap overages on a DELIVERED historical
  CSV are content, not structure — report, don't auto-fix).

## 6. Engine drift / stale docs (the recurring failure)

- Grep docs for the current concurrency numbers and make sure they match code:
  `browser_semaphore.DEFAULT_SLOTS` (16), `fetch.py --chromium-workers` (12).
  Any doc still saying "6 slots / 6 workers" is stale.
- Watch for prototype DNA creeping back: hardcoded `website_assessment` export column,
  hardcoded research dimensions, a `disqualify` block (removed 2026-09-08 — should be ABSENT),
  or a 3-email shape (the engine is 4 emails + one shared subject).
- `knowledge/industries.json` must stay a legacy authoring reference (not read at runtime).

## 7. Correctness invariants (spot-check, don't re-derive)

- Export matches rows by POSITION, never by website (duplicate URLs exist).
- No OUR product/service pricing in email copy (a `$` in a client testimonial or the lead's
  own business figures is FINE — the old "no $ at all" was a prototype relic); no internal-name
  leaks; no em/en dashes; E1/E2/E3 ≤55 words, E4 ≤30; subject 3-4 words.
- Every lead gets an email — no disqualification, no drop.

## 8. Resource / concurrency

- `browser_semaphore` slot == one page fetch (post-2026-09-16 rewrite), bounded at
  DEFAULT_SLOTS=16 (~2.3 GB) across all lists. If a future change re-introduces per-fetch
  browser LAUNCHES, flag it — that would make RAM scale with list count again.
- No other unbounded concurrency pool should exist beyond: requests workers (8), chromium
  tabs (12/list, 16 global), stage-5 fan-out (4 in flight).

## Reporting format

Top line = overall verdict (green / N flags). Then a ranked list of flags, each with:
what, where, why it matters, and the one concrete fix. Nothing else. If green, one line.
