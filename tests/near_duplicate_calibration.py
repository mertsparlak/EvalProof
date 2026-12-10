"""Freeze and compare the private 50-row near-duplicate audit. Run with python -m via PYTHONPATH or from an installed checkout."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
import re


RULE = "contamination.train_eval_near_duplicate"
EXPECTED_DIGEST = "8a5ae1723bfae474d54e6ab872bba7c4aa7d784cc8606b8de9b64791fb9f6f50"
VERDICTS = {
    "Ortak şablon / farklı örnek": "shared_template",
    "İçerik tekrarı adayı": "content_overlap_candidate",
    "Belirsiz": "needs_review",
}
REVIEW_ROW = re.compile(
    r"^\| (\d+) \| `([^:]+):(\d+)` \| .*? \| ([^|]+) \| ([^|]+) \|$"
)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")


def findings_by_target(report):
    findings = {}
    for finding in report["findings"]:
        if finding["rule_id"] == RULE:
            evidence = finding["evidence"]
            key = (evidence["evaluation_artifact"], evidence["evaluation_row"])
            if key in findings:
                raise ValueError(f"Expected one finding per holdout row: {key!r}")
            findings[key] = finding
    return findings


def freeze(audit):
    report = load_json(audit / "near-report.json")
    digest = hashlib.sha256(json.dumps(report["findings"], sort_keys=True).encode("utf-8")).hexdigest()
    if digest != EXPECTED_DIGEST or len(report["findings"]) != 3879:
        raise ValueError("The original 3,879 findings do not match the pinned calibration scan.")
    baseline = findings_by_target(report)
    expected = random.Random(42).sample(sorted(baseline), 50)
    records = []
    for line in (audit / "review-50.md").read_text(encoding="utf-8").splitlines():
        if not (match := REVIEW_ROW.fullmatch(line)):
            continue
        index, path, row, verdict, reason = match.groups()
        key = (path, int(row))
        if int(index) != len(records) + 1 or expected[len(records)] != key:
            raise ValueError("The labeled cases do not match the pinned sample order.")
        finding = baseline[key]
        evidence = finding["evidence"]
        records.append({
            "id": int(index), "path": path, "row": int(row),
            "expected": VERDICTS[verdict.strip()], "reason": reason.strip(),
            "fingerprint": finding["fingerprint"], "legacy_severity": finding["severity"],
            "legacy_score": evidence["similarity_score"], "candidate_count": evidence["overlap_count"],
            "visible_count": len(evidence["matched_training_records"]),
            "evidence_truncated": evidence["evidence_truncated"],
        })
    counts = Counter(item["expected"] for item in records)
    if counts != {"shared_template": 26, "content_overlap_candidate": 12, "needs_review": 12}:
        raise ValueError("The 50 original review verdicts must remain intact.")
    dump_json(audit / "calibration-50.json", {"seed": 42, "scan_digest": digest, "records": records})
    return {"verdicts": counts, "candidates": sum(i["candidate_count"] for i in records),
            "visible": sum(i["visible_count"] for i in records),
            "truncated_findings": sum(i["evidence_truncated"] for i in records)}


def measure(audit, report):
    cases = load_json(audit / "calibration-50.json")["records"]
    by_target = findings_by_target(report)
    counts = defaultdict(Counter)
    high = Counter()
    details = []
    for case in cases:
        finding = by_target.get((case["path"], case["row"]))
        expected = case["expected"]
        if finding is None:
            counts[expected]["missing"] += 1
            details.append({"id": case["id"], "expected": expected, "actual": "missing"})
            continue
        evidence = finding["evidence"]
        if evidence["overlap_count"] != case["candidate_count"]:
            raise ValueError(f"Candidate coverage drifted on calibration case {case['id']}.")
        actual = evidence["near_duplicate_kind"]
        counts[expected][actual] += 1
        high[expected] += finding["severity"] in {"high", "critical"}
        details.append({"id": case["id"], "expected": expected, "actual": actual,
                        "severity": finding["severity"], "counts": evidence["kind_counts"],
                        "representatives": evidence["kind_representatives"]})
    template = counts["shared_template"]
    content = counts["content_overlap_candidate"]
    gates = {
        "template_high_remaining_at_most_5": high["shared_template"] <= 5,
        "direct_template_at_least_13": template["shared_template"] >= 13,
        "content_candidates_at_least_10": content["content_overlap_candidate"] >= 10,
        "all_content_candidates_visible": content["content_overlap_candidate"] + content["needs_review"] == 12,
        "no_uncertain_high": high["needs_review"] == 0,
        "all_50_findings_present": all(not c["missing"] for c in counts.values()),
    }
    return {"transitions": counts, "high_by_expected": high, "gates": gates, "details": details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.report is None:
        result = freeze(args.audit)
    else:
        result = measure(args.audit, load_json(args.report))
        dump_json(args.audit / "calibration-result.json", result)
    print(json.dumps({key: value for key, value in result.items() if key != "details"}, sort_keys=True))
    if args.report is not None and not all(result["gates"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
