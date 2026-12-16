# Point Alpha — rollback anchor for the AM/drain channel split

`point-alpha` (git tag, commit `7fbe415`) is the engine state immediately
before the AM/drain channel split was built. Roll back to it in one step.

## What point-alpha is
- Engine at `14ba807` + the fork content-detector fix (catch `'a'`/`'x'`
  append/exclusive write modes — the stress-test gap, already live).
- NO channel-split infrastructure: no `deliveries.py`, `inbox.py`,
  `am_status.py`, `routing.json`, `skills/atlas-drain-worker.md`, or
  `skills/am-front-of-house.md`.

## Return to point-alpha (code)
```
cd /path/to/atlas-agent
git checkout point-alpha
```

## Return to point-alpha (runtime state — only if you also want to drop the split)
```
rm -rf /root/.agency/routing.json /root/.agency/deliveries /root/.agency/inbox
```
(These did not exist at point alpha. The runqueue ledger under `runs/*/state.json`
is NOT touched by the split and is not rolled back.)

## In-flight state at point-alpha (do not disturb)
Drew's Umbrella run was mid-flight: `Umbrella-w03` (running, stage 4),
`Umbrella-w04` (running, stage 1), `Umbrella-w05..w08` (queued). Full runqueue
snapshot: `/root/.agency/point-alpha-runqueue.txt`. The split was built AROUND
this run and did not alter its state.
