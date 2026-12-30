"""Check declared-question findings on pinned, unmodified ARC-Easy splits."""

import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import pyarrow.parquet as parquet

from aqua_structured_candidate_audit import scan
from evalproof.cli import main
from evalproof.declared_input_similarity import THRESHOLD, assess_declared_pair, observe_declared_input
from evalproof.similarity import SimilarityIndex
from gsm8k_candidate_audit import exhaustive


FLOOR = .55
SEED = 42
SPLITS = ("train", "test")
# allenai/ai2_arc@210d026faf9955653af8916fad021475a3f00453, ARC-Easy.
SOURCE = {
    "train": "b315db8a4be597dc7daa50a4e70d48dd7c990c32085629e6ccd8c926beaa80b5",
    "test": "4160597d618ae851c7eb04e281574f3f654776216ac6b6641588d64527b47177",
}

# Human-reviewed pairs by original file row; below-threshold pairs are a seeded sample.
VERDICTS = {
    "returned": {
        "repeat": [
            (813, 1436), (211, 1405), (1739, 1918), (804, 431), (1502, 1606), (1056, 2198),
            (1438, 868), (1748, 475), (852, 1814), (1346, 825),
        ],
        "variant": [(1390, 2019)],
        "shared_context": [(1393, 440), (1393, 1307), (1056, 271), (1056, 599)],
    },
    "context_rejected": {
        "repeat": [
            (193, 462), (1418, 1457), (1388, 1009), (440, 2064), (1897, 760), (356, 1953),
            (1496, 1295), (2112, 1857), (784, 2154), (593, 1071), (373, 1075), (930, 761),
            (2022, 761), (830, 780), (1136, 1994), (1899, 1462), (2208, 1487),
        ],
        "variant": [
            (721, 1953), (1458, 461), (1630, 461), (1667, 2282), (504, 255), (1488, 461),
            (1219, 5), (962, 303), (721, 873), (926, 658), (1458, 318), (1458, 1202),
            (1630, 318), (1630, 1202), (557, 1056), (557, 2360),
        ],
        "different_question": [
            (353, 997), (1041, 997), (1386, 2105), (1458, 1701), (1630, 1701), (353, 780),
            (1041, 780), (200, 1271), (414, 1271), (866, 1271), (326, 871), (200, 2304),
            (414, 2304), (866, 2304), (971, 873), (830, 997), (1488, 1701), (1458, 994),
            (1630, 994), (1360, 592), (987, 353),
        ],
    },
    "below_threshold": {
        "repeat": [
            (2154, 2280), (2014, 1843), (5, 1462), (863, 2006), (1648, 1386), (462, 1569),
        ],
        "variant": [
            (235, 209), (326, 904), (236, 266), (1862, 2331), (1999, 1377), (232, 127),
        ],
        "different_question": [
            (1897, 592), (1573, 1038), (414, 997), (1415, 678), (996, 586), (2079, 405),
            (157, 1978), (179, 786), (61, 997), (426, 1726), (415, 1889), (866, 780),
            (1138, 2084), (836, 1528), (306, 1086), (761, 2084), (1279, 1468), (1495, 1287),
        ],
    },
    "exact_input": {
        "exact": [(1088, 243), (2247, 494)],
    },
}


def read(source):
    result = {}
    for split, digest in SOURCE.items():
        path = source / f"{split}.parquet"
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"{split} does not match the pinned ARC-Easy source.")
        rows = parquet.read_table(path).to_pylist()
        result[split] = [
            {"id": row["id"], "question": row["question"], "answerKey": row["answerKey"],
             "options": [f"{label}) {text}" for label, text in
                         zip(row["choices"]["label"], row["choices"]["text"], strict=True)]}
            for row in rows
        ]
    return result


def scan_with_trace(source):
    accepted = {}
    original = SimilarityIndex.iter_pairs

    def trace(index, *args, **kwargs):
        for candidate in original(index, *args, **kwargs):
            endpoints = [candidate.metadata[k] for k in ("source_metadata", "target_metadata")]
            coordinates = {p["path"]: p["row_number"] for p in endpoints}
            assert set(coordinates) == {"train.jsonl", "test.jsonl"}
            accepted[coordinates["train.jsonl"], coordinates["test.jsonl"]] = candidate.jaccard_similarity
            yield candidate

    with TemporaryDirectory(prefix="evalproof-arc-audit-") as temp:
        root = Path(temp)
        with patch.object(SimilarityIndex, "iter_pairs", trace):
            findings, coverage, duration = scan(root, source)
        exact_pairs = scan_exact(root)
    return accepted, findings, coverage, duration, exact_pairs


def scan_exact(root):
    output = root / "exact_report.json"
    with redirect_stdout(StringIO()):
        exit_code = main(["scan", str(root), "--config", str(root / "evalproof.json"), "--rules",
                          "contamination.split_input_overlap", "--json", "--output", str(output)])
    report = json.loads(output.read_text(encoding="utf-8"))
    if exit_code != 1 or report["diagnostics"] or any(f["evidence"]["evidence_truncated"] for f in report["findings"]):
        raise ValueError("Unexpected coverage or exit code from the exact-input reference scan.")
    return {
        (source["row"], target["row"])
        for finding in report["findings"]
        for source in finding["evidence"]["sample_source_rows"]
        for target in finding["evidence"]["sample_target_rows"]
    }


def audit(source):
    t_start = perf_counter()
    candidates, findings, coverage, duration, exact_pairs = scan_with_trace(source)
    exact, _ = exhaustive({s: [r["question"] for r in rows] for s, rows in source.items()},
                         FLOOR, include_equal=True)
    if any(exact.get(pair) != score or score < THRESHOLD for pair, score in candidates.items()):
        raise ValueError("Candidate trace disagrees with the exact reference.")
    lookup = {split: [observe_declared_input(r["question"], "\n".join(r["options"])) for r in rows]
              for split, rows in source.items()}
    if any(item is None for rows in lookup.values() for item in rows):
        raise ValueError("Invalid data in the source snapshot.")
    exact_full = Counter((item.question, item.choices) for item in lookup["train"])
    expected_exact = sum(exact_full[item.question, item.choices] for item in lookup["test"])
    by_category = defaultdict(list)
    for pair, score in sorted(exact.items(), key=lambda item: (-item[1], item[0])):
        train, test = pair
        left, right = lookup["train"][train - 1], lookup["test"][test - 1]
        decision, evidence = assess_declared_pair(left, right)
        if decision == "exact_input":
            category = "exact_input"
        elif score < THRESHOLD:
            category = "below_threshold"
        elif pair not in candidates:
            category = "lsh_missed"
        elif decision == "insufficient_context":
            category = "context_rejected"
        elif decision == "shared_passage_different_question":
            category = "shared_passage_different_question"
        else:
            category = "returned"
            if findings.get(pair) != (round(score, 4), evidence):
                raise ValueError("Returned finding does not match the exact reference.")
        by_category[category].append({
            "train": train, "test": test, "score": round(score, 6), "decision": decision,
            "retrieved": pair in candidates, **evidence,
        })
    assert len(by_category["exact_input"]) == expected_exact
    if exact_pairs != {(row["train"], row["test"]) for row in by_category["exact_input"]}:
        raise ValueError("Exact pairs differ from the exact-input rule report.")
    assert len(findings) == len(by_category["returned"])
    rng = random.Random(SEED)
    samples = {}
    for category, pool in sorted(by_category.items()):
        if category == "returned":
            # Inspect the strongest reported pair for randomly selected holdout findings.
            by_target = {}
            for row in pool:
                by_target.setdefault(row["test"], row)
            pool = list(by_target.values())
        pool = sorted(pool, key=lambda r: (r["test"], r["train"]))
        samples[category] = rng.sample(pool, min(30, len(pool)))
    human, baseline = review_results(by_category, samples["below_threshold"])
    old_relevant = baseline["returned"]["repeat"] + baseline["returned"]["variant"]
    new_relevant = human["returned"]["repeat"] + human["returned"]["variant"]
    old_false = baseline["returned"]["shared_context"] + baseline["returned"]["different_question"]
    new_false = human["returned"]["shared_context"] + human["returned"]["different_question"]
    known_relevant = sum(counts["repeat"] + counts["variant"] for category, counts in baseline.items()
                         if category != "below_threshold")
    comparison = {
        "relevant_reported": [old_relevant, new_relevant],
        "false_reviews": [old_false, new_false],
        "known_relevant_missed_at_threshold": [known_relevant - old_relevant, known_relevant - new_relevant],
        "known_repeats_missed_at_threshold": [
            baseline["context_rejected"]["repeat"],
            sum(counts["repeat"] for category, counts in human.items()
                if category not in {"returned", "below_threshold"}),
        ],
    }
    old_relevant_pairs = set(VERDICTS["returned"]["repeat"] + VERDICTS["returned"]["variant"])
    if not (new_relevant > old_relevant and new_false < old_false and old_relevant_pairs <= findings.keys()):
        raise ValueError("The verified follow-up must improve both reviewed outcomes.")

    kept_stems = {r["test"] for r in by_category["returned"]}
    high_threshold = sum(score >= THRESHOLD for score in exact.values())
    result = {
        "rows": {s: len(source[s]) for s in SPLITS}, "coverage": coverage, "fixed_threshold": THRESHOLD,
        "oracle_floor": FLOOR, "oracle_pairs_above_threshold": high_threshold, "lsh_pairs_above_threshold": len(candidates),
        "counts": {category: len(rows) for category, rows in sorted(by_category.items())},
        "groups_returned": len(kept_stems), "runtime_seconds": duration, "audit_seconds": round(perf_counter()-t_start, 3),
        "exact_rule_matches": len(exact_pairs), "human_verdicts": human, "baseline_vs_current": comparison,
        "samples": samples, "pairs": by_category,
    }
    return result


def review_results(by_category, below_sample):
    baseline = {category: Counter({verdict: len(pairs) for verdict, pairs in judgments.items()})
                for category, judgments in VERDICTS.items()}
    labels = {
        (train, test): verdict
        for category, judgments in VERDICTS.items() if category != "below_threshold"
        for verdict, pairs in judgments.items() for train, test in pairs
    }
    below_labels = {pair: verdict for verdict, pairs in VERDICTS["below_threshold"].items() for pair in pairs}
    primary_pairs = {
        (row["train"], row["test"])
        for category, rows in by_category.items() if category != "below_threshold" for row in rows
    }
    if labels.keys() != primary_pairs or below_labels.keys() != {(row["train"], row["test"]) for row in below_sample}:
        raise ValueError("The frozen human judgments do not match the measured pairs.")
    human = {}
    for category, rows in by_category.items():
        pool = below_sample if category == "below_threshold" else rows
        lookup = below_labels if category == "below_threshold" else labels
        for row in pool:
            row["human_verdict"] = lookup[row["train"], row["test"]]
        human[category] = Counter(row["human_verdict"] for row in pool)
    return human, baseline


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory with pinned ARC-Easy train.parquet and test.parquet.")
    parser.add_argument("--output", type=Path, required=True, help="Local audit output without question text.")
    args = parser.parse_args()
    result = audit(read(args.source))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("pairs", "samples")}, sort_keys=True))


if __name__ == "__main__":
    cli()
