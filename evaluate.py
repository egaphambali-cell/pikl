"""Benchmark extraction accuracy against samples/truth.json.

Usage:
    python evaluate.py                       # Gemini, default model
    python evaluate.py --provider anthropic
    python evaluate.py --delay 7             # seconds between calls (free tier ~10 req/min)

Results are cached, so re-running costs nothing for documents already processed.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from extractor import extract, stats

FIELDS = ["vendor_name", "invoice_number", "date", "currency", "subtotal", "tax", "total"]


def same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(b, (int, float)):
        try:
            return abs(float(a) - float(b)) < 0.01
        except (TypeError, ValueError):
            return False
    return str(a).strip().lower() == str(b).strip().lower()


def score(pred: dict, truth: dict) -> dict:
    out = {f: same(pred.get(f), truth.get(f)) for f in FIELDS}
    out["item_count"] = len(pred.get("items", [])) == len(truth["items"])
    out["item_amounts"] = sorted(i.get("amount") or 0 for i in pred.get("items", [])) == \
        sorted(i["amount"] for i in truth["items"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="gemini")
    ap.add_argument("--model", default=None)
    ap.add_argument("--delay", type=float, default=6.5)
    ap.add_argument("--samples", default="samples")
    args = ap.parse_args()

    truth = json.loads((Path(args.samples) / "truth.json").read_text())
    totals: dict[str, list[bool]] = {}
    failures = 0
    for n, (fname, t) in enumerate(truth.items(), 1):
        try:
            res = extract(str(Path(args.samples) / fname), args.provider, args.model)
        except RuntimeError as e:
            print(f"[{n}/{len(truth)}] {fname}: FAILED ({e})")
            failures += 1
            continue
        sc = score(res.invoice.model_dump(), t)
        for k, v in sc.items():
            totals.setdefault(k, []).append(v)
        wrong = [k for k, v in sc.items() if not v]
        tag = "cache" if res.cached else f"{res.latency_s:.1f}s"
        print(f"[{n}/{len(truth)}] {fname}: {'OK' if not wrong else 'wrong: ' + ', '.join(wrong)} ({tag})")
        if not res.cached and n < len(truth):
            time.sleep(args.delay)

    print("\nPer-field accuracy")
    all_checks = []
    for k, v in totals.items():
        all_checks += v
        print(f"  {k:15s} {sum(v)}/{len(v)}")
    if all_checks:
        print(f"\nOverall: {sum(all_checks)}/{len(all_checks)} fields correct "
              f"({100 * sum(all_checks) / len(all_checks):.1f}%)  |  documents failed: {failures}")
    print("Usage log:", json.dumps(stats()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
