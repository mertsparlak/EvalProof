"""Freeze the private 50-row near-duplicate audit for offline calibration."""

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


def score_panel(details):
    counts = defaultdict(Counter)
    high = Counter()
    for record in details:
        counts[record["expected"]][record["actual"]] += 1
        high[record["expected"]] += record.get("severity") in {"high", "critical"}
    template = counts["shared_template"]
    content = counts["content_overlap_candidate"]
    gates = {
        "template_high_remaining_at_most_5": high["shared_template"] <= 5,
        "direct_template_at_least_13": template["shared_template"] >= 13,
        "content_candidates_at_least_10": content["content_overlap_candidate"] >= 10,
        "all_content_candidates_visible": content["content_overlap_candidate"] + content["needs_review"] == 12,
        "no_uncertain_high": high["needs_review"] == 0,
        "all_50_findings_present": len(details) == 50 and all(not c["missing"] for c in counts.values()),
    }
    return {"transitions": counts, "high_by_expected": high, "gates": gates}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    args = parser.parse_args()
    print(json.dumps(freeze(args.audit), sort_keys=True))


if __name__ == "__main__":
    main()
