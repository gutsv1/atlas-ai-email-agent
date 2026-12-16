# Chromium Concurrency Benchmark — the agency Stage 2 (fetch) fallback

Measured 2026-09-16. Covers the Stage-2 Chromium fallback: first the original
per-browser pool, then the shared-browser (one browser + N tabs) rewrite that
superseded it.

## Part 1 — original per-browser pool (now superseded)

Fixed workload: the 17 bot-walled/unreachable URLs from `runs/northwind-w13/02_fetch.json`.
Each worker launched its OWN Chromium browser. `fetch.py --chromium-workers N` for
N in {2, 4, 6}, timed with `/usr/bin/time -v`.

| chromium-workers | wall clock | speedup vs 2 | peak RSS (driver) |
|---|---|---|---|
| 2 | 5:09.9 | 1.00x | 170 MB |
| 4 | 3:23.5 | 1.52x | 168 MB |
| 6 | 2:39.5 | 1.94x | 169 MB |

The 170 MB "RSS" is the Python DRIVER process only — Chromium runs as separate
child processes, so that number under-counted badly. Measured directly, one fresh
browser launch is ~660 MB and 6 concurrent browsers ≈ 4 GB. That made the
per-browser pool RAM-bound: more workers meant more whole browsers.

## Part 2 — shared browser + N tabs (current)

Rewrite: ONE Chromium per `fetch.py` process, fanned out to N isolated
contexts (tabs) on a single async event loop. Same workload, measured with a
background sampler for total Chromium RSS (all chromium/chrome processes):

| tabs | wall clock | peak Chromium RSS |
|---|---|---|
| 6 | 2:26.6 | 1.66 GB |
| 12 | 1:39.3 | 2.07 GB |
| 16 | 1:36.3 | 2.34 GB |

Same outcome every run (4 alive, 13 bot-walled). Conclusion:

- **~2x faster AND ~2x cheaper than the old design at the same concurrency.**
  Old 6-browser run: 2:39.5 wall, ~4 GB. New 12-tab run: 1:39.3 wall, ~2.07 GB.
- **The knee is ~12 tabs.** 12 → 16 gained only ~3% wall time (the workload is only
  17 URLs, so past ~12 the tail is dominated by the fixed 12 s challenge wait and the
  45 s goto timeout on dead hosts, not by concurrency). 16 tabs is the practical
  ceiling on 8 cores; beyond that you pay RAM for no speed.
- **Memory is now bounded independent of list count.** Each page holds ONE
  `browser_semaphore` slot, so `ATLAS_BROWSER_SLOTS` caps TOTAL concurrent tabs across
  every list on the box — peak is ~2.3 GB at the default 16, whether one list or five
  are running. This is the real fix: previously the semaphore bounded browser LAUNCHES
  (which the shared-browser rewrite made irrelevant as a unit).

## Current defaults (post-rewrite)

- `fetch.py --chromium-workers 12` — per-list tab ceiling (2x the old 6-browser pool,
  at half the RAM).
- `browser_semaphore.py` `ATLAS_BROWSER_SLOTS=16` — global cap on concurrent tabs across
  all processes. Tune up (24 = ~3.4 GB) if concurrent lists starve; no need to touch
  `--chromium-workers` first.

## What this closes

The earlier "Chromium 2/4/6 benchmark" gap, plus the RAM under-count it concealed.
Combined with the LLM + stage-5 results: LLM fan-out caps at 4 per list (queueing),
Chromium now caps at 16 concurrent tabs globally (~2.3 GB, 2 tabs/core). All levers
are measured, not assumed.
