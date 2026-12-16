#!/usr/bin/env python3
"""
Publish a CSV as a live, public-view Google Sheet.

Usage:
  python3 gdrive_publish.py <input.csv> [--title "Sheet title"] [--folder-id <id>] [--public] [--sheet <tab_name>]

Behavior:
  - Creates a new Google Sheet owned by the service account and writes the CSV into it.
  - Formats it so email content is fully visible: frozen + bold header, autofilter,
    autosized column widths (capped), wrap text on long-text columns, and a monospace
    style is NOT forced (keeps it readable).
  - --public: sets the sheet link-share to "anyone with the link can view".
  - Prints the sheet URL on success.

Key file: ~/.atlas/gdrive-key.json (service account). Never committed.
"""
import os
import argparse
import csv
import sys

import gspread
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

ATLAS_HOME = os.environ.get("ATLAS_HOME", os.path.expanduser("~/.atlas"))

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]
KEY_FILE = os.path.join(ATLAS_HOME, "gdrive-key.json")

# Columns whose content should always be fully legible via generous width + wrap.
LONG_TEXT_HINTS = ("email", "subject", "company", "description", "offer",
                   "angle", "opportunity", "notes", "reason", "website", "details", "summary")


def load_clients():
    creds = Credentials.from_service_account_file(KEY_FILE, scopes=SCOPES)
    gc = gspread.authorize(creds)
    drive = build("drive", "v3", credentials=creds, cache_discovery=False)
    return gc, drive


def autosize(value, cap=120):
    if value is None:
        return 12
    # width = max single-line length, capped
    longest = 0
    for line in str(value).split("\n"):
        longest = max(longest, len(line))
    return max(10, min(longest + 2, cap))


def col_widths(header, rows):
    widths = []
    for c, name in enumerate(header):
        w = autosize(name)
        for r in rows:
            w = max(w, autosize(r[c] if c < len(r) else ""))
        low = str(name).lower()
        if any(h in low for h in LONG_TEXT_HINTS):
            # long-text columns: generous but not absurd; wrap handles the rest
            w = max(w, 24)
            w = min(w, 80)
        widths.append(w)
    return widths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input_csv")
    ap.add_argument("--title", default=None)
    ap.add_argument("--folder-id", default=None)
    ap.add_argument("--spreadsheet-id", default=None,
                    help="write into an EXISTING spreadsheet as a new tab.")
    ap.add_argument("--drive-id", default=None,
                    help="Shared Drive id to create the file in (service-account mode: "
                         "the SA has 0 personal storage, so it creates files in a Shared "
                         "Drive where storage is not billed to it).")
    ap.add_argument("--public", action="store_true")
    ap.add_argument("--sheet", default=None,
                    help="tab name (default: derived from --title / filename)")
    ap.add_argument("--format", choices=["normal", "sample"], default="normal",
                    help="normal = plain sheet, default column widths, no wrap "
                         "(final results). sample = wide email/text columns + wrap "
                         "so a small review batch is fully readable.")
    args = ap.parse_args()

    rows = []
    with open(args.input_csv, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        for row in reader:
            rows.append(row)
    if not rows:
        print("ERROR: empty CSV", file=sys.stderr)
        sys.exit(1)
    header = rows[0]
    data = rows[1:]
    title = args.title or (args.input_csv.rsplit("/", 1)[-1].rsplit(".", 1)[0])
    tab = args.sheet or title[:90]

    gc, drive = load_clients()

    if args.spreadsheet_id:
        sh = gc.open_by_key(args.spreadsheet_id)
        existing = [w.title for w in sh.worksheets()]
        if tab in existing:
            sheet = sh.worksheet(tab)
            sheet.clear()
        else:
            sheet = sh.add_worksheet(tab, rows=1, cols=1)
    elif args.drive_id:
        # Create directly in a Shared Drive (SA personal storage is 0, so it cannot
        # create in its own root). Drive API files.create with the drive as parent.
        meta = {"name": title, "mimeType": "application/vnd.google-apps.spreadsheet",
                "parents": [args.drive_id]}
        f = drive.files().create(body=meta, supportsAllDrives=True,
                                 fields="id,name").execute()
        sh = gc.open_by_key(f["id"])
        sheet = sh.sheet1
    elif args.folder_id:
        # SA-owned folder (needs SA storage) — keep for completeness.
        sh = gc.create(title, folder_id=args.folder_id)
        sheet = sh.sheet1
    else:
        sh = gc.create(title)
        sheet = sh.sheet1

    # Write header + data in bounded chunks (gspread does not auto-chunk;
    # a 3k-row x 20-col enriched CSV can exceed the single-call payload limit).
    nrows = len(rows)
    ncols = len(header)
    sheet.resize(rows=nrows, cols=ncols)
    sheet.update([header], value_input_option="USER_ENTERED")
    CHUNK = 200  # rows per update call
    for start in range(0, len(data), CHUNK):
        batch = data[start:start + CHUNK]
        r1 = start + 2  # row 1 = header
        sheet.update(range_name=f"A{r1}:{gspread.utils.rowcol_to_a1(r1 + len(batch) - 1, ncols)}",
                     values=batch, value_input_option="USER_ENTERED")

    # Format: bold + frozen header, autofilter.
    sheet.format(f"A1:{gspread.utils.rowcol_to_a1(1, ncols)}", {
        "textFormat": {"bold": True},
        "backgroundColor": {"red": 0.95, "green": 0.95, "blue": 0.95},
    })
    sheet.freeze(rows=1)
    if nrows > 1:
        sheet.set_basic_filter(f"A1:{gspread.utils.rowcol_to_a1(nrows, ncols)}")

    # "sample" mode only: wide columns + wrap so a small review batch is readable.
    # "normal" mode leaves default column widths and no wrap (plain, clean sheet).
    if args.format == "sample":
        widths = col_widths(header, data)
        requests = [{
            "updateDimensionProperties": {
                "range": {"sheetId": sheet.id, "dimension": "COLUMNS",
                          "startIndex": c, "endIndex": c + 1},
                "properties": {"pixelSize": widths[c]},
                "fields": "pixelSize",
            }
        } for c in range(ncols)]
        # Wrap on long-text columns.
        for c, name in enumerate(header):
            low = str(name).lower()
            if any(h in low for h in LONG_TEXT_HINTS):
                requests.append({
                    "repeatCell": {
                        "range": {"sheetId": sheet.id,
                                  "startRowIndex": 1, "endRowIndex": nrows,
                                  "startColumnIndex": c, "endColumnIndex": c + 1},
                        "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP"}},
                        "fields": "userEnteredFormat.wrapStrategy",
                    }
                })
        sh.batch_update({"requests": requests})

    # Make it public-viewable if asked.
    if args.public:
        try:
            drive.permissions().create(
                fileId=sh.id,
                body={"type": "anyone", "role": "reader"},
                fields="id",
                supportsAllDrives=True,
            ).execute()
        except HttpError as e:
            print("WARNING: could not set public permission:", e, file=sys.stderr)

    print(f"PUBLISHED: {sh.url}")
    print(f"title: {title}")
    print(f"rows: {nrows - 1} data rows, {ncols} columns")
    print(f"public: {args.public}")
    print(f"spreadsheet_id: {sh.id}")


if __name__ == "__main__":
    main()
