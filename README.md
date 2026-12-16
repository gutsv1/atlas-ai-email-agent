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

## Try it with the sample data

Requires Python 3.10+.

```bash
# 1. Run the delivery gate on the fictional sample output
python3 validate_emails.py runs/demo-sample/07_enriched.csv --profile runs/demo-sample/campaign_profile.json
# validate_emails: 4 leads, 0 rows with hard failures, 0 hard failure(s), 3 warning(s)

# 2. Resolve a client name the way intake does
python3 resolve_client.py "Demo SaaS"        # -> demo-saas

# 3. See the AM roster and run status
python3 am_status.py
```

Look at `runs/demo-sample/07_enriched.csv` for the shape of a finished run: the research note (`top_opportunity`) sits next to the email line it became.

The LLM stages (2 to 6) are written as agent skills in `skills/` and run on an agent runtime that supports skills and sub-agents. The deterministic parts (fetching, waves, queue, checks, export) are plain Python in this folder.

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
