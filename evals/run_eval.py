"""
Runs every case in cases.json against a live /triage endpoint and reports
how many matched on `category` (the field with a human-checkable right answer).

Usage:
    uvicorn src.main:app --reload          # in one terminal
    python evals/run_eval.py               # in another

Costs one real model call per case (8 total) unless LLM_STUB=1 is set on the
server, in which case every case will "match" or "fail" identically since the
stub never looks at the input - use stub mode to test wiring, not to produce
a real eval score.
"""
import json
import sys
from pathlib import Path

import requests

CASES_PATH = Path(__file__).parent / "cases.json"
ENDPOINT = "http://127.0.0.1:8000/triage"


def main() -> int:
    cases = json.loads(CASES_PATH.read_text())
    results = []

    for case in cases:
        try:
            resp = requests.post(ENDPOINT, json={"text": case["text"]}, timeout=35)
        except requests.RequestException as e:
            results.append({**case, "got": None, "match": False, "error": str(e)})
            continue

        if resp.status_code != 200:
            results.append({**case, "got": None, "match": False, "error": f"HTTP {resp.status_code}: {resp.text}"})
            continue

        got = resp.json()
        match = got.get("category") == case["expected_category"]
        results.append({**case, "got": got, "match": match, "error": None})

    passed = sum(1 for r in results if r["match"])
    total = len(results)

    print(f"\nEval score: {passed}/{total}\n")
    for r in results:
        status = "PASS" if r["match"] else "FAIL"
        got_cat = r["got"]["category"] if r["got"] else f"ERROR: {r['error']}"
        print(f"  [{status}] {r['id']}: expected={r['expected_category']!r} got={got_cat!r}")
        print(f"         input: {r['text'][:80]}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
