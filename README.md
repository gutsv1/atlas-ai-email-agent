# Atlas: AI cold email personalization engine

Atlas takes a raw lead list and a short client profile, researches every lead's website, and writes a personalised 4-email cold sequence for each lead. It fact-checks every claim against the research before anything ships. The rule it is built around: **every email should read like a human typed it in 30 seconds, using facts about that lead, never a template.**

Built and run by Usman for a US outbound agency, where one engine serves about 100 client accounts a month. The only thing that changes per client is a JSON profile.

> This is a cleaned copy for demonstration. All clients, people, leads and IDs in this repo are fictional placeholders.

![7-stage pipeline](docs/images/pipeline.png)

## What it does

| Input | Output |
|---|---|
| `leads.csv` (any Apollo or ZoomInfo style export) | `07_enriched.csv`: original columns + research notes + subject + 4 emails per lead |
| `profiles/<client>.json` (who sends, what they offer, who they sell to, tone rules) | A review-ready Google Sheet, with excluded leads and reasons on their own tab |

Each lead gets one subject line and 4 emails:

- **E1 (hook):** a fact from their site, why the offer fits, a low-friction next step. 55 words max.
- **E2 (proof):** observation, proof, call to action.
- **E3 (follow-up):** a new angle, no restating.
- **E4 (breakup):** short, easy exit.

## How it works

```mermaid
flowchart LR
  A[leads.csv + client profile] --> B[1 Ingest]
  B --> C[2 Research<br/>headless browser reads each site]
  C --> D[3 Classify<br/>how much personalisation the facts support]
  D --> E[4 Brainstorm<br/>angle + offer per lead]
  E --> F[5 Write<br/>parallel LLM sub-agents, 10-lead chunks]
  F --> G[6 QC<br/>fact-check + hard copy rules]
  G --> H[7 Export<br/>CSV + Google Sheet]
  G -- fails --> F
```

- **Grounded, not invented.** The research stage saves what each site actually says. QC fails any email that claims more than the evidence shows. Thin sites get honest, broader copy instead of made-up specifics.
- **Fail closed.** `email_checks.py` runs on every 10-lead chunk the moment it lands (greeting and sign-off, one idea per paragraph, no em dashes, subject shape, word caps, internal-name leaks). A bad chunk is rewritten before it can reach delivery. `validate_emails.py` runs the same checks again on the final CSV, plus cross-lead checks that catch template collapse (the same opener on too many leads).
- **Built for big lists.** Lists are split into 200-lead waves (`waves.py`), tracked by a run queue that resumes from files on disk after any interruption (`runqueue.py`), with a shared browser pool so several lists can run at once (`browser_semaphore.py`).
- **One engine, many clients.** Client substance lives in `profiles/`, industry vocabulary in `knowledge/`, and the engine in `skills/`. A new client never changes the engine.
- **Account managers drive it from Slack.** Each AM has their own channel and asks in plain English: "Build a 10-lead sample for Demo SaaS Co", "Rewrite lead 3's first email, it feels stiff". See `docs/am-how-to-use.md`.

## Results (from the live agency deployment)

![Results](docs/images/results.png)

- A campaign written entirely by the agent got a **3% reply rate and 10 opportunities**, with no human writing.
- In one qualification run, **87 of 100 leads** qualified and 261 emails passed QC.
- About **18 seconds per lead** end to end. 5 lists run at once with zero errors in load tests (`docs/llm-concurrency-benchmark.md`).

## Try it in 30 seconds (offline, no API keys)

Requires Python 3.10+. Nothing to install for the demo.

```bash
git clone https://github.com/gutsv1/atlas-ai-email-agent && cd atlas-ai-email-agent
./demo.sh
```

`demo.sh` replays a finished, fictional 4-lead run through the deterministic half of the pipeline: it shows what research found on each site, runs the stage 5 email gate, the cross-lead collision gate, the stage 7 export and the delivery validator, then prints a finished email. Expected end of output:

```
validate_emails: 4 leads, 0 rows with hard failures, 0 hard failure(s), 0 warning(s)

Subject: Multi-site dental groups

Hi Dana,

Saw you just launched scheduling for multi-site dental groups.

Your case studies are all single clinics, so that buyer may not know you yet.
...
```

Every stage's artifact is in `runs/demo-sample/` (`00_raw.csv` through `07_enriched.csv`), so you can see exactly what each stage hands to the next. Note how lead 2 has a thin website: it is scored for broad copy and its emails make no specific claims.

Other things you can run:

```bash
python3 resolve_client.py "Demo SaaS"   # client lookup used at intake -> demo-saas
python3 am_status.py                    # AM roster and run status as JSON
```

## Tests: the failures it is built to stop

`tests/test_email_checks.py` breaks a clean, fictional sequence one way at a time (formulaic subject, missing sign-off, crammed paragraph, em dash, internal name leak, over the word cap, the same opener across a batch) and checks that the gate rejects each one. No API key is needed.

```bash
pip install pytest
pytest -q
```

The gate is mechanical and has a clear limit: a made-up fact that is well formatted passes it. One test states this on purpose. Catching that is the job of the LLM fact-check in stage 6, which these tests do not cover.

## Running it for real

1. `pip install -r requirements.txt && python -m playwright install chromium`
2. Write a client profile in `profiles/` (schema: `campaign_profile.example.json`).
3. Load the skills in `skills/` into an agent runtime that supports skills and sub-agents, and give it a leads CSV: "run the full list for demo-saas". The conductor skill drives stages 1 to 7 and calls the Python tools above at each step.
4. Research alone can be run directly: `python3 fetch.py --input runs/<batch>/01_leads.json --output runs/<batch>/02_fetch.json`.
5. Optional Google Sheet delivery: put a service-account key at `~/.atlas/gdrive-key.json` (or set `ATLAS_HOME`).

## Stack

Python, LLM sub-agents (a fast chat model plus a thinking model for the writing stage), Playwright and Chromium for site research, Google Sheets (gspread) for delivery, Slack as the front end.

## Repo map

| Path | What it is |
|---|---|
| `skills/` | The 8 agent skills: conductor, the 7 stages, the AM front desk |
| `fetch.py` | The only fetcher: headless browser, Cloudflare challenge wait, platform detection |
| `stage5.py`, `stage6.py` | Fan-out orchestration for the write and QC stages |
| `email_checks.py`, `validate_emails.py`, `pipeline_lint.py` | Fail-closed gates |
| `runqueue.py`, `waves.py`, `drain.py` | Run queue, waves and scheduler |
| `export.py`, `gdrive_publish.py` | Stage 7 CSV and Google Sheet delivery |
| `profiles/`, `campaign_profile.example.json` | Per-client config and the annotated schema |
| `docs/` | Design notes, benchmarks, bugs fixed and how they were made impossible |

## Contact

Usman, cold email and outbound systems. Reach me on Upwork.
