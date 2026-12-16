"""Cross-process semaphore that bounds total concurrent Chromium page fetches.

Why: each pipeline run's Stage 2 calls fetch.py with its own
Chromium fallback pool. When N AM lists hit Stage 2 simultaneously, the Chromium
burst is the real multi-list concurrency risk on a 16 GiB container. Since the
shared-browser rewrite (2026-09-16), each process launches ONE browser and fans
out N concurrent tabs, so a slot now bounds ONE PAGE FETCH (tab) rather than a
whole browser launch.

This module serializes *actual page fetches* across every fetch.py
process on the box using fcntl.flock on a fixed set of slot files. It bounds peak
concurrent Chromium pages to ATLAS_BROWSER_SLOTS (default 16) regardless of how
many lists are running. A single list still gets the full pool (no contention);
multiple lists share it fairly and block instead of thrashing. Peak Chromium RAM
is therefore ~DEFAULT_SLOTS tabs (~2-2.5 GiB) no matter how many lists run.

Usage (inside a worker):

    from browser_semaphore import browser_slot
    with browser_slot():
        fetch_one_page_in_a_shared_browser()

The slot is held only for the duration of ONE page fetch, not the whole list,
so throughput stays near-solo when only one list is running.
"""

from __future__ import annotations

import fcntl
import os
import random
import time
from contextlib import contextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parent
LOCK_DIR = REPO / "runs" / ".browser_locks"

DEFAULT_SLOTS = 16  # ~16 concurrent tabs (~2-2.5 GiB) on 8 cores / 16 GiB


def _slots() -> int:
    raw = os.environ.get("ATLAS_BROWSER_SLOTS", str(DEFAULT_SLOTS))
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_SLOTS


def _slot_handles():
    d = LOCK_DIR
    d.mkdir(parents=True, exist_ok=True)
    return [open(d / f"slot-{i}.lock", "w") for i in range(_slots())]


def acquire(timeout: float = 900.0) -> object:
    """Block until a browser slot is free, then return an open handle holding it."""
    handles = _slot_handles()
    deadline = time.monotonic() + timeout
    while True:
        for fh in handles:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fh
            except (BlockingIOError, OSError):
                continue
        if time.monotonic() > deadline:
            for fh in handles:
                fh.close()
            raise TimeoutError(
                f"browser semaphore: no free slot after {timeout:.0f}s "
                f"({_slots()} slots, {len(handles)} handles)"
            )
        time.sleep(0.15 + random.random() * 0.35)


def release(fh) -> None:
    try:
        fcntl.flock(fh, fcntl.LOCK_UN)
    finally:
        fh.close()


@contextmanager
def browser_slot(timeout: float = 900.0):
    fh = acquire(timeout)
    try:
        yield
    finally:
        release(fh)
