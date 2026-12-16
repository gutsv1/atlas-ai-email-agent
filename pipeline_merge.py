#!/usr/bin/env python3
"""Shared fail-closed chunk-merge helpers for the sharded LLM stages (2/3/4/5/6).

Every sharded stage merges its chunk files into one ordered JSON object the same
way: load lead ids, fail on duplicates, sort chunk files by numeric suffix,
validate each entry (known id, not duplicated, required fields present, dict-typed),
then verify every lead is covered and write in canonical order. Consolidating that
loop here means a merge fix lands ONCE, not in three near-identical copies
(shard.py, stage5.py, stage6.py). No LLM judgment lives here.

`merge_chunks` is fail-closed: it exits 1 on any problem (the caller must not
continue on a partially-merged artifact).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def load_lead_ids(leads_path: Path) -> list[str]:
    """lead_id list, in order, from 01_leads.json."""
    leads = json.loads(leads_path.read_text(encoding="utf-8"))
    return [str(lead["lead_id"]) for lead in leads]


def load_classified_status(classified_path: Path) -> dict[str, str]:
    """lead_id -> status from 03_classified.json."""
    classified = json.loads(classified_path.read_text(encoding="utf-8"))
    return {str(k): v.get("status") for k, v in classified.items()}


def merge_chunks(
    lead_ids: list[str],
    chunk_files: list[Path],
    required_fields: tuple[str, ...],
    empty_is_missing: bool = False,
) -> dict[str, dict]:
    """Fail-closed merge of chunk files into an ordered {lead_id: entry} dict.

    - `chunk_files` must already be sorted in the caller's desired order (the
      caller owns its chunk-name regex + any generic-file inclusion).
    - `required_fields` are checked for PRESENCE by default (shard.py stages 2/3/4
      and stage6 use presence; e.g. website_content_chars == 0 is a valid value).
      Pass `empty_is_missing=True` for stage5, where an empty email body must fail.
    Exits 1 on any error (unknown/duplicate/missing lead, missing field, unparseable
    file); never returns a partial artifact.
    """
    expected = set(lead_ids)
    if len(expected) != len(lead_ids):
        print("error: 01_leads.json has duplicate lead_ids", file=sys.stderr)
        sys.exit(1)

    merged: dict[str, dict] = {}
    seen: dict[str, str] = {}
    errors: list[str] = []

    for cf in chunk_files:
        try:
            chunk = json.loads(cf.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"error: cannot read/parse {cf}: {e}", file=sys.stderr)
            sys.exit(1)
        if not isinstance(chunk, dict):
            errors.append(f"{cf.name}: top level is not an object")
            continue
        for k, entry in chunk.items():
            kid = str(k)
            if kid not in expected:
                errors.append(f"{cf.name}: unknown lead_id '{k}'")
                continue
            if kid in seen:
                errors.append(f"{cf.name}: lead_id '{k}' already in {seen[kid]}")
                continue
            if not isinstance(entry, dict):
                errors.append(f"{cf.name}: lead_id '{k}' entry is not an object")
                continue
            if empty_is_missing:
                missing = [f for f in required_fields if not entry.get(f)]
                label = "missing/empty"
            else:
                missing = [f for f in required_fields if f not in entry]
                label = "missing"
            if missing:
                errors.append(f"{cf.name}: lead_id '{k}' {label} {missing}")
                continue
            seen[kid] = cf.name
            merged[kid] = entry

    for lid in lead_ids:
        if lid not in merged:
            errors.append(f"lead_id '{lid}' missing from all chunks")

    if errors:
        print(f"merge FAILED ({len(errors)} problem(s)):", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)

    return {lid: merged[lid] for lid in lead_ids}


def write_ordered(ordered: dict, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8"
    )
