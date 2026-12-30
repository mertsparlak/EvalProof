"""Compare declared-question revisions on pinned SciQ and ARC-Easy through the CLI."""

import argparse
import json
from pathlib import Path

from arc_easy_declared_input_audit import read as read_arc
from sciq_declared_input_audit import V2, current, load_revision, project, read, run_cli

V3 = "e1be3e03d9d84c1bc70fe561465098264602cd35"


# Every changed SciQ pair was read against the original questions and answer choices.
DIFFERENT_ASKS = {
    (347, 988), (1725, 58), (2222, 149), (3242, 902), (3916, 675),
    (3936, 678), (4051, 438), (4147, 614), (4509, 52), (5028, 552),
    (5113, 638), (5548, 94), (5572, 945), (5640, 103), (5818, 904),
    (6869, 472), (7876, 102), (7910, 781), (8006, 236), (8626, 300),
    (9846, 481), (9893, 925), (9982, 500), (10067, 712), (10111, 580),
    (10993, 486), (11443, 376), (11588, 545), (11589, 874),
}
V4_DIFFERENT_ASKS = {(1449, 306), (2875, 240), (4817, 925)}
V4_SHORT_REPEATS = {(7342, 687)}
RETAINED_AMBIGUOUS = {(33, 797), (5625, 91), (9807, 696)}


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


def compare(old, new, inputs, expected_removed, expected_added, retained=()):
    baseline_trace, before, baseline_coverage = run_cli(old, inputs)
    trace, after, coverage = run_cli(new, inputs)
    if trace != baseline_trace or coverage["threshold"] != .65 or baseline_coverage["threshold"] != .65:
        raise ValueError("The candidate threshold or the candidate stream changed.")
    old_pairs, new_pairs = find_pairs(before), find_pairs(after)
    if old_pairs - new_pairs != expected_removed or new_pairs - old_pairs != expected_added:
        raise ValueError(f"Unexpected review changes: removed {sorted(old_pairs - new_pairs)}, "
                         f"added {sorted(new_pairs - old_pairs)}.")
    if not set(retained) <= old_pairs & new_pairs:
        raise ValueError("The scan stopped surfacing a known ambiguous pair.")
    for key in ("shared_passage_different_question", "similar_passage_different_question", "exact_input"):
        if coverage.get("rejected_pairs", {}).get(key, 0) < baseline_coverage.get("rejected_pairs", {}).get(key, 0):
            raise ValueError(f"An established rejection was lost: {key}.")
    return {
        "candidate_pairs": len(trace), "threshold": coverage["threshold"],
        "review_pairs_before": len(old_pairs), "review_pairs_after": len(new_pairs),
        "holdout_findings_before": len(before), "holdout_findings_after": len(after),
        "confirmed_different_asks_removed": sorted(expected_removed),
        "confirmed_short_repeats_added": sorted(expected_added),
        "coverage": coverage["status"],
    }


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sciq", type=Path)
    parser.add_argument("arc", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--round", choices=("v3", "v4"), default="v3")
    args = parser.parse_args()
    v3 = load_revision(V3)
    old, new = (load_revision(V2), v3) if args.round == "v3" else (v3, current)
    removed_with_support = DIFFERENT_ASKS if args.round == "v3" else V4_DIFFERENT_ASKS
    added = V4_SHORT_REPEATS if args.round == "v4" else set()
    raw = read(args.sciq)
    arc = {split: [{"question": r["question"], "choices": "\n".join(r["options"])} for r in rows]
           for split, rows in read_arc(args.arc).items()}
    result = {}
    for name, inputs, removed, added_pairs, retained in (
        ("sciq_with_support", {s: project(rows, True) for s, rows in raw.items()}, removed_with_support, added,
         RETAINED_AMBIGUOUS if args.round == "v4" else ()),
        ("sciq_questions_only", {s: project(rows, False) for s, rows in raw.items()}, set(), added, ()),
        ("arc_easy", arc, set(), set(), ()),
    ):
        result[name] = compare(old, new, inputs, removed, added_pairs, retained)
        print(json.dumps({"view": name, **result[name]}, sort_keys=True), flush=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    cli()
