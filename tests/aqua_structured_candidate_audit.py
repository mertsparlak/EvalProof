"""Verify the declared-question profile on frozen, reviewed AQuA-RAT pairs."""

import argparse
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import perf_counter

from aqua_input_candidate_audit import SEED, TRAIN_SIZE, VERDICTS, options, read
from gsm8k_candidate_audit import exhaustive
from evalproof.cli import main
from evalproof.declared_input_similarity import THRESHOLD, assess_declared_pair, observe_declared_input
from evalproof.rules.train_eval_near_duplicate import RULE_ID


# All new pairs above the stem threshold outside the original hand-reviewed cohort.
NEW_VERDICTS = {
    (88382, 244): "unrelated", (73547, 183): "unrelated", (28722, 244): "unrelated",
    (32303, 166): "unrelated", (43900, 166): "unrelated", (11702, 129): "problem_variant",
    (1788, 216): "unrelated", (17327, 216): "unrelated", (43421, 166): "unrelated",
}


def audit(data, original):
    selected = {
        "train": sorted(random.Random(SEED).sample(range(len(data["train"])), TRAIN_SIZE)),
        "test": list(range(len(data["test"]))),
    }
    sample = {split: [data[split][i] for i in rows] for split, rows in selected.items()}
    exact, _ = exhaustive({s: [r["question"] for r in rows] for s, rows in sample.items()},
                          THRESHOLD, include_equal=True)
    oracle_review = {}
    rejected = Counter()
    for (train, test), score in exact.items():
        a, b = sample["train"][train - 1], sample["test"][test - 1]
        decision, evidence = assess_declared_pair(
            observe_declared_input(a["question"], options(a)), observe_declared_input(b["question"], options(b)),
        )
        if decision == "review":
            oracle_review[train, test] = (round(score, 4), evidence)
        else:
            rejected[decision] += 1
    with TemporaryDirectory(prefix="evalproof-aqua-structured-") as temp:
        pairs, coverage, seconds = scan(Path(temp), sample)
    for pair, observed in pairs.items():
        if oracle_review.get(pair) != observed:
            raise ValueError("The scanner finding does not match the exact candidate evidence.")

    def original_row(pair):
        train, test = pair
        return selected["train"][train - 1] + 1, selected["test"][test - 1] + 1

    labels = {pair: key for key, values in VERDICTS.items() for pair in values} | NEW_VERDICTS
    observed = {original_row(p) for p in pairs}
    reference = {original_row(p) for p in exact}
    if not reference <= labels.keys() or reference - (labels.keys() - NEW_VERDICTS.keys()) != NEW_VERDICTS.keys():
        raise ValueError("The stem reference does not match the frozen human-reviewed cohort.")
    baseline = {(row["train"], row["test"]) for row in original["pairs"] if row["returned"]}
    if any(labels.get((row["train"], row["test"])) != row["human_verdict"] for row in original["pairs"]):
        raise ValueError("The baseline report does not match the original human judgments.")
    relevant = {pair for pair, label in labels.items() if label != "unrelated"}

    def counts(found):
        return {"returned": len(found), "unrelated": len(found - relevant),
                "relevant": len(found & relevant), "missed_relevant": len(relevant - found),
                "precision_for_review": len(found & relevant) / len(found) if found else None}

    old, new = counts(baseline), counts(observed)
    gates = {
        "fewer_unrelated": new["unrelated"] < old["unrelated"],
        "fewer_missed_relevant": new["missed_relevant"] < old["missed_relevant"],
        "at_least_80_percent_relevant": (new["precision_for_review"] or 0) >= .80,
        "at_least_90_percent_relevant_at_threshold_retrieved": (
            len(observed & relevant) / len(reference & relevant) >= .90
        ),
    }
    return {
        "baseline": old, "structured_input": new, "gates": gates, "exact_stem_candidates": len(reference),
        "lsh_threshold_pairs": len(pairs) + sum(coverage["rejected_pairs"].values()),
        "coverage": coverage, "seconds": seconds,
        "missed_relevant": [{"train": a, "test": b, "below_stem_threshold": (a, b) not in reference}
                            for a, b in sorted(relevant - observed)],
        "pairs": [{"train": original_row(pair)[0], "test": original_row(pair)[1],
                   "question_score": score, "verdict": labels[original_row(pair)], **evidence}
                  for pair, (score, evidence) in sorted(pairs.items())],
    }


def scan(root, sample):
    for split, records in sample.items():
        with (root / f"{split}.jsonl").open("w", encoding="utf-8") as f:
            for record in records:
                f.write(json.dumps({"question": record["question"], "choices_text": options(record)}) + "\n")
    cfg = {
        "include": ["train.jsonl", "test.jsonl"], "similarity": {"declared_input_candidates": True},
        "artifacts": [
            {"path": f"{split}.jsonl", "split": split, "roles": [role],
             "model_input": {"fields": ["question", "choices_text"]}}
            for split, role in (("train", "training_dataset"), ("test", "evaluation_dataset"))
        ],
    }
    config, output = root / "evalproof.json", root / "report.json"
    config.write_text(json.dumps(cfg), encoding="utf-8")
    start = perf_counter()
    with redirect_stdout(StringIO()):
        exit_code = main(["scan", str(root), "--config", str(config), "--rules", RULE_ID,
                          "--json", "--output", str(output)])
    duration = perf_counter() - start
    report = json.loads(output.read_text(encoding="utf-8"))
    if exit_code != 0 or report["diagnostics"]:
        raise ValueError("The declared-question review should complete without failing default CI.")
    pairs = {}
    for f in report["findings"]:
        ev = f["evidence"]
        if ev["evidence_truncated"] or f["severity"] != "medium" or f["confidence"] != "heuristic":
            raise ValueError("Unexpected finding policy in the calibration scan.")
        for match in ev["matched_training_records"]:
            scores = {key: match[key] for key in
                      ("matched_prose_words", "options_score", "options_equal", "math_difference")}
            for key in ("review_basis", "shared_choice_count"):
                if key in match:
                    scores[key] = match[key]
            pairs[(match["row"], ev["evaluation_row"])] = (match["similarity_score"], scores)
    return pairs, report["scan"]["rule_coverage"][RULE_ID], round(duration, 3)


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory with the pinned AQuA-RAT JSONL sources.")
    parser.add_argument("--baseline", type=Path, required=True, help="JSON output of aqua_input_candidate_audit.py.")
    parser.add_argument("--output", type=Path, required=True, help="Local score and row-reference report.")
    args = parser.parse_args()
    original = json.loads(args.baseline.read_text(encoding="utf-8"))
    result = audit(read(args.source), original)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "pairs"}, sort_keys=True))
    return 0 if all(result["gates"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(cli())
