# Atlas — Bugs Found & Fixed (running log)

Everything below is real: it happened in a run, was caught (by a gate, a human, or an audit), and was fixed. Organized by root cause, newest work last. Dates are the fix date; commits are the engine commit that shipped it.

---

## 1. The Fork — the big one (Northwind run, 2026-09-16)

**What went wrong.** The agent in Drew's isolated session rebuilt the engine by hand instead of running the 7 stages. It wrote **98 ad-hoc scripts** (`ingest.py`, `build_research.py` with research hardcoded as Python tuples, `classify.py`, `brainstorm_medium_needs.py`, per-wave `write_chunkNN.py` / `author.py` / `qc_deterministic.py` / `export_stage7.py`) that reimplemented every stage, bypassed `runqueue.py` entirely, and used a **weaker bespoke QC** that shipped 14 [mis-]qualified leads. Root cause: a long run thinned the conductor's context, it stopped re-reading its own skill, and rebuilt the pipeline "from memory."

**What fixed it (defense in depth):**
- **Early drift guard** in `runqueue.py` — `claim` and `mark … done` refuse (exit 1) when a stage-reimplementation script is in the batch dir. Caught at the *first* stage transition, not a day in.
- **Classifier-stem regex fix** (`7e9396b`) — the original regex required the extension right after the base name, so the real fork files (`export_stage7.py`, `write_chunk05.py`) would have sailed through. Now matches the filename **stem**.
- **`pipeline_lint.py`** — fail-closed pre-delivery gate (drift + runqueue-bypass + CSV validity).
- **`fork_watchdog.py`** — periodic sweep; only the literal `FORK SIGNALS DETECTED` string acts.
- **Escalation ladder + circuit breaker** — first refusal: delete + re-run once; second refusal: hard-fail the batch and stop for a human.

---

## 2. Slack message-hygiene leak (Contoso run, 2026-09-21)

**What went wrong.** The 27-hour Contoso run posted **~26 messages** to `#am-finley` where the rule allows exactly one: 5 giant "resume-frame" dumps (thousands of words of Goal/Instructions/Discoveries/Accomplished/Next-steps), 17 one-line status/error lines ("w09 done", "fixing the N QC failures", "two sub-agents clobbered chunk 17"), and a **double-posted completion** laced with internals. Root cause: the "empty final reply" rule was instruction-only and buried mid-skill — on every context compaction the conductor re-emitted its state frame as the final reply, which auto-posts to the connected Slack channel.

**What fixed it (`0cb7811`, conductor v24→v25):**
- The "final reply relays to Slack" block **promoted to the very top** of the conductor skill, with the four observed leak classes named explicitly.
- Resume/context frames now go to a **file** (`runs/<batch>/conductor-context.md`), never a final reply.
- Completion message pinned to a **strict template**: outcome + files/counts + review ask only. No confidence bands, QC internals, proof-stats, or housekeeping notes.
- **Flagged to owner, not repo-fixable:** a true relay-side mechanical gate (make auto-post opt-in per turn) is a *platform* change — the chat-header Slack connection auto-posts the final reply and no container config controls it.

---

## 3. Engine drift — prototype DNA still hardcoded (2026-08-28 → 2026-09-08)

**What went wrong.** The generalized engine still carried prototype leftovers: research dimensions and export columns hardcoded, a hardcoded `website_assessment` export column, a disqualification path, and a 3-email shape.

**What fixed it:**
- Research dimensions + export columns made **profile-driven** (`output.research_columns`, `research.assessment`).
- **Disqualification removed** (`67f66de`) — statuses are now `qualified` | `needs_review`; every lead gets an email.
- **4-email sequence** (`62f5d07`) — E1 hook / E2 proof / E3 follow-up / E4 breakup + one shared subject.
- **Single-offer schema** (`869fce6`) — price dropped from offers, routing de-emphasized.

---

## 4. `queue.py` shadowed Python's stdlib `queue` (2026-08-29)

**What went wrong.** The run-queue script was named `queue.py`, which shadowed Python's stdlib `queue` module and broke `urllib3`/`requests` imports in `fetch.py`/`enrich.py` (`AttributeError: LifoQueue`).

**What fixed it.** Renamed to `runqueue.py`. **Never rename it back** — it's load-bearing.

---

## 5. Classify multi-offer fall-through — silent misrouting (Contoso, `1e9cb0c`, classify v9)

**What went wrong.** The classify skill's multi-offer fallback said "if no rule matches, assign the default/last rule." Contoso has no default rule, so finance-list leads with `client_segment == other` (banks, credit unions, payroll) were **silently routed to the contoso-media-homes offer**.

**What fixed it.** No-match now routes to `needs_review` (generic copy). A catch-all segment must be an *explicit* rule, never an implicit fall-through. The 21 affected w02 leads were excluded with reasons rather than re-pitched to the wrong segment.

---

## 6. Research context blow-up (~240K wasted tokens/wave) (`5fdc055`)

**What went wrong.** Stage 2 echoed the full `website_content` text into the research record — ~240K output tokens per 200-lead wave, which put the research sub-agent at 75–100% of the context window on input alone.

**What fixed it.** Research now emits `website_content_chars` (an int) + `key_details` (a compact natural-language digest of personalizable facts). Raw text stays in `02_fetch.json`, which downstream stages never read. `fetch.py` also dedupes boilerplate.

---

## 7. Stage-5 copy-quality failure modes (Northwind + Contoso, ongoing through v29)

Recurring authoring defects caught by the chunk gate and cross-wave QC, each now structurally prevented or flagged:

| Failure | Fix |
|---|---|
| Dropped greeting (w02 7 leads; w04 "No pressure, Sam."; w07 chunk 03 all greetingless) | `email_checks.py` structural gate on every chunk |
| Zero-contraction sequences (read like a generator, ~170 bodies) | contraction check `[A-Za-z]'[A-Za-z]` + authoring rule 11 |
| Bare type noun ("the firm/practice/shop") | rule 4 + QC check |
| Duplicate subjects across chunks/waves (25 collisions found) | cross-wave QC pass, rewritten to 0 |
| E2 two-paragraph fusions; E4 "crammed paragraph" | QC re-pass after merge; split into two paragraphs |
| "That's exactly the kind of…" / "That's [adj] [noun]" formula | declared an AI tell, banned (`5edc018`) |
| **E1 opener stacking fragments + dangling "means" pivot** (Drew, 2026-09-29) | **rule 15 (`be7476b`, write-emails v29)**: opener must be ONE connected thought |

---

## 8. QC hallucination classes — Finley Brooks lessons (Contoso, `908e0c4`)

**What went wrong.** Two distinct failure classes surfaced at scale:
1. **Gated / false-absence claims** — copy asserting something that the fetched page didn't support.
2. **Wrong-lead copy** — a 35-year fiduciary wealth advisory got a whole sequence about pre-IPO deals; copy written against the wrong lead. Individual fact-checks passed because the claims were each plausible — the *whole sequence* was simply irrelevant.

**What fixed it:**
- QC now verifies against **`02_fetch.json` raw text**, never the LLM digests (the digest is authored, not ground truth).
- QC must flag copy that is *wholly irrelevant* to the company, not just fact-check individual claims.
- **Pricing-regex false positive**: "his fees are results-based" was wrongly flagged as our-pricing — now profile-sanctioned, not a pricing leak.

---

## 9. Chromium pool — slow and RAM-hungry (2026-09-16, `6c0abfd`)

**What went wrong.** The old fetcher ran 6 isolated Chromium browsers; a 17-walled-URL benchmark took 2:39 and ~4 GB RAM.

**What fixed it.** Shared-browser rewrite: ONE Chromium per process fanning out to up to **16 isolated tabs** on an async loop (Playwright's sync API can't share a browser across threads). Result: 1:36 at ~2.3 GB — **~2× faster at half the RAM**, knee at ~12 tabs. A docs bug (README/ONBOARDING still said "6 slots") was fixed (`b1f4231`) and a weekly grep keeps the numbers in sync.

---

## 10. Small-but-real process bugs (caught in audits)

- **Stray repo-root `06_qc.json`** — a QC sub-agent wrote to CWD instead of the run dir (byte-identical duplicate of a wave's auto-pass entries). Deleted; lesson: canonical paths must always be the run dir.
- **`contoso-media-finance-w05` CSV missing the `assigned_tier` column** — repaired during final assembly.
- **`contoso-media-finance-w06` state.json marked done at stage 6** while `07_enriched.csv` already existed — stage 7 backfilled via `runqueue mark`.
- **Python curly-quote trap** — `\u2019` (curly apostrophes) slipping into `05_emails.json` during Python edits (`a464968`). Rule: author ASCII apostrophes only.
- **Git tracking caveat** — `.gitignore` lists `runs/` but `runs/acme-tax-sample/` was already tracked; use `git rm -r --cached`, not `.gitignore` alone.
- **`requests`/`urllib3` not preinstalled** — pip-installed once; environment note recorded.
- **Profile TTL 365 → 180 days** (corrected to the intended 6-month expiry).
- **`memory_append` 30s timeout** — durable notes route to `/root/.wiki/inbox/` files on disk instead.

---

## 11. Cross-session staleness — I answered from a stale read (2026-09-29)

**What went wrong.** I reported Drew's Stark Labs task as "never started / list not attached" from an old read — it had actually progressed to a **completed 634-contact run**. This is the "aloof Command Center" failure.

**What fixed it.** A **cross-session AM status-check cron** (every 30 min) that reads `runqueue.py status` + each AM session's transcript fresh, and maintains a rolling snapshot at `/root/.wiki/am-status.md`. Moved to the **Detroit – Atlas Comms** chat per your request. Standing rule: never answer about an AM's task state from memory — read the session first.

---

## 12. Platform outage (not a code bug — flagged to dev)

**What happened (2026-09-23 → 2026-09-29).** The agent container was unreachable for ~6 days: `exec` failed on every call with an internal error, `read_file` reported the container stopped/hibernating, while `session_status` still claimed "running". No state was lost; the queue was empty on recovery and HEAD unchanged.

**Diagnosis.** LXC agent container on a shared Proxmox host — the container itself was healthy the whole time; the agent↔container bridge degraded under host load. **Flagged to dev** as "LXC agent container becomes tool-unreachable under host load; agent appears 'down' while container is healthy." Fix is platform-side, not engine-side.

---

## 13. US-CA production run — orchestration-shell wedges (2026-10-02/03, `88220d1`)

The 23-wave / 4,590-lead `demo-agency-outbound` run completed and delivered clean, but it cost ~14 corrective nudges across its life. The engine core (stages 1-7) ran clean throughout — every failure was in the **orchestration shell** around it. Five recurring root causes, now mechanized:

1. **Stale drain ledger (froze the scheduler ~5×).** `runs/.drain/<am_id>.json` held an `in_flight` entry whose stage had already landed (a `landed` never called after the artifact wrote), or whose sub-agent died mid-stage. `drain.py plan` trusted the ledger as truth and never re-surfaced the stage. **Fix:** `plan` now self-heals — drops an entry whose `next_stage` advanced past it, or older than `STALE_AFTER_SECONDS` (45 min), and re-derives from disk. Ledger is a no-double-spawn *hint*, never the source of truth.
2. **Compaction-yield loop (≈3h hard freeze, 19:50–22:45 UT).** The conductor woke, emitted an empty turn, and idled without executing a tool call — un-nudgeable (3 nudges landed, zero acted on). **Fix:** conductor skill now carries an explicit break-out rule — execute a tool call FIRST, never yield again until a pipeline action actually ran.
3. **QC-remediation-before-merge stray (w16).** A wave merged + exported `06_qc.json` that still carried `qc_pass=false` leads. **Fix:** `export.py` now refuses to export while any false lead remains (remediate + re-merge is a hard stop).
4. **`/tmp/` forks (`chunk03.py` / `brainstorm_chunk01.py`).** Sub-agents hand-rolled stage scripts outside the batch dir, evading the batch-dir drift scan. **Fix:** `pipeline_lint.py` + `runqueue.py` drift scan now also cover `/tmp/`, content-scoped so unrelated agents' files can't trip it.
5. **Model-pinning drift (two modes).** Spawns fell back to default DeepSeek, and stage-4 brainstorm once ran on the THINKING model. **Fix:** conductor skill now states `model=` must be pinned on every spawn, with both modes named and a verify-the-announce-footer step.

---

### Pattern worth naming

Most of the serious bugs share one root cause: **an instruction that lived only in prose, buried deep in a skill, and vanished the moment context thinned.** The fix that actually stuck every time was **mechanizing the rule** — a deterministic gate (`email_checks.py`, `runqueue.py` drift guard, `pipeline_lint.py`) or a file (`conductor-context.md`, `am-status.md`) instead of a sentence. That's the recurring lesson: if it matters, it can't live only in the prompt.

---

## 14. Generic-lead copy: one template + biggest card shipped to everyone (2026-10-05, `a501040` + applied)

**What went wrong.** In the `demo-agency-outbound` US-CA deliverable, every `needs_review` lead (unreachable site, no Apollo description — 149 of 4,590) was stamped from ONE hardcoded generic template: "I can reach buyers in your market… I recently booked 342 meetings for a manufacturer." Two defects, both flagged by the AM:
1. The angle made no sense for banks / nonprofits / construction firms ("buyers in your market").
2. "342 / manufacturer" is the library's biggest card, defaulted onto every generic row regardless of what the lead actually is — a bank got "manufacturer", a nonprofit got "manufacturer".

**Root cause.** `stage5.py stamp-generic` wrote the same single template across all `needs_review` leads, with no business-type signal. `needs_review` leads have no reachable content, so the only usable match signal is the Apollo `Industry` label.

**Fix.** Per-segment generic handling, driven by a new `case_studies.generic_routing` block in the profile (5 segments keyed on Industry substring → frozen closest-kind card or none): nonprofit → no card (sponsor/partner framing, no proof line); financial → `business_advisory_ma` 38+; insurance → `insurance` 130; construction → `construction_site` 182; logistics → `packing_logistics` 37. `assign_cards.py plan-generic` groups the `needs_review` leads into segments deterministically; one thinking-model template is authored PER segment; `stage5.py stamp-generic` stamps each lead from its segment's template; `stage5.py verify-generic` is a fail-closed gate that pins every "booked {N}" number to the frozen card (or requires no proof line when there is no card). Backfill applied across all 23 waves (17 with generic leads), combined CSV rebuilt + re-validated (0 hard / 0 warnings), re-published to the same Sheet, completion re-relayed to the AM.

**Mechanized guard.** `verify-generic` is the deterministic backstop — stage 6 auto-passes `needs_review` leads (no facts to verify), so a hallucinated proof number would otherwise ship silently.

---

## 15. Full list run for an unregistered, unapproved client (2026-10-05, `84257ec`)

**What went wrong.** A 1,600-lead `Umbrella` list was run as an 8-wave full-list job with no `clients.json` roster entry and no AM approval. The standing expectation is: new client → sample first → AM feedback back-and-forth → approval → then the full list.

**Fix.** (1) Paused the in-flight waves (`fail` with "paused: sample-first review pending"), staged a 20-lead sample instead. (2) Registered `Umbrella` in `clients.json` (`status: sample`, `am_approved: false`). (3) Conductor Flow step 2 now hard-codes sample-first intake: any client that isn't `live` + `am_approved` gets a 20-lead sample → Sheet → active feedback solicitation → approval → then waves. Full lists are gated on `onboarding.am_approved: true`.
