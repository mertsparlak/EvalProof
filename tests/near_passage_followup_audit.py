"""Compare v2 and current declared-question scans on pinned SciQ and ARC-Easy."""

import argparse
import json
from pathlib import Path

from arc_easy_declared_input_audit import read as read_arc
from sciq_declared_input_audit import V2, current, load_revision, project, read, run_cli


# Every changed SciQ pair was read against the original questions and answer choices.
DIFFERENT_ASKS = {
    (347, 988), (1725, 58), (2222, 149), (3242, 902), (3916, 675),
    (3936, 678), (4051, 438), (4147, 614), (4509, 52), (5028, 552),
    (5113, 638), (5548, 94), (5572, 945), (5640, 103), (5818, 904),
    (6869, 472), (7876, 102), (7910, 781), (8006, 236), (8626, 300),
    (9846, 481), (9893, 925), (9982, 500), (10067, 712), (10111, 580),
    (10993, 486), (11443, 376), (11588, 545), (11589, 874),
}


def find_pairs(findings):
    pairs = set()
    for finding in findings:
        if finding["severity"] != "medium" or finding["confidence"] != "heuristic":
            raise ValueError("Unexpected policy for a declared question review.")
        evidence = finding["evidence"]
        if evidence["evidence_truncated"]:
            raise ValueError("Cannot compare all reported pairs with truncated evidence.")
        pairs.update((row["row"], evidence["evaluation_row"]) for row in evidence["matched_training_records"])
    return pairs


def compare(old, inputs, expected_removed):
    baseline_trace, before, baseline_coverage = run_cli(old, inputs)
    trace, after, coverage = run_cli(current, inputs)
    if trace != baseline_trace or coverage["threshold"] != .65 or baseline_coverage["threshold"] != .65:
        raise ValueError("The candidate threshold or the candidate stream changed.")
    old_pairs, new_pairs = find_pairs(before), find_pairs(after)
    if old_pairs - new_pairs != expected_removed or new_pairs - old_pairs:
        raise ValueError("The changed review pairs differ from the confirmed different questions.")
    if coverage.get("rejected_pairs", {}).get("similar_passage_different_question", 0) != len(expected_removed):
        raise ValueError("The new rejection reason must account for all removed reviews.")
    return {
        "candidate_pairs": len(trace), "threshold": coverage["threshold"],
        "review_pairs_before": len(old_pairs), "review_pairs_after": len(new_pairs),
        "holdout_findings_before": len(before), "holdout_findings_after": len(after),
        "confirmed_different_asks_removed": sorted(expected_removed),
        "coverage": coverage["status"],
    }


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sciq", type=Path)
    parser.add_argument("arc", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    old = load_revision(V2)
    raw = read(args.sciq)
    arc = {split: [{"question": r["question"], "choices": "\n".join(r["options"])} for r in rows]
           for split, rows in read_arc(args.arc).items()}
    result = {}
    for name, inputs, removed in (
        ("sciq_with_support", {s: project(rows, True) for s, rows in raw.items()}, DIFFERENT_ASKS),
        ("sciq_questions_only", {s: project(rows, False) for s, rows in raw.items()}, set()),
        ("arc_easy", arc, set()),
    ):
        result[name] = compare(old, inputs, removed)
        print(json.dumps({"view": name, **result[name]}, sort_keys=True), flush=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    cli()
