# Atlas Dynamic Customizer — New-Agent Onboarding

**What you are building:** a 7-stage AI pipeline that turns a CSV of raw leads into a
tier/segment-classified, email-enriched CSV — **where the sender, the offer, and the
target audience change every run.** This is the same engine as the prototype Lead
Customizer, generalized: the prototype's hardwired product ladder becomes a per-run
`campaign_profile.json`.

**The one idea that makes it dynamic:** every run takes TWO inputs, not one:

1. `leads.csv` — the raw list of prospects.
2. `campaign_profile.json` — the *client-specific* config: who is sending, what they
   offer, who they're writing to, and (optionally) how to segment the list.

The 7-stage engine never changes. Only the profile changes. 150 clients = 150 profiles,
one engine.

---

## 1. Repo layout

```
/path/to/atlas-customizer/
  fetch.py                 # copied verbatim (org-agnostic): deterministic fetch + clean + platform-detect
  export.py                # copied verbatim (org-agnostic): stage-7 deterministic CSV assembly
  expire_profiles.py       # copied verbatim (org-agnostic): profile lifecycle (stamp/check/sweep/restore/purge)
  copy_history.py          # copied verbatim (org-agnostic): per-client copy memory, written INTO the profile's copy_memory block
  runqueue.py                 # run queue + resume: submit/status/claim/next/running/next-stage/mark/complete/fail
  browser_semaphore.py     # cross-process semaphore: bounds total concurrent Chromium (shared fetch pool)
  stage5.py                # stage 5 split plan (personalize vs needs_review) + generic stamping + fail-closed merge
  email_checks.py          # deterministic structural email gate (per-chunk at fan-out; shared by validate_emails.py)
  validate_emails.py       # delivery backstop: same structural checks on the final CSV
  pipeline_lint.py         # fail-closed drift/state/validate gate before delivery
  clients.json             # the client roster: AM ownership + onboarding/last-run state per client
  knowledge/industries.json # legacy authoring reference (seed vocabulary; not read at runtime)
  profiles/<client>.json    # one per client — the ONLY thing that varies
  runs/<batch>/            # per-run artifacts
    campaign_profile.json  # client profile (copied here at run start)
    00_raw.csv
    01_leads.json
    02_fetch.json
    02_research.json
    03_classified.json
    04_brainstorm.json
    05_emails.json
    06_qc.json
    07_enriched.csv
```

---

## 2. The campaign profile (the dynamic layer)

This is the ONLY thing that varies per client. Schema, with annotations:

```jsonc
{
  "sender": {
    "org_name": "the agency",          // full company name
    "short_name": "the agency",        // what to call them in body copy
    "sign_off_name": null,              // IGNORED — emails end at "Best,"/"Regards," with nothing after; the platform fills the signature
    "voice": "plain, direct, no jargon",// style guide for the copywriter
    "program_gloss": "how to name the client's program once, for a lay reader (e.g. \"the R&D tax credit\") — never a bare acronym",
    "program_short": "how to shorten it after first mention (e.g. \"the credit\")",
    "work_types": "per-client work-type vocabulary: what the prospect's work actually looks like in this niche",
    "communication_style": "how THIS client's buyers want to read (short scannable lines / bullets / short paragraphs)",
    "what_we_do": "one sentence: what the sender sells",
    "who_we_are": "one sentence about the sender, used to humanize the value frame"
  },

  "audience": {
    "description": "who the leads are (this client's ICP)",
    "buyer_trigger": "the recurring pain we name in the first line",
    "industries": "any"                 // informational only — classification stays research-derived
  },

  // NEW — profile-driven research/classification dimensions (replaces the old
  // hardcoded website_assessment / website confidence rubric that leaked over
  // from prototype). Omit any of these to take the default.
  "research": {
    // map field_name -> { enum: [...], prompt: "..." }. Each key becomes a research
    // field judged from the site text. Empty => no assessment field is produced.
    // There is NO hardcoded website_assessment anymore.
    "assessment": {},
    // one sentence telling the research model what top_opportunity should identify.
    "opportunity_prompt": "..."
  },
  "offers": [                            // single offer for the vast majority of clients
    {
      "id": "managed-outreach",          // internal id; NEVER in copy
      "internal_label": "Demo Agency Managed Outreach",  // NEVER in copy
      "proof_asset": "a sample outbound sequence written for your niche",  // the specific fix named in E1/E2
      "deliverables": ["..."],           // what's included
      "value_prop": "one sentence: what the fix does for them",
      "who_its_for": "B2B teams that want outbound without hiring SDRs"
    }
    // RARE: a client with 2+ distinct offers lists more here (see routing)
  ],

  // "routing" is OPTIONAL and RARE — omit it for single-offer (the normal case).
  // When present it holds { rules: [ { offer: <id>, when: "<expr>" } ] }.

  "qc": {
    "internal_names": ["the agency", "the agency", "Managed Outreach"],  // tier-name-equivalent leak list
    "no_our_pricing": true,
    "no_ad_spend_minimums": false
  },

  "output": {
    "segment_column": "assigned_tier",              // rename to "assigned_offer" if you prefer
    "research_columns": ["business_type", "sr_ed_eligibility"]  // ordered research fields -> CSV columns (default: ["business_type"] + assessment keys)
  }
}
```

### Work-type vocabulary + communication style (lives in the client profile)

There is NO separate cross-client industry layer anymore. Everything the copywriter
needs to know about how this client's buyers think and read lives in the profile:

- `sender.work_types` — the value-frame vocabulary: what the prospect's work actually looks like in this client's niche.
- `sender.communication_style` — how THIS client's buyers want to read (short scannable lines, bullet points, short paragraphs).

`knowledge/industries.json` is a legacy authoring reference (seed vocabulary when
writing a new profile) — it is NOT read at runtime.

### Multi-offer routing (RARE — only if a client genuinely sells 2+ offers)

The normal client has ONE offer and NO routing block. Routing only exists for the
rare client with multiple distinct offers, and only then:

```jsonc
"routing": {
  "rules": [
    { "offer": "revenue-engine",  "when": "business_type == ecommerce" },
    { "offer": "foundation",      "when": "business_type == manufacturer" },
    { "offer": "presence",        "when": "true" }   // default catch-all
  ]
}
```

First matching rule wins (tie-breaker = list order). Omit `routing` entirely for a
single-offer client — the pipeline then assigns every lead to `offers[0]`.

### Profile lifecycle (6-month inactivity expiry)

Each profile carries a `lifecycle` block:

```jsonc
"lifecycle": {
  "created_at": "auto-set at creation (ISO-8601)",
  "last_used": "auto-stamped at every run start (ISO-8601, null until first use)",
  "expire_after_days": 180        // per-client override of the 6-month default
}
```

Handled by `expire_profiles.py` (deterministic, in the repo):

- `stamp <client>.json` — set `last_used` = now (the conductor calls this at every run start).
- `check` — read-only report of every profile's age and remaining days.
- `sweep` — ARCHIVE any profile whose `last_used` (or `created_at` if never used) is older than `expire_after_days`. Moves **only the profile JSON** to `profiles/_expired/` and appends a tombstone to `profiles/_expired/_log.jsonl`. The copy-memory ledger is never touched.
- `restore <client>.json` — bring an archived profile back from `profiles/_expired/` and re-stamp it as used (resets its clock). Use this when a client comes back or returns after pausing.
- `purge` — hard-delete everything under `profiles/_expired/` (the tombstone log is kept). Only run on explicit request.

The conductor runs `stamp` + `sweep` at the start of every run, so a profile auto-archives after 6 months of non-use. Expiry is a soft delete (archive) by design — a client who comes back is one `restore` away. `purge` is the only destructive step.

### Client quirks + copy memory (the profile is a living record)

A profile is not a frozen worksheet — it accumulates knowledge about the client across runs.

**Quirks** (`quirks` block in the profile):
```jsonc
"quirks": {
  "notes": ["durable guidance about THIS client's audience, tone, how to talk to their buyers"],
  "dont":  ["hard avoid-list: name-drops, spellings, forbidden phrasings"]
}
```
`notes` shapes the copywriter's voice decisions; `dont` is binding for this client. Add to both over time as you learn what the client (and their market) responds to.

**Copy memory** (`copy_memory` block INSIDE the profile — it is client-specific, so it lives under the profile, not as a sibling file):
This is NOT a dump of generated copy — generated copy already lives in the run artifacts. It holds two kinds of curated entries the user feeds in:

```jsonc
"copy_memory": {
  "historical": [
    { "copy": "copy the client used before", "outcome": "worked"|"no_result"|"negative"|null, "note": null }
  ],
  "templates": [
    { "copy": "template the client handed over", "use": "keep_in_mind"|"inspiration"|"avoid", "note": null }
  ]
}
```

- `historical` — copy the client actually used **before** the customizer existed, with any known outcome.
- `templates` — a template the client hands over, tagged `keep_in_mind` (honor as a constraint), `inspiration` (draw on the voice/rhythm), or `avoid` (binding).

Handled by `copy_history.py` (writes into the profile's `copy_memory` block):
- `add-historical <client_id> "<copy>" [worked|no_result|negative] [note]`
- `add-template <client_id> <keep_in_mind|inspiration|avoid> "<copy>" [note]`
- `mark <client_id> <worked|no_result|negative> "<query>" [note]` — set an outcome on existing historical entries.
- `report <client_id>` — historical winners/losers + templates by use tag.

The write-emails stage reads `copy_memory` before writing: echo `worked` / `inspiration` patterns (never verbatim), honor `keep_in_mind`, and avoid `no_result` / `negative` / `avoid`. Because it lives inside the profile, archiving/restoring the profile carries this history with it as one client object. It only grows.

### Wave mechanics (the ONE track — owner directive 2026-09-19)

Whole lists are split into **200-lead waves** and run through runqueue, never as one giant batch. `waves.py submit <client_id> <am_id> <leads.csv>` does the split + submit (labels `<client_id>-wNN`). The conductor drains them via `drain.py` (the single scheduler — `drain.py plan <am_id>` → `complete`/`claim`/`spawn` → stages via canonical fan-out), and stage-7 export assembles ONE combined CSV across all waves at the very end (exclusions in a separate sheet with reasons). Multi-wave draining is ON by default (`ATLAS_MAX_LISTS_PER_AM=3`, `ATLAS_MAX_CONCURRENT_LISTS=4`); set `ATLAS_MAX_LISTS_PER_AM=1` for serial. 200/wave is the Northwind-proven operating point — the largest wave that reliably fits a single-pass research sub-agent's context without degradation, keeping overhead and cross-wave collision risk low. Stage 5's internal ≤4-chunk fan-out is independent of wave size.

### Intake flow (owner directive 2026-09-18 — profiles are NOT owner-gated)

1. **Start building immediately.** The moment an AM gives a client name, begin the profile and register it in `clients.json`. Assume every new client mention = a NEW client unless stated otherwise. You MAY double-check the profile/client name with the AM after logging it — never block on it.
2. **Resolve the client from short OR full names.** Match on `client_id`, `org_name` and the entry's `aliases` (case-insensitive). Use `resolve_client.py "<name>"` — it prints the `client_id` (exit 0 = one match, 1 = none, 2 = ambiguous). Keep `aliases` populated so "Northwind", "Northwind CPA", "Contoso" and "Contoso Media" all land correctly.
3. **Always get + scrape the client's own website.** If the messaging worksheet doesn't include the client's website, ASK for it — every time. Scrape it and pull what they do, proof, positioning and tone into the profile. (This is the org being represented, distinct from lead sites in stage 2.)
4. **Only ask what's missing and would sharpen the copy — then stop.** Ask once, don't drag the conversation, sense when the AM is done and immediately produce the 10-lead custom email sample.
5. **ICP exclusion = drop non-ICP leads (AM-directed, pre-ingest).** If an AM asks to exclude leads on ICP grounds, drop the non-ICP leads. This is a PRE-INGEST list filter, not a return of in-pipeline disqualification — the 7-stage pipeline still never drops a lead that reaches it (every submitted lead gets an email). Exclusion happens at list-prep: filter non-matching rows, report what was dropped and why (never silently). **Deliver exclusions in a SEPARATE tab/sheet** (or a separate `_excluded.csv`), never merged into the final combined CSV — each excluded row carries its reason.

---

## 3. The 7 stages — what to COPY vs what to PARAMETERIZE

| Stage | Skill name | Reuse |
|---|---|---|
| 1 Ingest | `atlas-ingest` | **COPY verbatim** (rename prototype→atlas, path→atlas-customizer) |
| 2 Research | `atlas-research` | **COPY verbatim** + the 3 scripts |
| 3 Classify | `atlas-classify` | **REBUILD** — reads `campaign_profile.routing` instead of hardwired tiers |
| 4 Brainstorm | `atlas-brainstorm` | **REBUILD** — reads `campaign_profile.offers` instead of PRODUCTS.md |
| 5 Write emails | `atlas-write-emails` | **COPY the craft** (voice/format/rules); parameterize the proof-asset source |
| 6 QC | `atlas-qc` | **COPY** + parameterize the `internal_names` leak list from the profile |
| 7 Export | `export.py` (deterministic) | **COPY** — no LLM; emits emails-first + original columns + derived |

The reusable skill bodies are in `skills/*.md` — recreate them on the new agent with
`skill_manager`, changing only: skill name, workspace path, and (where noted) the
profile-driven fields. **The registered skills on the live agent are authoritative** —
`skills/*.md` are handoff snapshots kept in sync with them (regenerate from
`skill_manager preview` if they ever drift).

---

## 4. The reusable skills (verbatim bodies in `skills/`)

- `skills/01-ingest.md` — copy as `atlas-ingest`.
- `skills/02-research.md` — copy as `atlas-research`; it already calls `fetch.py`.
- `skills/07-export.md` — copy as `atlas-export`; stage 7 is deterministic (`export.py`), no segment-column parameterization.
- `skills/06-qc.md` — copy as `atlas-qc`; replace the hardcoded tier-name list
  `{Be Found, Be Present, ...}` with `campaign_profile.qc.internal_names`.

---

## 5. What to rebuild (the 3 prototype-specific stages)

### 5a. `atlas-classify` (replaces prototype-classify)

Classification and routing are profile-driven now. There is NO disqualification — every lead gets an email.

- Binary status: `qualified` (personalize) when `content_source` is `website` or `apollo_description`; otherwise `needs_review` (generic). No 0-100 scoring (removed 2026-10-02).
- `routing: null` → every lead gets `assigned_tier = offers[0].id`; `routing.rules` → evaluate in order, first matching `when` wins.
- Output `03_classified.json` shape: `{ lead_id -> { status, assigned_tier, tiebreaker_rule, candidate_cards? } }` (`status` is `qualified` or `needs_review`).

### 5b. `atlas-brainstorm` (replaces prototype-brainstorm)

Read `campaign_profile.offers` (no pricing — the `price` field was dropped from the schema):

- `campaign_angle`: one line framing the pitch. `qualified` → a specific angle from `key_details` + `top_opportunity`; `needs_review` → generic angle from `sender.what_we_do`.
- `offer`: the offer's `internal_label` + `deliverables` + `proof_asset`, as internal plain text.
- Never surface `internal_label` in the `campaign_angle`. Keep `offer` text free of any name that's in `qc.internal_names`.

### 5c. `atlas-write-emails` (copy craft, parameterize source of truth)

Copy the FULL craft from the prototype write-emails skill (voice, 4-email structure, E1
hook → E2 woven observation+proof → E3 follow-up nudge → E4 close/breakup, subject
rules, no-pricing, no-dashes, no-bare-noun, varied CTAs, `Hi {First name},` … `Best,`).
Only two things change:

1. The proof asset / specific fix now comes from `campaign_profile.offers[].proof_asset`, not a hardcoded tier→asset map.
2. The sender identity (who "I" is) comes from `campaign_profile.sender`. If the sender is an agency writing on behalf of a client, write from the client's point of view, not the agency's.

Everything else — the anti-template rules, the "author literal text by hand, never write a generator script" rule, the platform-name discipline, the 3-line E2 shape — transfers as-is.

---

## 6. Models (sub-agents are the model; no API key)

- All stages → GLM 5.2-chat (model id `<CHAT_MODEL_ID>`)
- `atlas-write-emails` → GLM 5.2 THINKING (model id `<THINKING_MODEL_ID>`)

---

## 7. How a run works (conductor skill `atlas-customizer`)

1. User drops `leads.csv` **and** a `campaign_profile.json` (or names which client profile to use).
2. Copy the profile into `runs/<batch>/campaign_profile.json`; stamp + sweep profiles.
3. **Queue the batch** (`runqueue.py submit <client> <leads.csv> <am_id>`) — always stages as `queued`, copying the raw CSV to `00_raw.csv`. Then **drain the AM's queue** via `drain.py plan <am_id>` (the single scheduler: `complete` finished waves, `claim` queued waves, `spawn` the next stage of each running wave) and `claim` each runnable batch.
4. Run stages 1→7 in order, one at a time, each consuming the prior artifact. Verify each output file exists before continuing; `runqueue.py mark <batch> <stage> done` after each. **Every LLM pass shards** (owner directive 2026-10-02): stages 2/3/4 via `shard.py` (plan → chunk sub-agents → fail-closed merge, ≤8 chat streams in flight), stage 5 via `stage5.py` (plan → personalize chunks ≤4 thinking streams in flight vs `needs_review` generic leads stamped from one template; each chunk passes the `email_checks.py` structural gate as it lands; `stage5.py merge` assembles), stage 6 via `stage6.py` (QC chunks ≤8 in flight + generic auto-pass). Stage 7 is deterministic `export.py` (no LLM); fetch is deterministic and already parallelizes internally (16 requests workers + 12 Chromium tabs).
5. A stage that errors on one lead must not crash the run — mark that lead `needs_review`/"pipeline error" and continue.
6. After Stage 7: `runqueue.py complete <batch>`, then deliver the single full-list `07_enriched.csv` + counts.

**Concurrency rule (owner directive): ONE running list per AM.** `submit` never refuses on an active client (a client can have waves). `claim` is the gate — it refuses while that AM already has a running batch, so extra lists from a busy AM stay queued and drain FIFO. `browser_semaphore.py` bounds total concurrent Chromium page fetches (default 16 slots, `ATLAS_BROWSER_SLOTS` to tune) so 5 simultaneous lists share the browser budget instead of thrashing the container.

Preserve lead order across all artifacts; export matches by POSITION (row index), never by website.

**Delivery rule (hard):** whole-list = ONE combined CSV with ALL leads, delivered ONCE at the end. Batching/sharding is INTERNAL ONLY — never wave-by-wave partial CSVs, never stage/progress chatter to AM channels. Post one completion message per deliverable, run to completion with no idle gap, and state one generous ETA up front (`leads × ~18s`).

---

## 8. Validate before first real run

1. Copy `fetch.py`/`export.py`/`expire_profiles.py`/`copy_history.py` into the repo.
2. Recreate the 8 skills verbatim from `skills/*.md`; classify/brainstorm/export/research already read the profile.
3. Run one single-offer profile end-to-end on a 5-lead sample; eyeball that:
   - pricing NEVER appears in email copy,
   - the sender reads as the client (not the engine),
   - subjects are 3–4 words, human, paraphrased,
   - E2 is 3 lines (observation → proof → CTA).
   ✅ VALIDATED — Northwind ran 15 waves end-to-end (2,035 leads) through this exact pipeline; single-offer path is production-proven.
4. Then run a multi-offer profile to confirm routing works.
   ✅ VALIDATED (2026-09-16) — `runs/multi-offer-test/` ran all 7 stages on a 3-offer profile. 5/5 leads routed correctly: rule order (first-match-wins) verified (lead 3 hit `has_ecommerce == true` before the manufacturer rule), catch-all fallthrough verified (lead 2 → `default-plan`), and every lead got a segment (needs_review leads still receive an email). Routing carried through brainstorm → write-emails → export with no cross-tier leakage. See `atlas-pipeline-timeline.md`.
5. Create a fresh agent (new identity, new repo) for this — do NOT bolt it onto the prototype agent.

---

## 9. Files in this handoff

- `fetch.py`, `export.py`, `expire_profiles.py`, `copy_history.py` — copy verbatim into the new repo.
- `campaign_profile.example.json` — a filled single-offer example.
- `skills/00-conductor.md` … `07-export.md` — all 8 reusable skill bodies.
- `knowledge/industries.json` — legacy authoring reference (seed vocabulary for new profiles; not read at runtime).
- This `ONBOARDING.md` — the master instruction.
