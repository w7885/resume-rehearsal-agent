"""Sample stored experience facts and compare rule thickness with human labels.

Usage:
  python scripts/calibrate_thickness.py --out thickness_sample.csv
  python scripts/calibrate_thickness.py --report thickness_sample.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent.memory import ExperienceDoc, judge_fact
from app.db import DEFAULT_DATABASE_PATH

STRATA = {"effect": 40, "action": 30, "responsibility": 20, "other": 10}


def load_docs(path: Path) -> list[ExperienceDoc]:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT doc_json FROM agent_state WHERE scope = 'experience'"
        ).fetchall()
    finally:
        connection.close()
    docs = []
    for (doc_json,) in rows:
        try:
            docs.append(ExperienceDoc.model_validate(json.loads(doc_json)))
        except Exception:
            continue
    return docs


def sample(docs, limit_per_stratum):
    buckets = {key: [] for key in STRATA}
    for doc in docs:
        for fact in doc.facts:
            if fact.status != "active":
                continue
            key = fact.slot if fact.slot in ("effect", "action", "responsibility") else "other"
            buckets[key].append((doc, fact))
    selected = []
    for key, count in STRATA.items():
        selected.extend(buckets[key][:min(count, limit_per_stratum[key])])
    return selected


def write_sample(docs, out_path: Path) -> None:
    rows = []
    for doc, fact in sample(docs, STRATA):
        judgment = judge_fact(doc, fact)
        rows.append({
            "fact_id": fact.id,
            "session": doc.experience_id,
            "slot": fact.slot,
            "statement": fact.statement,
            "quotes": " | ".join(doc.supplement_quotes.values()) if doc.supplement_quotes else "",
            "rule_verdict": judgment.verdict,
            "missing": ",".join(sorted(judgment.missing)),
            "human_label": "",
        })
    with out_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {out_path}")


def report(path: Path) -> None:
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    labelled = [row for row in rows if row["human_label"].strip()]
    missed = [row for row in labelled
              if row["rule_verdict"] == "thick" and row["human_label"].strip() == "thin"]
    hurt = [row for row in labelled
            if row["rule_verdict"] == "thin" and row["human_label"].strip() == "thick"]
    bands = Counter(row["rule_verdict"] for row in rows)
    print(f"labelled={len(labelled)} total={len(rows)}")
    print(f"miss_rate={len(missed) / max(1, len(labelled)):.1%} "
          f"false_ask_rate={len(hurt) / max(1, len(labelled)):.1%}")
    print(f"verdicts={dict(bands)}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--out", type=Path, default=Path("thickness_sample.csv"))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report:
        report(args.report)
    else:
        write_sample(load_docs(args.db), args.out)


if __name__ == "__main__":
    main()
