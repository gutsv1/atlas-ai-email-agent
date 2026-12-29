"""Labelled cases for the deterministic email gate (email_checks.py).

Each case takes one clean, fictional entry, breaks exactly one thing the way a
writing model can break it, and states which hard failure must fire. No API key
and no network: this tests the gate, not the model that writes the copy.
"""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from email_checks import check_entry, chunk_head_families, collide  # noqa: E402

INTERNAL = ["Project Falcon"]


def body(*paras):
    return "\n\n".join(["Hi Dana,", *paras, "Best,"])


CLEAN = {
    "subject": "Multi-site dental groups",
    "email_1": body("Saw you just launched scheduling for dental groups.",
                    "Want a short sample list of them?"),
    "email_2": body("Your case studies are all single clinics.",
                    "We can put your name in front of groups."),
    "email_3": body("Regional groups often buy differently from solo owners.",
                    "Worth a look?"),
    "email_4": body("Closing the loop here.", "Should I drop it?"),
}


def broken(field, value):
    entry = copy.deepcopy(CLEAN)
    entry[field] = value
    return entry


# (name, entry, text that must appear in a hard failure)
BAD = [
    ("subject too long", broken("subject", "A better way to fill your calendar"), "subject:"),
    ("formulaic subject", broken("subject", "Quick question Dana"), "formulaic AI pattern"),
    ("mass-mail subject", broken("subject", "More dental groups"), "More X"),
    ("no greeting", broken("email_1", "Saw your launch.\n\nBest,"), "bad greeting"),
    ("no signoff", broken("email_2", "Hi Dana,\n\nSaw your launch."), "missing signoff"),
    ("crammed paragraph", broken("email_1", body("Saw your launch. Want a list?")), "crammed"),
    ("em dash", broken("email_3", body("Groups buy slowly \u2014 usually.")), "dash"),
    ("curly quote", broken("email_3", body("Groups don\u2019t buy fast.")), "curly"),
    ("internal name leak", broken("email_2", body("This is our Project Falcon offer.")), "internal-name"),
    ("over the hard word cap", broken("email_4", body(" ".join(["word"] * 40) + ".")), "hard cap"),
    ("missing email", broken("email_4", ""), "missing/empty"),
]


def test_clean_entry_passes():
    hard, warn = check_entry(CLEAN, INTERNAL)
    assert hard == []
    assert warn == []


@pytest.mark.parametrize("entry,expected", [c[1:] for c in BAD], ids=[c[0] for c in BAD])
def test_bad_entry_is_rejected(entry, expected):
    hard, _ = check_entry(entry, INTERNAL)
    assert any(expected in failure for failure in hard), hard


def test_same_opener_across_a_chunk_is_rejected():
    """Template collapse: each email is fine alone, the batch is not."""
    towns = ["Austin", "Boston", "Denver", "Tampa"]
    chunk = {str(i): broken("email_1", body(f"Noticed your team opened a new office in {t}."))
             for i, t in enumerate(towns)}
    assert all(check_entry(e, INTERNAL)[0] == [] for e in chunk.values())
    assert chunk_head_families(chunk)


def test_identical_line_across_leads_is_reported():
    emails = {str(i): CLEAN for i in range(3)}
    report = collide(emails, {"0", "1", "2"})
    assert report["exact_dupes"]


def test_known_limit_a_false_claim_passes_the_gate():
    """The gate is mechanical. Fact-checking against research is the QC stage's job."""
    entry = broken("email_1", body("Saw you just raised a $40M round."))
    assert check_entry(entry, INTERNAL)[0] == []


def test_demo_run_passes_the_chunk_gate_cli():
    run = ROOT / "runs" / "demo-sample"
    emails = json.loads((run / "05_emails.json").read_text(encoding="utf-8"))
    assert emails
    done = subprocess.run(
        [sys.executable, str(ROOT / "email_checks.py"),
         "--chunk", str(run / "05_emails.json"), "--leads", str(run / "01_leads.json")],
        capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
