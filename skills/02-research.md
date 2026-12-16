# Atlas Research (Stage 2)

Fetch each lead's website (primary source), then extract a structured facts object. Facts only — never invent.

## Step 0 — Run the shared fetcher (MANDATORY)

Do NOT write your own HTTP/parsing code. A hardened, deterministic fetch module owns all network + text-extraction + platform-detection logic:

```
cd /path/to/atlas-agent
python3 fetch.py --input runs/<batch>/01_leads.json --output runs/<batch>/02_fetch.json
```

`02_fetch.json` maps `lead_id -> { url, alive, text, status, bot_walled, platform, blank }`.
- `text` is clean, boilerplate-stripped visible page text (≤6000 chars).
- `platform` is the detected ecommerce platform (Shopify / WooCommerce / Wix / Magento / BigCommerce / Squarespace / PrestaShop / unknown) from raw HTML — trust it, do not recompute.
- `alive=false` means unreachable or bot-walled after the full ladder (requests → retry → Chromium with JS-challenge wait).
- If `fetch.py` errors, fix the script (it is the single source of truth) — never replace it with ad-hoc fetching.

There is NO social enrichment step. `enrich.py` and `02b_enrich.json` no longer exist — social/SEO signals were removed as unused legacy (owner 2026-10-02). Skip them entirely.

## Step 1 — Semantic extraction (YOU are the extraction model)

Read `02_fetch.json` + `01_leads.json` + `campaign_profile.json` and, for each lead, produce the full research record in `02_research.json` (map `lead_id -> record`). Process in `lead_id` order.

### Always-on record fields (every field required)

```
website_alive: bool            # = fetch.alive
website_content_chars: int     # len(fetch.text) when alive, else 0 (kept for audit/compatibility)
key_details: str               # curated digest (see below) — brainstorm + write-emails PRIMARY personalization source
content_source: str            # "website" | "apollo_description" | null — where summary/facts came from
platform: str                  # = fetch.platform (unknown when not applicable)
business_type: enum            # local|B2B|SaaS|ecommerce|consulting|healthcare|manufacturer|nonprofit|other
summary: str                   # 1-2 sentences, what the business does (facts only)
top_opportunity: str           # 1 sentence, per the profile's opportunity lens
```

Do NOT echo the raw fetched text back into the record. The full `website_content` field is GONE — the fetch text lives only in `02_fetch.json` (which downstream stages never read). Emit the two compact fields above instead: `website_content_chars` (an int, for classify) and `key_details` (the digest, for brainstorm/write-emails).

### `key_details` — the brainstorm digest (the personalization payload)

`key_details` is a compact natural-language digest of the concrete, personalizable facts a copywriter needs to write a SPECIFIC angle. Write it in plain prose, 2-5 short sentences (or tight bullets), ~80-200 words. Ground every sentence in the source (site text, or the Apollo description when that is the source). Never invent.

Cover, when visible in the source:
- what they actually sell/do — specific, not a category label
- platform/stack and scale (catalog size, product lines, locations, staff, markets served)
- content & marketing activity (blog/social cadence, ad channels, review/reputation signals)
- the sharpest visibility/positioning signal relevant to THIS client's offer (per `research.opportunity_prompt` and each assessment field's `prompt`)
- one or two concrete numbers/names ONLY if they are in the source and personalizable

Make it information-dense: every sentence should be a fact a writer can actually turn into an angle. Skip boilerplate, navigation, cookie text, prices in product cards, and anything you would not say about the business to a colleague. `key_details` is read by Stage 4 (`atlas-brainstorm`) and Stage 5 (`atlas-write-emails`) — it is their PRIMARY personalization source.

### Profile-declared assessment fields (no hardcoded website_assessment)

The profile declares assessment dimensions in `campaign_profile.research.assessment` — a map of `field_name -> { enum: [...], prompt: "..." }`. For EACH key, add a field whose value is ONE of that field's `enum` values, judged from the site text (or the Apollo description, when that is the source) using that field's `prompt`. If `research.assessment` is absent, emit NO assessment field.

### Fallback when the site is unreachable (bot-walled) but a description exists

If `alive=false` BUT `01_leads.json` has a non-empty `company_description` for that lead, do NOT write the generic "Content could not be retrieved" record. Instead:
- `website_content_chars = 0`, `website_alive = false`, `content_source = "apollo_description"`, `platform = "unknown"`.
- `key_details` = a 2-4 sentence digest of the description's personalizable facts (what they do, category, any specifics in the description — nothing invented).
- `summary` = a 1-2 sentence restatement of what the description says the company does (facts only, no invented detail beyond the description).
- `top_opportunity` = the sharpest angle from that description (per the profile's opportunity_prompt / opportunity lens).
- Every declared assessment field is judged from the description text.

This lets a walled lead still get a personalized (not invented) email.

### Extraction rules
- `summary` / `business_type` / `key_details` / assessment fields MUST come from the fetched text (`02_fetch.json` `text` field) or the Apollo description when that is the source. Never state a fact that is not in the source.
- `website_content_chars` = char length of `fetch.text` when `alive` is true, else `0`. Copy it straight from the fetch record — do not recompute.
- `top_opportunity` uses `campaign_profile.research.opportunity_prompt` when present; otherwise default to "the sharpest angle relevant to this client's offer, grounded in the source."
- **Truly unreachable with no description** (`alive=false` and no `company_description`): `website_content_chars=0`, `key_details=""`, `content_source=null`, `business_type="other"`, `platform="unknown"`, `summary="Content could not be retrieved (bot-walled/unreachable)."`, `top_opportunity="no site found at all"`, assessment field takes the enum value meaning "not visible / unknown".
- Do NOT put boilerplate (screen-reader notices, cookie banners, nav lists) into `summary` or `key_details`.

## Rules
- A single lead's failure must not stop the stage — write its conservative record and continue.
- Never fabricate. If the content is unreadable and no description exists, record it as unreachable rather than guessing.

## Chunked mode (conductor fan-out)
The conductor shards Step 1 (extraction) into per-chunk sub-agents because a
single extraction pass over a 200-lead wave reads ~300K tokens of raw fetch
text and thins context. Step 0 (fetch) ALWAYS runs ONCE for the whole wave
BEFORE chunking — the deterministic pass is not sharded.

When the conductor spawns you for ONE extraction chunk, the task names a
specific lead-id list and a chunk output path like
`runs/<batch>/chunks/02_research_chunkNN.json`. In that case:

- Process ONLY the `lead_id`s named in the task, in the order given. Ignore
  every other lead in the inputs.
- `02_fetch.json` already exists for the WHOLE wave — pull each named lead's
  fetch data by its `lead_id`. Do NOT re-run fetch.py.
- Write the named leads to the chunk path given, as `{lead_id: record}`,
  `ensure_ascii=False`, `indent=2`.
- Do NOT write `02_research.json` yourself — the conductor merges chunks
  deterministically (`shard.py merge`). Writing the full file in chunked mode
  is a bug.
- All extraction rules above apply unchanged, within your chunk.

## Handoff
Report per-lead status (fetched / bot-walled-with-description / unreachable) + the output path. Stage 3 (`atlas-classify`) consumes `02_research.json`.
