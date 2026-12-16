#!/usr/bin/env bash
# Offline demo: replays the deterministic stages and every quality gate on a
# finished, fictional 4-lead run (runs/demo-sample). No API keys, no network.
set -euo pipefail
cd "$(dirname "$0")"
B=runs/demo-sample

echo "== Input: 4 fictional leads"
python3 -c "import csv;[print(f\"  {r['First Name']:<6} {r['Title']:<18} {r['Company Name']:<13} {r['Company Website']}\") for r in csv.DictReader(open('$B/00_raw.csv'))]"

echo; echo "== What research found on each site (02_research.json)"
python3 - <<'PY'
import json
r=json.load(open("runs/demo-sample/02_research.json")); c=json.load(open("runs/demo-sample/03_classified.json"))
for k,v in r.items():
    print(f"lead {k} [{c[k]['personalization']} copy, confidence {c[k]['confidence_score']}]")
    for f in v["facts"]: print("   -", f)
PY

echo; echo "== Gate 1: structural email checks on the written chunk (stage 5)"
python3 email_checks.py --chunk "$B/05_emails.json" --leads "$B/01_leads.json" --profile "$B/campaign_profile.json"

echo; echo "== Gate 2: cross-lead collision check (no two leads share a sentence)"
python3 email_checks.py --collide "$B/05_emails.json" --classified "$B/03_classified.json"

echo; echo "== Stage 7: deterministic export"
python3 export.py --batch "$B"

echo; echo "== Gate 3: delivery validator on the final CSV"
python3 validate_emails.py "$B/07_enriched.csv" --profile "$B/campaign_profile.json" | grep "^validate_emails"

echo; echo "== Sample: lead 0, email 1"
python3 -c "import json;e=json.load(open('$B/05_emails.json'))['0'];print('Subject:',e['subject']);print();print(e['email_1'])"
