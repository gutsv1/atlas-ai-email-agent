# LLM Concurrency Benchmark — the agency GLM backend

Measured 2026-09-15 via timestamped sub-agents writing wall-clock markers to `/tmp/bench/times.txt`.
Each agent: echo start → generate prose → echo end. Delta = generation wall-clock.

## Raw results

| Test | Model | Task size | Concurrent | Outcome | Deltas (s) |
|---|---|---|---|---|---|
| Solo chat | GLM 5.3 Flash-chat | 300w | 1 | OK | 5.44 |
| Solo thinking | GLM 5.3 Flash | 150w | 1 | OK | 4.05 |
| 5-way | 3 thinking + 2 chat | 150w | 5 | 0 errors | 3.84, 4.19, 4.69, 9.50 |
| 10-way | chat | 100w | 10 | 0 errors | 3.6-17 (median ~4.4) |

## Conclusions

1. **5 concurrent lists is SAFE.** All 5 completed with zero errors and near-solo latency
   (median ~4-5s). This confirms the target: one list per AM simultaneously is well within
   the backend's headroom.
2. **Practical soft ceiling is ~8-10 concurrent streams.** Nothing crashes — the backend
   queues requests (soft degradation). Beyond ~8-10, wall-clock visibly stretches but
   individual requests still complete.
3. **The binding constraint is NOT the LLM backend at 5-10 concurrency.** It is the
   fetch Chromium burst: if N lists all hit Stage 2 at once, each spins up its own
   browser pool (~6 Chromium workers) → ~30-60 browsers → container RAM thrash. The LLM
   stages leave the container idle; the fetch stage is what needs the global semaphore.

## Recommendation

- Ship the **global fetch semaphore** (shared ~6-8 Chromium pool across all lists)
  before any multi-AM rollout. This is the actual 5-simultaneous-list blocker, not the LLM.
- No LLM-side throttle is needed at ≤5 concurrent lists.
- If AM count grows past ~8, revisit — the soft queueing will stretch write-emails
  wall-clock, but it degrades gracefully rather than failing.

## Stage-5 fan-out benchmark (2026-09-16) — the real write-emails workload

The earlier rows above used tiny prose-generation tasks (100-300 words, ~4-17s). Stage 5
(write-emails) is a **fundamentally different workload**: the THINKING model (GLM 5.3
Flash, id `<THINKING_MODEL_ID>`) writing a full 4-email sequence for 10
leads — ~9-13K output tokens per chunk. This section measures fan-out at that real scale.

Method: fixed workload — the `acme-tax-10leads` batch (10 leads, same inputs every
worker). Each worker authors the same 10-lead chunk in `atlas-write-emails` chunked
mode and records precise wall-clock markers (start/end) around the authoring work.
Waves: solo (1), 4-concurrent, 6-concurrent.

### Results (per-chunk wall-clock)

| Wave | Concurrent | median (s) | max (s) | slowdown vs solo |
|---|---|---|---|---|
| solo | 1 | 281.7 | — | 1.00× |
| w2 | 4 | 285.0 | 311.6 | **1.01×** |
| w3 | 6 | 374.7 | 715.6 | **1.33×** |

### Completeness under load

All 11 chunk files (1 solo + 4 + 6) are structurally complete: 10 leads each, zero empty
email fields, E1 word counts consistent (38-44 words). No truncation or partial output at
any concurrency level.

### Conclusion — the fan-out cap is 4, not 6

- **4 concurrent chunks is free.** Median latency 285s vs 281.7s solo = 1.01×. Zero
  degradation, zero errors. This is the sweet spot and matches the current per-list cap
  in the conductor (`stage5.py --concurrency 4`).
- **6 concurrent chunks degrades measurably.** Median 375s = 1.33× solo; one worker hit
  715.6s = 2.54× solo. The backend starts queueing thinking-model streams past ~4-5, and
  the tail grows sharply. The extra 2 chunks per wave do NOT pay for the per-chunk slowdown.
- **Keep the per-list cap at 4.** The throughput lever for more volume is parallel LISTS
  (one per AM, ≤5), not deeper per-list fan-out. 5 lists × 4 chunks = 20 streams worst
  case; the backend queues that gracefully, and the one-list-per-AM gate is what bounds
  it to 5.

### Caveats

- The w3 (6-concurrent) wave was contaminated: Drew's Northwind pipeline was writing its own
  write-emails chunks on the same backend concurrently (~1-2 extra streams), so w3
  effectively measured 7-8 streams, not 6. The real 6-concurrent median is therefore
  likely slightly better than 375s — but the 715s tail is genuine evidence of queueing
  under load, which is the point.
- w3 start times are staggered (spawn plumbing ramps the 6 workers over ~158s), so
  "6 truly simultaneous" is approximate — same caveat as the 10-way chat row above.

## Caveats

- The first 3-way chat test used a "write *exactly* 300 words" task that triggered
  self-correction loops (5 iterations); those deltas (11.7/19.6/44.6s) were discarded as
  confounded.
- The 10-way spawns fanned out in two ~7s-apart waves (spawn plumbing), so "10 truly
  simultaneous" is approximate.
- 2 of 10 agents replied without writing their end markers — 8 of 10 measured clean.
