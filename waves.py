#!/usr/bin/env python3
"""The ONE canonical track for turning a whole-list CSV into wave batches.

Owner directive 2026-09-19: wave mechanics must be a single, clear, repeatable
path — never reinvented per run. This script IS that path.

Split a raw leads CSV into WAVE_SIZE-lead waves (default 200, the Northwind-proven
unit), submit each wave to runqueue (staged queued), and print the wave
manifest. The conductor then drains them FIFO (`runqueue.py next <am>`) and
assembles ONE combined CSV at the very end (exclusions in a separate sheet).

Usage:
    python3 waves.py submit <client_id> <am_id> <leads.csv> [--wave-size 200] [--label-prefix <x>]
    python3 waves.py combine <prefix> [--out <path>]

Labels are `<prefix>-wNN` (default prefix = client_id). The final combined CSV
is assembled by `combine` (a fail-closed concat of every wave's
07_enriched.csv) — this is the single canonical assembly step.
"""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
WAVE_SIZE = 200


def split_csv(src: Path, wave_size: int, out_dir: Path, prefix: str):
    with open(src, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        rows = list(reader)
    n = len(rows)
    n_waves = (n + wave_size - 1) // wave_size
    waves = []
    for i in range(n_waves):
        chunk = rows[i * wave_size:(i + 1) * wave_size]
        wpath = out_dir / f"{prefix}-w{i + 1:02d}.csv"
        with open(wpath, "w", newline="", encoding="utf-8") as wf:
            w = csv.DictWriter(wf, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(chunk)
        waves.append((wpath, len(chunk)))
    return waves


def combine_csv(prefix: str, out_path: Path) -> tuple[int, list[tuple[str, int]]]:
    """Assemble ONE combined CSV from per-wave 07_enriched.csv files (fail-closed).

    The single canonical path for the "assemble the combined CSV at the very
    end" step the conductor/worker own. Reads every `runs/<prefix>-wNN/` dir in
    numeric wave order, concatenates their `07_enriched.csv` bodies (header
    emitted once), and writes the combined CSV. Exits 1 on any missing wave CSV
    or a header mismatch — never emits a partial file.

    Returns (total_leads, [(wave_dir_name, lead_count), ...]).
    """
    wave_dirs = sorted(
        (REPO / "runs").glob(f"{prefix}-w*/"),
        key=lambda d: int(d.name.rsplit("-w", 1)[1]),
    )
    if not wave_dirs:
        print(f"error: no run dirs matching runs/{prefix}-w*/", file=sys.stderr)
        sys.exit(1)

    header: list[str] | None = None
    total = 0
    manifest: list[tuple[str, int]] = []
    with out_path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        for d in wave_dirs:
            csv_path = d / "07_enriched.csv"
            if not csv_path.exists():
                print(f"error: {d.name}/07_enriched.csv missing", file=sys.stderr)
                sys.exit(1)
            with csv_path.open(newline="", encoding="utf-8") as f:
                rows = list(csv.reader(f))
            if not rows:
                print(f"error: {d.name}/07_enriched.csv empty", file=sys.stderr)
                sys.exit(1)
            hdr, data = rows[0], rows[1:]
            if header is None:
                header = hdr
                writer.writerow(header)
            elif hdr != header:
                print(
                    f"error: {d.name} header differs from {wave_dirs[0].name}",
                    file=sys.stderr,
                )
                sys.exit(1)
            writer.writerows(data)
            total += len(data)
            manifest.append((d.name, len(data)))
    return total, manifest


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("submit", help="split a list into waves and submit each to runqueue")
    sp.add_argument("client_id")
    sp.add_argument("am_id")
    sp.add_argument("leads_csv")
    sp.add_argument("--wave-size", type=int, default=WAVE_SIZE)
    sp.add_argument("--label-prefix", default=None)

    cp = sub.add_parser(
        "combine",
        help="assemble ONE combined CSV from per-wave 07_enriched.csv files",
    )
    cp.add_argument("prefix", help="wave batch-label prefix (e.g. agency-global)")
    cp.add_argument("--out", default=None,
                    help="output path (default: runs/<prefix>-combined-07_enriched.csv)")

    args = ap.parse_args()

    if args.cmd == "combine":
        prefix = args.prefix
        out_path = Path(args.out) if args.out else (REPO / "runs" / f"{prefix}-combined-07_enriched.csv")
        total, manifest = combine_csv(prefix, out_path)
        print(json.dumps(
            {"combined": str(out_path), "leads": total,
             "waves": len(manifest), "manifest": manifest},
            ensure_ascii=False, indent=2,
        ))
        return 0

    src = Path(args.leads_csv).expanduser().resolve()
    if not src.exists():
        print(f"error: {src} not found", file=sys.stderr)
        return 1

    prefix = args.label_prefix or args.client_id
    out_dir = REPO / "runs" / ".waves"
    out_dir.mkdir(parents=True, exist_ok=True)
    waves = split_csv(src, args.wave_size, out_dir, prefix)

    print(f"{src.name}: {sum(w[1] for w in waves)} rows -> {len(waves)} waves "
          f"({args.wave_size}/wave)", file=sys.stderr)

    for wpath, cnt in waves:
        label = wpath.stem
        r = subprocess.run(
            [sys.executable, str(REPO / "runqueue.py"), "submit",
             args.client_id, str(wpath), args.am_id, label],
            capture_output=True, text=True, cwd=str(REPO),
        )
        ok = "submitted batch" in r.stdout
        print(f"{'OK ' if ok else 'ERR'} {label} ({cnt} leads): "
              f"{r.stdout.strip()} {r.stderr.strip()}")
        if not ok:
            return 1
    print(f"waves staged. Drain with: python3 drain.py plan {args.am_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
