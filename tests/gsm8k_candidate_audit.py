"""Offline candidate retrieval audit on the unmodified, pinned GSM8K splits."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evalproof.similarity import PairCoverage, SimilarityIndex, extract_shingles, normalize_similarity_text
from evalproof.template_similarity import classify, observe_input


# openai/grade-school-math@3101c7d5072418e28b9008a6636bde82a006892c
SOURCE = {
    "train": "17f347dc51477c50d4efb83959dbb7c56297aba886e5544ee2aaed3024813465",
    "test": "3730d312f6e3440559ace48831e51066acaca737f6eabec99bccb9e4b3c39d14",
}
ROLES = {"train": {"training_dataset"}, "test": {"evaluation_dataset"}}
KNOWN = {(21, 633), (5163, 603), (1315, 603), (3727, 825)}
THRESHOLDS = (.85, .75, .65, .60, .55)


def read_inputs(source):
    result = {}
    for split, digest in SOURCE.items():
        raw = (source / f"{split}.jsonl").read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"{split} does not match the pinned GSM8K source.")
        result[split] = [json.loads(line)["question"] for line in raw.splitlines()]
    return result


def retrieve(inputs, threshold):
    """Use the scanner's unchanged MinHash/LSH path with the input as comparison text."""
    start = perf_counter()
    index = SimilarityIndex(threshold=threshold, store_text=False)
    for split, questions in inputs.items():
        for row, question in enumerate(questions, 1):
            index.add_item(f"{split}:{row}", question, {"roles": ROLES[split]})
    coverage = PairCoverage()
    pairs = {}
    for pair in index.iter_pairs(threshold, coverage, ROLES["train"], ROLES["test"], exclude_exact=True):
        if pair.jaccard_similarity >= 1:
            continue
        source = pair.source_id.split(":")
        target = pair.target_id.split(":")
        train, test = (source, target) if source[0] == "train" else (target, source)
        pairs[int(train[1]), int(test[1])] = pair.jaccard_similarity
    return pairs, {
        "seconds": round(perf_counter() - start, 3), "pairs_considered": coverage.candidate_pairs,
        "skipped_buckets": sum(coverage.skipped_bucket_sizes.values()),
        "largest_skipped_bucket": max(coverage.skipped_bucket_sizes, default=0),
    }


def exhaustive(inputs, threshold, *, include_equal=False):
    """Exact reference for the declared field, with no candidate or bucket limit."""
    start = perf_counter()
    vocabulary = {}
    packed = {}
    for split, questions in inputs.items():
        packed[split] = []
        for question in questions:
            shingles = extract_shingles(question)
            bits = 0
            for shingle in shingles:
                if shingle not in vocabulary:
                    vocabulary[shingle] = 1 << len(vocabulary)
                bits |= vocabulary[shingle]
            packed[split].append((bits, len(shingles)))

    pairs = {}
    same_shingles = 0
    for test, (test_bits, test_len) in enumerate(packed["test"], 1):
        for train, (train_bits, train_len) in enumerate(packed["train"], 1):
            if min(train_len, test_len) < threshold * max(train_len, test_len):
                continue
            common = (train_bits & test_bits).bit_count()
            union = train_len + test_len - common
            if not union or common == union:
                same_shingles += bool(union)
                if union and include_equal:
                    pairs[train, test] = 1.0
                continue
            if common >= threshold * union:
                pairs[train, test] = common / union
    return pairs, {"seconds": round(perf_counter() - start, 3), "same_shingle_sets": same_shingles}


def compare(inputs):
    threshold = min(THRESHOLDS)
    lsh, telemetry = retrieve(inputs, threshold)
    reference, oracle = exhaustive(inputs, threshold)
    if any(reference.get(pair) != score for pair, score in lsh.items()):
        raise ValueError("Retrieved candidate score disagrees with the exact reference.")

    rows = []
    for pair, score in sorted(reference.items(), key=lambda item: (-item[1], item[0])):
        train, test = pair
        left, right = inputs["train"][train - 1], inputs["test"][test - 1]
        kind, reason, scores = classify(observe_input(left, left), observe_input(right, right))
        rows.append({"train": train, "test": test, "score": round(score, 6),
                     "known_variant": pair in KNOWN, "lsh": pair in lsh,
                     "kind": kind, "reason": reason, "ordered_score": scores["residual_score"]})

    summaries = {}
    for threshold in THRESHOLDS:
        eligible = {pair for pair, score in reference.items() if score >= threshold}
        found = eligible & lsh.keys()
        summaries[str(threshold)] = {
            "exact_reference_candidates": len(eligible), "lsh_candidates": len(found),
            "reference_known": len(eligible & KNOWN), "lsh_known": len(found & KNOWN),
            "lsh_additional": len(found - KNOWN), "lsh_holdout_rows": len({test for _, test in found}),
            "lsh_missed": len(eligible - found),
        }
    return {
        "n_train": len(inputs["train"]), "n_test": len(inputs["test"]),
        "normalized_exact_input_keys": len({normalize_similarity_text(q) for q in inputs["train"]}
                                           & {normalize_similarity_text(q) for q in inputs["test"]}),
        "lsh": telemetry, "reference": oracle, "thresholds": summaries, "candidates": rows,
        "lsh_kinds_at_floor": Counter(row["kind"] for row in rows if row["lsh"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory with pinned train.jsonl and test.jsonl.")
    parser.add_argument("--output", type=Path, required=True, help="Local aggregate and row-reference report.")
    args = parser.parse_args()
    result = compare(read_inputs(args.source))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "candidates"}, sort_keys=True))


if __name__ == "__main__":
    main()
