"""Measure the fixed declared-input threshold against the native AQuA-RAT splits."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random

from gsm8k_candidate_audit import exhaustive, retrieve
from evalproof.similarity import compute_exact_jaccard, extract_shingles
from evalproof.template_similarity import classify, observe_input


# google-deepmind/AQuA@26b64ed1f22208c6742f47df547dfd65088ec30d
SOURCE = {
    "train": "35b70c7cb1660c34d302bb932dfd3656ce3d05e8c982c797767fec31d7d1e0ba",
    "test": "de41581881ef95c5588c44ddc701c77fd480839241dd422a0d181262af24520c",
}
THRESHOLD = .65
DIAGNOSTIC_FLOOR = .55
TRAIN_SIZE = 16_000
SEED = 42

# Human adjudication for the frozen cohort, using original file row numbers.
# A variant preserves the distinctive problem setup, not merely the topic or answer format.
VERDICTS = {
    "same_problem": {
        (77122, 57), (25579, 221), (61624, 74), (12138, 142), (15433, 112),
        (58542, 227), (93095, 76), (53964, 62), (5171, 178), (2975, 179),
    },
    "problem_variant": {
        (21946, 220), (23970, 220), (57638, 220), (24151, 158), (36780, 10), (37829, 141),
        (69480, 47), (93662, 125), (6367, 154), (65481, 227), (13268, 57), (41890, 222),
        (41865, 199), (2053, 112), (7970, 83), (23465, 154),
    },
    "unrelated": {
        (45230, 166), (30614, 216), (9078, 216), (19606, 166), (87691, 216), (43911, 166),
        (91249, 166), (91273, 166), (13645, 166), (51584, 216), (57953, 166), (58998, 166),
        (36671, 166),
    },
}


def read(source):
    data = {}
    for split, digest in SOURCE.items():
        raw = (source / f"{split}.jsonl").read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"{split} does not match the pinned AQuA-RAT source.")
        data[split] = [json.loads(line) for line in raw.splitlines()]
    return data


def options(record):
    return "\n".join(record["options"])


def project(record):
    return record["question"] + "\n" + options(record)


def lexical_score(a, b):
    return round(compute_exact_jaccard(extract_shingles(a), extract_shingles(b)), 6)


def run(source):
    data = read(source)
    selected = {
        "train": sorted(random.Random(SEED).sample(range(len(data["train"])), TRAIN_SIZE)),
        "test": list(range(len(data["test"]))),
    }
    inputs = {split: [project(data[split][row]) for row in chosen] for split, chosen in selected.items()}
    observed, lsh_stats = retrieve(inputs, THRESHOLD)
    reference, exact_stats = exhaustive(inputs, DIAGNOSTIC_FLOOR)
    if any(reference.get(pair) != score or score < THRESHOLD for pair, score in observed.items()):
        raise ValueError("AQuA-RAT LSH score disagrees with the exact reference.")

    verdicts = {pair: verdict for verdict, pairs in VERDICTS.items() for pair in pairs}
    rows = []
    for (train, test), score in sorted(reference.items(), key=lambda item: (-item[1], item[0])):
        a, b = selected["train"][train - 1], selected["test"][test - 1]
        source_row, target_row = data["train"][a], data["test"][b]
        left, right = inputs["train"][train - 1], inputs["test"][test - 1]
        kind, reason, ev = classify(observe_input(left, left), observe_input(right, right))
        rows.append({
            "train": a + 1, "test": b + 1, "score": round(score, 6),
            "stem_score": lexical_score(source_row["question"], target_row["question"]),
            "options_score": lexical_score(options(source_row), options(target_row)),
            "at_threshold": score >= THRESHOLD, "returned": (train, test) in observed,
            "kind": kind, "ordered_score": ev["residual_score"], "reason": reason,
            "human_verdict": verdicts.get((a + 1, b + 1)),
        })
    if {(row["train"], row["test"]) for row in rows} != verdicts.keys():
        raise ValueError("The frozen human-reviewed pairs no longer match the exhaustive reference.")

    retrieved = Counter(row["human_verdict"] for row in rows if row["returned"])
    eligible = Counter(row["human_verdict"] for row in rows if row["at_threshold"])
    below = Counter(row["human_verdict"] for row in rows if not row["at_threshold"])
    relevant = retrieved["same_problem"] + retrieved["problem_variant"]
    eligible_relevant = eligible["same_problem"] + eligible["problem_variant"]
    gates = {
        "at_least_80_percent_relevant_retrieved": bool(observed) and relevant / len(observed) >= .80,
        "at_least_90_percent_relevant_at_threshold_retrieved": (
            bool(eligible_relevant) and relevant / eligible_relevant >= .90
        ),
    }
    return {
        "source_sizes": {k: len(v) for k, v in data.items()},
        "sample_sizes": {k: len(v) for k, v in inputs.items()}, "threshold": THRESHOLD,
        "diagnostic_floor": DIAGNOSTIC_FLOOR, "lsh": lsh_stats, "exact_metrics": exact_stats,
        "exact_full_input_keys": len(set(inputs["train"]) & set(inputs["test"])),
        "at_threshold": sum(eligible.values()), "returned": len(observed),
        "returned_holdouts": len({row["test"] for row in rows if row["returned"]}),
        "retrieved_verdicts": retrieved, "eligible_verdicts": eligible, "below_threshold_verdicts": below,
        "kinds": Counter(row["kind"] for row in rows if row["returned"]),
        "pair_precision_for_review": relevant / len(observed) if observed else None,
        "gates": gates, "qualifies_for_opt_in": all(gates.values()), "pairs": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory with pinned train.jsonl and test.jsonl.")
    parser.add_argument("--output", type=Path, required=True, help="Local aggregate and row-reference report.")
    args = parser.parse_args()
    result = run(args.source)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "pairs"}, sort_keys=True))
    return 0 if result["qualifies_for_opt_in"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
