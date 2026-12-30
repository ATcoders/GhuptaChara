"""Evaluate the deterministic topic classifier against a human-labeled JSONL set."""
import argparse
from collections import Counter
import json
from pathlib import Path
from app.intelligence import analyze, TOPICS, ANALYSIS_VERSION
from app.intelligence_v2 import analyze as baseline_analyze


def evaluate(rows, *, version=ANALYSIS_VERSION):
    classifier = {"keyword-v2": baseline_analyze, ANALYSIS_VERSION: analyze}.get(version)
    if classifier is None:
        raise ValueError("Unknown analysis version")
    truth_count, predicted_count, correct_count = Counter(), Counter(), Counter()
    misses = []
    seen = set()
    for row in rows:
        if not isinstance(row.get("id"), str) or row["id"] in seen:
            raise ValueError("Every benchmark row needs a unique string id")
        seen.add(row["id"])
        if not isinstance(row.get("labels"), list) or not all(isinstance(label, str) for label in row["labels"]):
            raise ValueError("labels must be a list of configured topic strings")
        gold = set(row["labels"])
        if not gold <= TOPICS.keys():
            raise ValueError("Unknown gold topic label")
        pred = set(classifier(row["title"], row.get("excerpt", ""), "https://benchmark.example/item").topics)
        truth_count.update(gold)
        predicted_count.update(pred)
        correct_count.update(gold & pred)
        if gold != pred:
            misses.append({"id": row["id"], "expected": sorted(gold), "predicted": sorted(pred),
                           "missed": sorted(gold - pred), "extra": sorted(pred - gold)})
    if not seen:
        raise ValueError("Benchmark must contain at least one row")

    def metrics(tp, predicted, gold):
        precision = tp / predicted if predicted else 0
        recall = tp / gold if gold else 0
        return {"precision": round(precision, 4), "recall": round(recall, 4),
                "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0,
                "support": gold, "predicted": predicted}

    per_label = {topic: metrics(correct_count[topic], predicted_count[topic], truth_count[topic])
                 for topic in sorted(TOPICS)}
    supported = [m["f1"] for m in per_label.values() if m["support"]]
    return {
        "analysis_version": version, "records": len(seen), "exact_match_accuracy": round((len(seen) - len(misses)) / len(seen), 4),
        "micro": metrics(sum(correct_count.values()), sum(predicted_count.values()), sum(truth_count.values())),
        "macro_f1_supported_labels": round(sum(supported) / len(supported), 4) if supported else None,
        "per_label": per_label, "errors": misses,
        "method": "Multi-label benchmark. Validity depends on independent labels and representative held-out data. Curated synthetic examples are regression checks, not field accuracy.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path, help="JSONL: id, title, optional excerpt, labels")
    parser.add_argument("--compare", action="store_true", help="Compare baseline and current on identical labels")
    parser.add_argument("--require-human-labels", action="store_true", help="Require declared annotator IDs and source URLs")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.require_human_labels:
        from urllib.parse import urlsplit
        for row in rows:
            url = row.get("source_url")
            if (not isinstance(row.get("annotator"), str) or not row["annotator"].strip()
                    or not isinstance(url, str) or urlsplit(url).scheme not in {"http", "https"}
                    or not urlsplit(url).hostname):
                parser.error("Human-labelled rows must declare an annotator and a source URL")
    result = {v: evaluate(rows, version=v) for v in ("keyword-v2", ANALYSIS_VERSION)} if args.compare else evaluate(rows)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
