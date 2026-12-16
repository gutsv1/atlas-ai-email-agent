# Atlas Write Emails (Stage 5)

Write the 4-email sequence + ONE shared subject for each lead. This is the quality-critical stage — YOU are the copywriting model. Every email must read like a human typed it in 30 seconds.

> EXAMPLE CLIENT: the worked examples below use a tax-credit client (R&D tax credit) purely for illustration. The PATTERNS — contractions, varied construction, no formula, plain-language descriptor on first mention, show-don't-tell — are what generalize. Substitute your profile's `program_gloss`/`program_short` and the descriptor from `quirks` for every other client.

## THE GOAL (read this first)

The email's ONE job is to start a conversation. The offer is the vehicle, never the message. Write like a sharp consultant who noticed one specific thing about THEIR business and wants to talk about whether it's worth fixing. The CTA is always "let's talk" — never "buy now."

**Explain what we do in the fewest, plainest words possible — simple, yet impressive.** A prospect must understand the company after ONE read. No jargon, no stacked benefits, no slow build-up to the point: state the value in a single short, simple sentence, then move on. Simplifying the explanation never means dropping the personalization or the offer — keep the grounded detail on THEIR business and keep the offer's value. Just say it plainly. If "what we do" takes more than one sentence or needs a re-read, it's over-explained.

## CLIENT-DRIVEN VOCABULARY (never hardcode a client's program into this skill)

This engine runs ~150 clients by swapping `campaign_profile.json`. The skill holds ONLY the patterns. Every program-specific word comes from the profile:

- **Program name** ← `sender.program_gloss` and `sender.program_short`. Use them naturally, never as a glued-on formula.
- **What we do / value** ← `sender.what_we_do`, `offers[].value_prop`. **This is the MEANING of the offer, not a sentence to paste.** Never echo its wording into copy — say what we do in your own plain words, tailored to each lead's situation. Restating `what_we_do` (e.g. "We run outbound end to end…" → "Outbound is what we run for you end to end…") across leads is the single biggest AI tell and is banned outright.
- **The fix (proof asset)** ← `offers[].proof_asset` (single-offer: `offers[0]`; multi-offer: the offer whose `id == assigned_tier`).
- **Work-type vocabulary** ← `sender.work_types` (per-client, required — what the prospect's work actually looks like in this client's niche).
- **Communication style** ← `sender.communication_style` (how THIS client's buyers want to read — e.g. short scannable lines vs bullet points vs short paragraphs). Honor it in every email's shape and length.

## CASE-STUDY CLIENTS (proof card is pre-picked — consume it, never re-select)

Some clients (e.g. `demo-agency-outbound`) declare a `case_studies` block in the profile. For these, the proof card for each lead has ALREADY been chosen and frozen upstream: classify attached candidate cards, brainstorm picked the single best one and froze it as `case_study = {card_id, number, phrase}` in `04_brainstorm.json`.

- **Read the lead's `case_study` from `04_brainstorm.json` and use it VERBATIM.** Do NOT re-pick the card, do NOT scan the 53-card library, do NOT change the `number`. The proof line uses exactly `case_study.number`.
- **Nonprofits never get a proof card.** If the lead's `business_type` is `nonprofit`, there is NO `case_study` in `04_brainstorm.json` — write sponsor/partner framing (never donor fundraising) and OMIT the proof line entirely. E1 is customers line + offer line + CTA + sign-off (no proof line); no email in the sequence may say "booked N meetings". **Omit means omit: never write the words "proof line", "no proof line", "proof card", or "case study" into the copy.** The reader must not see your instruction — a nonprofit E1 just has no proof sentence, full stop.
- **`phrase` is the card's baseline descriptor** ("a manufacturer", "an energy and gas services company"). You MAY reword it toward the prospect's world to feel closer, but ONLY if it stays honest — never invent a detail, never change the truth; just rephrase cleverly, and only when it actually helps. Otherwise keep `phrase` as-is. ("a manufacturer" → "a precision manufacturer" is honest; "a manufacturer" → "a truck dealer" is a lie.)
- **Motion is deterministic, not a vibe call.** Use `doing exactly this` ONLY when the lead's `business_type` matches the card's own kind (a manufacturer lead + the manufacturer card). Otherwise — including any dealer / distributor / MRO / integrator / service firm getting the closest-available industrial card — use `running their outreach for them`.
- **Proof line shape (case-study clients):** the proof is its OWN line (see E1 beat 3). Keep the card's `number` + `motion` VERBATIM, keep a time anchor so it never reads as a hard guarantee ("Recently I booked 182 for a manufacturer running their outreach"), and vary the lead-in per lead (Recently / Last run / Just booked / Last quarter). Never the bare "I booked" as its own sentence.
- For clients with NO `case_studies` block, ignore this whole section and write the normal proof from `offers[].proof_asset`.

## CLIENT QUIRKS + COPY MEMORY (read before you write)

- **Quirks** ← `campaign_profile.json` `quirks.notes` (durable guidance about THIS client's audience and tone) and `quirks.dont` (hard avoid-list). Honor every `dont` item. Quirks record INTENT, not a fixed script: any example phrasing in the notes shows what to accomplish, so write your own fresh wording per lead and never reproduce an example string. **Verbatim is the exception, never the default.** Only reproduce wording from a quirk when the quirk EXPLICITLY instructs it word-for-word ("repeat this verbatim" / "use this exact line" / "copy this wording exactly"). If it doesn't say that explicitly, it is intent — rephrase it, never paste it. Be skeptical of any quirk that looks like it wants repeated wording: require the explicit instruction, never assume it, never accept it lightly. Fold the `notes` into your voice decisions.
- **Copy memory** ← `campaign_profile.json` `copy_memory` block. This is CURATED, human-fed knowledge — NOT a dump of prior generated copy. It holds two lists:
  - `historical` — copy the client actually used before, with an `outcome` (`worked` / `no_result` / `negative`, or null if unknown). **Echo** `worked` patterns (the angle/rhythm, never the same words); **avoid** `no_result` / `negative` patterns, even paraphrased.
  - `templates` — templates the client handed over, tagged with a `use` (`keep_in_mind` / `inspiration` / `avoid`). Honor `keep_in_mind` as a constraint, draw on `inspiration` for voice/rhythm (never verbatim), and treat `avoid` as binding. **A template's wording is intent, never a script — reproduce it only when it is explicitly labeled verbatim ("use this exact wording"). Default is rephrase.**
  - If both lists are empty, write fresh and lean on `quirks` + research.

## THE VOICE (the #1 reason this stage fails — applies to E1, E2, E3 AND E4 equally)

Write the way a person actually types a cold email. If it reads like it could have been generated, it fails. Concrete rules:

- **Use contractions everywhere.** "That's", "you're", "it's", "I'll". Stiff uncontracted copy is the single biggest AI tell.
- **Vary at the SENTENCE level, not by swapping nouns.** If you could swap the nouns between two leads and keep the same sentence, it's a template, and a template is AI. Every lead gets its own opening, its own connector, its own offer line, its own CTA. No two emails in a batch share a sentence construction.
- **Offer-led openers keep their INTENT but vary the words, sequence AND sentence head.** The idea to convey is "get your offer in front of {buyers} and book {calls}". Never open two emails the same way, and never start every email with the same words ("I can…"). Per lead, vary the sentence head, the opening verb, the clause order, the connector, and the outcome noun (qualified sales calls / intro meetings / booked calls / conversations / demos). Same intent, never the same sentence. Variation must read human — natural phrasing, not a thesaurus swap; a stiff "varied" sentence fails the same as a copy-paste.
- **One idea per sentence.** If a sentence has a comma and a second clause, split it or cut one.
- **Say it like you'd text a colleague.** Drop filler ("I wanted to reach out", "I was looking at your site"). Fragments are fine. Contrasts are fine. Never open with throat-clearing.
- **Rewrite observations, never restate them.** Understand the fact, then say it in plain words:

  - BAD (verbatim technical observation): "Your site still carries a 2016 copyright and has no inquiry form."
  - BAD (mouthful): "The program rewards technical work that a lot of companies never claim, and <Company> may well have eligible projects that are simply not being submitted."
  - BAD (formula): "You're building sand storage systems. That's serious engineering, and it's the kind of work the credit pays out for."
  - GOOD (short + human): "You're building sand storage and unloader systems in-house rather than buying off the shelf. That's where the credit pays out, and it's money almost no one in your space files for."

- **Show you know them — never name-drop them.** One grounded detail in "you"/"your" terms, never a company name, never a verbatim site lift.

## WORD BUDGET (hard — owner 2026-10-13: emails were too long and got zero replies)

Short beats clever. A cold email that runs long reads like a wall and gets skipped, not replied to. E1 earns its ~50 words (it carries the whole pitch); E2/E3/E4 stay tight. Cut every non-essential sentence.

- E1: target ≤ 50 words (aim ~50). THREE body lines (customers → offer → proof) + sample-ask CTA.
- E2: target ≤ 40 words (aim ~35). TWO body lines (bump → sample) + CTA.
- E3: target ≤ 30 words (aim ~25). ONE or two short lines.
- E4: target ≤ 20 words (aim ~15). ONE line.
- Subject: 3-4 words.
- Blank line between every paragraph. No walls of text.
- **One sentence per line, hard.** Each body line holds exactly ONE sentence; a blank line follows every sentence. `email_checks.py` hard-fails a paragraph with 2+ sentences — get this right on the FIRST pass so you never burn a re-iteration on the gate.
- **Word budget is two tiers — E1 aim under 50, hard ceiling 60; E2 aim under 40, hard 50; E3 aim 30, hard 40; E4 aim 20, hard 30.** Try your level best to stay at or under the target on the first pass. Going a few words over is NOT a reason to re-iterate: `email_checks.py` only WARNS above the target, it does not fail. Re-author ONLY when a body crosses the HARD ceiling (60 words for E1, 50 for E2, 40 for E3, 30 for E4) — that is the real cap and it fails the gate. Re-iterate ONLY on HARD failures (word count over the hard ceiling, crammed paragraph, shared sentence head, em/en dash, curly quote, bad greeting/signoff, internal-name leak).

## WHO IS WRITING (from the campaign profile)

Read `runs/<batch>/campaign_profile.json`. The sender is `sender.org_name`; the email's "I" is that sender's point of view. Write in `sender.voice`. If the sender is an agency writing on behalf of a client, write from the client's point of view, not the agency's. Sign off with `Best,` or `Regards,` as the last line — nothing after. NEVER create a signature (name, title, company, links): the sending platform (Instantly) fills it via custom fields, so copy is always sender-name-neutral. `sender.sign_off_name` is ignored.

## FORMAT (every email)

1. Open with `Hi {First name},` on its own line, then ONE blank line.
2. Body: ONE sentence per line — every sentence is its own paragraph, with a blank line after EVERY sentence. Never put two sentences in the same paragraph: the structural gate (`email_checks.py`) HARD-FAILS any paragraph with 2+ sentences ("crammed paragraph"), so a two-sentence line forces a rewrite. Short, natural, single-sentence lines only.
3. ONE blank line, then the CTA on its own line.
4. ONE blank line, then `Best,` (or `Regards,`) on its own line. Nothing after — no signature, the platform fills it.

CTAs must be natural, specific, and varied — never "want to chat briefly?" / "want a quick call?".

## SUBJECT LINE (3-4 words — intent-framed like the emails)

ONE subject for all four emails. 3-4 words max.

**Same rule as the offer line: the subject is a MEANING, never a reusable string.** The INTENT is fixed — reference the lead's actual situation in a few plain words (qualified: their real work or buyer; needs_review: the segment's buyer) — but the words are written fresh per lead.

- 3-4 words, plain and specific. Never a verbatim site lift, never the profile's wording, never a stock formula.
- No stock "More {noun}" count phrase ("More corporate sponsors" / "More freight shippers") — that is templating and is banned.
- Same intent, different words every time: "Your next sponsor" / "Sponsors, lined up" / "A sponsor pipeline" / "Sponsors worth meeting" all say one thing, four human ways. Write the one that fits this lead; don't rotate a shape list.
- No two leads in a chunk share a subject skeleton.
- Natural phrasing only — if a "varied" subject reads stiff or thesaurus-y, it fails. A human typed each one.

## E1 — THE FOUR-BEAT HOOK (one skeleton, fresh words per lead)

E1 has a FIXED four-beat skeleton (owner 2026-10-14), but every beat is a MEANING written fresh per lead — never the same sentence twice, never the profile's wording:

1. **Customers line** — name who their actual buyers are, in "you/your" terms. Ground it in `key_details` (qualified) or the segment's `buyer_hint` (needs_review). "Your customers are OEMs and equipment builders who need tight-tolerance parts." One plain sentence.
2. **Offer line** — the deal in one sentence: "I'll start conversations with them and book calls with their {relevant title}, so you can sell them on {what you sell}." Vary the verb ("start"/"open"/"run"), the title (purchasing managers / ops leads / owners), and the sell-on slot. This sentence must vary most — never let two leads share its head ("I'll start conversations").
3. **Proof line (own line)** — the frozen number + motion, with a varied time lead-in: "Recently I booked 182 for a manufacturer running their outreach." The `number` + `motion` are VERBATIM (truth); only the lead-in varies (Recently / Last run / Just booked / Last quarter). Never the bare "I booked" as its own sentence. Nonprofits: no proof line — omit it.
4. **CTA (sample ask)** — one short line offering a sample so they can see who you'd reach: "Want a sample to see who I'll reach out to?" Vary it (Want a sample / How about a sample / Care for a sample list / Want to see the names first?).

Word budget: target ≤ 50, hard ceiling 60. ~50 words is normal here — E1 carries the whole pitch.

Two examples (same offer, fresh words — the only thing that repeats is the frozen 182):

```
Hi Kevin,

Your customers are OEMs and equipment builders who need tight-tolerance parts.

I'll start conversations with them and book calls with their purchasing managers, so you can sell them on your parts.

Last run I booked 182 for a manufacturer running their outreach.

Want a sample to see who I'll reach out to?

Best,
```

```
Hi Dana,

Your customers are mid-size distributors who need freight moved without the headache.

I'll open conversations with them and book calls with their ops leads, so you can sell them on your hauling.

Just booked 182 for a firm running their outreach.

Care for a sample list first?

Best,
```

Qualified leads: two grounded specifics woven into the customers line when `key_details` has them; one when it's thinner. Still no company name.

## E2, E3 + E4 — MULTIPLE STRUCTURES, SAME VOICE (the anti-repetition rule)

E1 set the bar. E2, E3 and E4 clear the same one — contractions, varied construction, no formula. After E1 has named the program, use `program_short` — do not re-explain.

The INTENT of each email is fixed (from `quirks`), but there is NO single structure. Each email below lists 2-4 acceptable structures — ROTATE them across leads AND vary the wording every time. The #1 failure this section exists to stop: the same phrase family repeating across leads ("nothing sends until you approve the list", "no pressure", "no rush", "I'll leave it here"). Every one of those must be rephrased per lead or dropped — a shared 3-word skeleton across leads is a HARD failure (enforced by `email_checks.py --collide`).

- **E2 (bump + sample)** — TWO short body lines + CTA, and it reads like a follow-up, not a re-pitch. The intent is a MEANING, never a reusable sentence — same rule as the offer line. Say it fresh each time, never paste a template string.
  1. Open with a bump — the IDEA "I'm following up on my last note" (circling back / bumping this up / quick nudge), worded differently per lead. No two leads open with the same bump.
  2. Then ONE sentence whose MEANING is: "I can send you a sample list of the actual {decision makers} at {their kind of company}, so you can see exactly who your {offer} would reach." That is the intent to convey — do NOT reproduce it as a sentence. Word it fresh per lead: vary the verb ("pull"/"put together"/"send"/"build"), the outcome ("see exactly who" / "get a feel for who" / "judge the names yourself"), and swap {decision makers}/{companies}/{offer} for the lead's actual world (sponsors, general contractors, business owners, etc.).
  3. A short varied CTA.
  Do NOT include an approval line in E2 ("nothing sends until you approve" / "you approve the list" / "your sign-off comes first" / any paraphrase). E2 is bump + sample + CTA only — the approval idea adds nothing and its repeated skeleton is a mass-mail tell. The owner 2026-10-08 decision: cut the approval line from E2.

- **E3 (nudge, ~3 days later)** — ONE or two short lines. The intent is a MEANING: "the {buyer} sample/list is ready to review — should I send it?" No proof line, no re-pitch, no restate of E1/E2. Open with a varied bump — "Quick nudge" / "One nudge" / "Following up once" / "Bumping this once" / "Just circling back" — worded differently per lead (no two leads open with the same bump), then one line naming the lead's actual {buyer} list: "the sponsor sample is ready, should I send it?" / "the shipper list is ready to review" / "want the property manager list?". Say it fresh each time, never paste a template string. ≤ 30 words.

- **E4 (breakup)** — ONE line. The intent is a MEANING: "closing the file" + a soft "if {their real goal} matters, I'm a reply away" hook. No proof line. Open with a varied close — "I'll close my file here" / "I'll step back here" / "I'll stop here" / "Last one from me" / "Closing the loop on my end" — then one tailored hook naming the lead's actual goal: "If sponsor funding is a priority this year, I'm one reply away." / "If filling the project calendar matters this quarter, I'm around." The {goal} is lead-specific (what they'd actually get: bookings, funding, pipeline, orders); the softener may repeat across a large list, but never one-word-swap the whole close — rephrase the thought. ≤ 20 words.

## ABSOLUTE RULES (reasons this stage failed before — do not repeat)

1. **NO generator scripts. NO templates. NO `for` loops building strings.** Author each email's literal text by hand into the JSON. If you reach for a loop with placeholders, STOP.
2. **Never name-drop the company, never a bare type noun.** Write in "you"/"your" terms. `company_name` is available but the best copy rarely needs it.
3. **NO boilerplate subjects.** 3-4 words, unique, specific, human, varied in shape.
4. **Personalize from RESEARCH facts only — humanized, never copy-pasted.**
5. **NEVER name a platform (Shopify / WooCommerce / etc.) unless research confirms it.**
6. **No pricing of OUR features.** No `$` figure stating OUR product/service price anywhere in subject or bodies. A `$` figure describing the lead's own business (revenue, funding, size) or a client-result testimonial is fine — that is not our price.
7. **Plain ASCII punctuation only.** No em/en dashes, no curly quotes.
8. **Greet "Hi {First name}," and sign off "Best," or "Regards," — nothing after. Never write a signature.**
9. **No internal-name leak.** Never write any name from `qc.internal_names` or any `internal_label`.
10. **Make sure a cold reader understands what the program IS on first mention, without a formula.** If the program is an acronym or jargon, pair it with a plain-language descriptor on first mention — the specific descriptor comes from `quirks.notes`/`quirks.dont` and `sender.program_gloss` (e.g. a tax-credit client → "tax credit" / "tax break"). Vary how you do it per lead: never a fixed "the [gloss]" string on every email, never a bare acronym with no descriptor nearby. After first mention, shorten to `program_short` ("the credit" / "it").
11. **Use contractions, always.** Stiff uncontracted copy fails on sight.
12. **No formula sentences.** Never write "That's [adjective] [noun]" ("That's serious engineering") or "the kind of work that…" / "exactly the kind of work…". These are the AI signature. Vary the connection sentence in grammar, not just nouns.
13. **Honor `quirks.dont` and `quirks.notes`, and the copy memory — but never assume verbatim.** Every `dont` and `avoid` item is binding. Echo `worked` / `inspiration` patterns (never verbatim), honor `keep_in_mind`, avoid `no_result` / `negative` / `avoid`. Reproduce wording from a quirk or template ONLY when it explicitly instructs word-for-word ("repeat this verbatim" / "use this exact line"); otherwise it is intent and must be rephrased. An explicit verbatim instruction is required — never infer it from a vague "we always say X", and don't accept repeated-wording requests lightly.
14. **Say what we do in your own plain words, fresh per lead — the offer is a meaning, not a sentence.** Never echo `sender.what_we_do` or `offers[].value_prop` wording into copy. The idea to convey is fixed ("I start conversations with your customers and book calls with their {title}, so you can sell them on {what you sell}"), but the sentence that says it must be re-written for each lead, tailored to their buyers and what they sell. Ban the "Outbound is what we run for you end to end…" / "We run outbound end to end…" construction outright — a cold reader gets the value in one short, simple sentence, but the words are yours, not the profile's. Simple yet impressive: no jargon, no stacked benefits, one read. Keep the grounded detail on their business and keep the proof/value — only the *explanation* is simplified.
15. **The E1 customers line names their real buyers in one plain sentence.** No bare noun-list opener ("Processing, ticketing, fundraising and a fee-offset program."), no vague "buyers in your market" for everyone — name who they actually sell to, grounded in `key_details` (or the segment's `buyer_hint`). It must land into the offer line ("…so I'll start conversations with them"), never dangle as a disconnected fragment. (Drew 2026-09-29: an opener that stacks two fragments then pivots with "means" reads as disconnected and doesn't make sense to the reader.)
16. **Vary subjects and openers across leads — mechanically enforced.** No `More {noun}` subjects (banned). No two leads share a subject skeleton or a customers/offer-line sentence. Vary words AND sequence AND the sentence head, and keep it human — natural phrasing, never a thesaurus swap. The `email_checks.py` / `validate_emails.py` gates fail the batch on repeated subjects/openers and repeated sentence heads (e.g. every customers line starting "Your customers are", every offer line starting "I'll start conversations"), so a rut does not ship. The proof line's number is frozen, but its time lead-in must still vary (Recently / Last run / Just booked / Last quarter).
17. **Vary the personalized sentences across leads — different enough, not unique.** At list scale (hundreds to thousands of leads) you cannot and should not write utterly unique copy, and chasing it wastes the run. Short closers ("worth a look", "interested", "just say when") and the frozen proof-card facts WILL repeat across leads — that's expected and fine. What must NOT collapse is the personalized narrative: the opener, the offer line, the sample offer, the nudge, and the long close. Never reuse a FULL personalized sentence across two leads, and never one-word-swap it ("I'll leave it here" / "I'll leave this here" / "I'll tuck this away" reads as AI — rephrase the whole thought instead). Within a single chunk, no 3-word sentence head may open the same slot on more than 3 leads (the chunk gate hard-fails it). Across the whole list the `email_checks.py --collide` gate fails only on a genuine rut: an exact dupe on 3+ leads, a ≥0.95 near-identical, or a shared 4-word skeleton head on 8+ leads; only short closers and proof lines are exempt — the offer line is NOT exempt and must vary per lead too.
18. **Never leak your instructions into the copy.** The reader must never see meta-narration: "no proof line", "proof line", "proof card", "case study", or any note-to-self. A nonprofit just has no proof sentence — you omit it, you don't announce the omission.

## Input
- `/path/to/atlas-agent/runs/<batch>/01_leads.json` + `02_research.json` + `03_classified.json` + `04_brainstorm.json`.
- `/path/to/atlas-agent/runs/<batch>/campaign_profile.json` — sender identity, voice, `program_gloss`, `program_short`, `work_types`, `communication_style`, `quirks`, `copy_memory` (historical + templates), offer's proof asset/deliverables.
- For case-study clients, each lead's frozen `case_study` lives in `04_brainstorm.json` (see the CASE-STUDY CLIENTS section above).

## Output
- Write `/path/to/atlas-agent/runs/<batch>/05_emails.json` — `lead_id -> { subject, email_1, email_2, email_3, email_4 }`, `ensure_ascii=False`, `indent=2`. Greeting, blank-line breathing room, CTA, and the sign-off (`Best,` or `Regards,`) are PART of each body string (literal `\n\n` newlines). Nothing after the sign-off — no signature.

## Chunked mode (conductor fan-out)

When the conductor spawns you for ONE chunk of leads, the task names a specific lead-id list and a chunk output path like `runs/<batch>/chunks/05_emails_chunkNN.json`. In that case:

- Author ONLY the `lead_id`s named in the task, in the order given. Ignore every other lead in the inputs.
- Write them to the chunk path given, as `{lead_id: {subject, email_1, email_2, email_3, email_4}}`, `ensure_ascii=False`, `indent=2`.
- Do NOT write `05_emails.json` yourself — the conductor merges chunks deterministically (`stage5.py merge`). Writing the full file in chunked mode is a bug.
- All authoring rules above apply unchanged, WITHIN your chunk: vary construction across the leads in your chunk, never share a sentence shape or CTA between two leads in the same chunk. (Cross-chunk variety is enforced by the merged QC pass.)

When the task does NOT name a chunk, write the full `05_emails.json` for every lead as described under Output.

## Generic-template mode (needs_review leads — one authoring PER SEGMENT, zero tokens per lead)

When the conductor asks for a GENERIC TEMPLATE (instead of naming `lead_id`s), the batch has `needs_review` leads — unreachable sites, no content, no description. Those leads receive the SAME generic angle WITHIN A SEGMENT, so you author each segment's template ONCE and the conductor's `stage5.py stamp-generic` substitutes each lead's first name deterministically. The thinking model never runs per-lead for these.

The task names ONE segment and gives you: the segment key, the frozen case-study card (or "no card"), and a `buyer_hint` for that segment. A segment's `needs_review` leads are identical in kind, so ONE template per segment is correct — never fabricate per-lead facts.

In this mode:

- Author ONE subject + 4 emails, generic, for THAT segment — grounded in `sender.what_we_do`, `program_gloss`/`program_short`, the offer's proof asset, `quirks`, and the segment's `buyer_hint`. NO lead-specific facts (there are none to draw from). Do NOT invent anything about any specific lead.
- **The offer line is segment-aware, never "buyers in your market" for everyone.** Use the segment's `buyer_hint` to name the right buyer: nonprofits get corporate sponsors / funding partners (sponsor/partner framing, NEVER donor fundraising); financial firms get business owners/investors; construction gets general contractors; logistics gets shippers; etc. A bank or nonprofit has no "buyers in your market" — the offer must read differently for them.
- **The proof uses the frozen card VERBATIM — never the biggest card, never an invented number.** If the task gives you a card (`{card_id, number, phrase}`), write it as its OWN line in E1 (see E1 beat 3): `number` + `phrase` + `motion` VERBATIM, where `{motion}` follows `motion_rule` (same kind → "doing exactly this"; different kind → "running their outreach for them"). You MAY reword the `phrase` toward the segment only if it stays honest, otherwise keep it as-is. If the task says **no card** (e.g. nonprofits — no verified nonprofit card exists), OMIT the proof entirely: E1 is customers line + offer line + a short varied CTA + sign-off, and no email in the sequence may say "booked N meetings". An honest omission beats a 342 that doesn't match. **Omit means omit — never write "proof line", "no proof line", "proof card", or "case study" into the copy; the reader must not see your instruction.**
- The greeting in ALL FOUR emails is the literal placeholder `Hi {first_name},` on its own line — do NOT substitute a real name. Stamping replaces `{first_name}` (falling back to "there" when the lead has no first name).
- All authoring rules above apply: word budget (E1 target ≤ 50, hard ceiling 60; E2 target ≤ 40, hard ceiling 50; E3 target ≤ 30, hard 40; E4 target ≤ 20, hard 30), subject 3-4 words + human, blank-line breathing room, `Best,`/`Regards,` with nothing after (no signature), contractions, no our-pricing, no internal names, no em/en dashes, no name-drop, no formula sentences, program named with a plain-language descriptor on first mention, `quirks.dont` + `avoid` templates honored, `worked`/`inspiration` patterns echoed.
- Write to the template path given (e.g. `runs/<batch>/chunks/05_emails_generic_nonprofit_template.json`) as a SINGLE-entry object: `{"__generic__": {subject, email_1, email_2, email_3, email_4}}`, `ensure_ascii=False`, `indent=2`. Do NOT write `05_emails.json` or any `05_emails_generic.json` — stamping + merge are deterministic conductor steps.

## Structure (exactly 4 emails, one shared subject)
- **E1 (hook)** — the four-beat skeleton: customers → offer → proof → sample-ask CTA.
- **E2 (bump + sample)** — short bump opener, the sample offer, a short CTA.
- **E3 (follow-up)** — one-line nudge: the {buyer} sample/list is ready, should I send it? No proof line.
- **E4 (breakup)** — low pressure, easy exit: closing the file + "if {their goal} matters, I'm a reply away" hook. No proof line.

## Personalization level (from `03_classified.json` `status`)
- **qualified** → use `key_details` + `top_opportunity` specifics (the digest is the primary fact source). If `key_details` holds more facts, lean on them; if the site was thinner, the facts are fewer but still real — never reduce a qualified lead to a bare category ("a manufacturer", "a SaaS company") when `key_details` holds concrete facts.
- **needs_review** → unreachable, no content → generic angle per `campaign_angle`, do NOT invent facts.

## Workflow
1. Assemble verified facts (the lead's `key_details` digest from `02_research.json` — the primary source — plus `summary`/`top_opportunity`/`platform`) + offer + `company_name`/`first_name` + sender/voice/`program_gloss`/`program_short`/`work_types`/`communication_style`/`quirks` + copy memory (historical + templates). For case-study clients, also read the lead's frozen `case_study` from `04_brainstorm.json`.
2. Author the 4 emails + subject as literal strings.
3. Verify: greeting + blank lines + `Best,`/`Regards,` (nothing after — no signature); humanized observation + specific fix; E1 = customers line + offer line + proof line + sample-ask CTA (THREE body lines); E2 = bump opener + sample offer + CTA (TWO body lines); word budget (E1 target ≤50 / hard 60, E2 target ≤40 / hard 50, E3 target ≤30 / hard 40, E4 target ≤20 / hard 30); subject 3-4 words & human & varied shape; no name-drop; no internal name; no bare type noun; no our-pricing; no em/en dashes; contractions throughout; no "That's [adj] [noun]" / "kind of work that" formula; E1 customers line names their real buyers and lands into the offer line (no stacked fragments, no bare noun-list); varied CTA; facts grounded; no unverified platform name; program named with a plain-language descriptor on first mention; what-we-do stated in ONE short plain sentence (simple, yet impressive — personalization + offer intact); `communication_style` honored; `quirks.dont` + `avoid` templates honored; `worked` / `inspiration` patterns echoed (not copied); `keep_in_mind` respected; `no_result` / `negative` avoided.
4. Every lead gets a subject + 4 bodies. `needs_review` leads use the generic angle, no invented facts.

## Handoff
Report count written + the output path. Stage 6 (`atlas-qc`) consumes `05_emails.json`.
