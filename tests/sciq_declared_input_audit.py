"""Run v1 and v2 declared-question scans on two native SciQ projections."""
import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import patch

import pyarrow.parquet as parquet

from gsm8k_candidate_audit import exhaustive
from evalproof import declared_input_similarity as current
from evalproof.cli import main
from evalproof.rules.train_eval_near_duplicate import RULE_ID
from evalproof.similarity import SimilarityIndex

BASELINE = "2c755f631766259d04c5d65da7ab3c0aa1dcdb5b"
V2 = "7457b6b98d43f97f5e732000ba8d432930d120b9"
REPO_ROOT = Path(__file__).resolve().parents[1]
SEED = 42
SOURCE = {
    "train": "19644360954006d06e9ad3df07bddb34f8535c081b831d48f604603c713ac167",
    "test": "3a719356a29b127fc54ef3c7f51a034db4bd105d5717215e8c85d2aa58d60667",
}


# Human judgments refer to original file row numbers in the fixed seed-42 samples.
VERDICTS = {
    "question_only": {
        "added_short": {
            "repeat": [
                (4163, 612), (2028, 19), (10375, 811), (4584, 487), (11175, 453),
                (10409, 892), (9537, 694), (5015, 240),
            ],
        },
        "kept": {
            "different_question": [(2289, 44), (1446, 870)],
            "repeat": [
                (11384, 529), (5903, 401), (4427, 480), (3930, 913), (11077, 543),
                (6503, 243), (1273, 737), (7653, 649), (10553, 940), (3331, 862),
                (10429, 480),
            ],
        },
        "context_rejected": {
            "different_question": [(376, 224), (10382, 958), (10689, 75), (123, 810)],
            "repeat": [
                (9035, 140), (9554, 636), (10959, 266), (7342, 687), (7508, 888),
                (5236, 342), (611, 495), (11006, 430), (2592, 906), (2596, 527),
                (5841, 504), (7866, 906), (7373, 111), (2406, 760), (8337, 889),
                (10978, 140), (5222, 690), (10156, 48), (5328, 673), (3332, 821),
            ],
            "variant": [(866, 213)],
        },
        "retrieval_missed": {
            "repeat": [(1895, 719)],
        },
    },
    "with_support": {
        "removed_passage": {
            "different_question": [(9844, 493)],
        },
        "kept": {
            "different_question": [
                (5818, 904), (5572, 945), (3916, 675), (2875, 240), (9807, 696),
                (1449, 306), (347, 988), (10993, 486), (5113, 638), (3242, 902),
                (5625, 91), (11589, 874), (7876, 102), (5640, 103), (5028, 552),
                (11443, 376),
            ],
            "repeat": [
                (5201, 869), (3141, 430), (11077, 543), (6492, 384), (163, 772),
                (3097, 740), (7452, 958), (10230, 922),
            ],
            "variant": [(6691, 84)],
        },
        "retrieval_missed": {
            "different_question": [(3078, 801)],
            "repeat": [(1895, 719), (11384, 529), (6900, 694)],
        },
        "context_rejected": {
            "different_question": [(376, 224)],
            "repeat": [(7342, 687)],
        },
    },
}


def read(root):
    data = {}
    for split, digest in SOURCE.items():
        path = root / f"{split}.parquet"
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("SciQ source does not match the pinned revision.")
        data[split] = parquet.read_table(path).to_pylist()
    return data


def project(rows, support):
    return [
        {"question": (row["support"].strip() + "\n\n" if support and row["support"].strip() else "")
                     + row["question"],
         "choices": "\n".join(f"{label}) {choice}" for label, choice in zip(
             "ABCD", sorted(row[k] for k in ("correct_answer", "distractor1", "distractor2", "distractor3")),
             strict=True,
         ))}
        for row in rows
    ]


def load_revision(revision):
    source = subprocess.check_output(
        ["git", "show", f"{revision}:evalproof/declared_input_similarity.py"], text=True,
        cwd=REPO_ROOT,
    )
    module = ModuleType(f"_sciq_frozen_{revision}")
    sys.modules[module.__name__] = module
    exec(compile(source, f"{revision}:declared_input_similarity.py", "exec"), module.__dict__)
    return module


def run_cli(algorithm, inputs):
    with TemporaryDirectory(prefix="evalproof-sciq-") as temp:
        root = Path(temp)
        for split, rows in inputs.items():
            with (root / f"{split}.jsonl").open("w", encoding="utf-8") as f:
                for row in rows:
                    f.write(json.dumps(row) + "\n")
        config = root / "config.json"
        config.write_text(json.dumps({
            "include": ["train.jsonl", "test.jsonl"],
            "similarity": {"declared_input_candidates": True},
            "artifacts": [
                {"path": f"{split}.jsonl", "split": split, "roles": [role],
                 "model_input": {"fields": ["question", "choices"]}}
                for split, role in (("train", "training_dataset"), ("test", "evaluation_dataset"))
            ],
        }), encoding="utf-8")
        output = root / "report.json"
        traced = {}
        original = SimilarityIndex.iter_pairs

        def trace(index, *args, **kwargs):
            for candidate in original(index, *args, **kwargs):
                a = candidate.metadata["source_metadata"]
                b = candidate.metadata["target_metadata"]
                coordinates = {a["path"]: a["row_number"], b["path"]: b["row_number"]}
                traced[coordinates["train.jsonl"], coordinates["test.jsonl"]] = candidate.jaccard_similarity
                yield candidate

        assess = algorithm.assess_declared_pair
        with (patch.object(SimilarityIndex, "iter_pairs", trace),
              patch.object(current, "assess_declared_pair", assess),
              patch.object(current, "VERSION", algorithm.VERSION),
              redirect_stdout(StringIO())):
            code = main(["scan", str(root), "--config", str(config), "--rules", RULE_ID,
                         "--json", "--output", str(output)])
        report = json.loads(output.read_text(encoding="utf-8"))
        if code != 0 or report["diagnostics"]:
            raise ValueError("The opt-in review run did not finish cleanly.")
    cov = report["scan"]["rule_coverage"][RULE_ID]
    assert cov["threshold"] == .65
    return traced, report["findings"], cov


def audit(data, with_support, old, new):
    inputs = {s: project(rows, with_support) for s, rows in data.items()}
    old_trace, old_groups, old_coverage = run_cli(old, inputs)
    new_trace, new_groups, new_coverage = run_cli(new, inputs)
    assert old_trace == new_trace
    rows = {s: [current.observe_declared_input(r["question"], r["choices"]) for r in values]
            for s, values in inputs.items()}
    judged = defaultdict(list)
    keep_old, keep_new = Counter(), Counter()
    for (train, test), score in sorted(new_trace.items()):
        left, right = rows["train"][train-1], rows["test"][test-1]
        was, _ = old.assess_declared_pair(left, right)
        now, ev = new.assess_declared_pair(left, right)
        keep_old[test] += int(was == "review")
        keep_new[test] += int(now == "review")
        category = (
            "added_short" if now == "review" and was != "review"
            else "removed_passage" if was == "review" and now != "review"
            else "kept" if now == "review"
            else "exact" if now == "exact_input"
            else "context_rejected"
        )
        judged[category].append({"train": train, "test": test, "jaccard": round(score, 5),
                                 "before": was, "after": now, **ev})
    assert {f["evidence"]["evaluation_row"]: f["evidence"]["overlap_count"] for f in old_groups} == dict(+keep_old)
    assert {f["evidence"]["evaluation_row"]: f["evidence"]["overlap_count"] for f in new_groups} == dict(+keep_new)

    rng = random.Random(SEED)
    samples = {k: rng.sample(v, min(25, len(v))) for k, v in sorted(judged.items())}
    exact, _ = exhaustive({s: [r.question if r is not None else "" for r in values] for s, values in rows.items()},
                          .65, include_equal=True)
    assert all(exact.get(pair) == score for pair, score in new_trace.items())
    miss = sorted(exact.keys() - new_trace.keys())
    samples["retrieval_missed"] = [
        {"train": a, "test": b, "jaccard": round(exact[a, b], 5),
         "after": new.assess_declared_pair(rows["train"][a-1], rows["test"][b-1])[0]}
        for a, b in rng.sample(miss, min(25, len(miss)))
    ]
    view = "with_support" if with_support else "question_only"
    human = apply_judgments(view, samples)
    return {
        "mode": view,
        "rows": {s: len(v) for s, v in rows.items()},
        "unobserved_rows": {s: sum(r is None for r in v) for s, v in rows.items()},
        "above_threshold_reference": len(exact), "lsh_trace": len(new_trace), "lsh_misses": len(miss),
        "findings_before": len(old_groups), "findings_after": len(new_groups),
        "review_pairs_before": sum(keep_old.values()), "review_pairs_after": sum(keep_new.values()),
        "coverage_before": old_coverage, "coverage_after": new_coverage,
        "counts": {k: len(v) for k, v in judged.items()}, "samples": samples,
        "human_verdicts": human,
        "identical_nonempty_passage_pairs": shared_support_pairs(data, exact, new_trace, judged)
        if with_support else [],
    }


def apply_judgments(view, samples):
    human = {}
    for bucket, groups in VERDICTS[view].items():
        labels = {pair: label for label, pairs in groups.items() for pair in pairs}
        rows = samples[bucket]
        if labels.keys() != {(row["train"], row["test"]) for row in rows}:
            raise ValueError(f"The reviewed {view}/{bucket} sample changed.")
        for row in rows:
            row["human_verdict"] = labels[row["train"], row["test"]]
        human[bucket] = Counter(labels.values())
    return human


def shared_support_pairs(data, exact, trace, judged):
    train_passages = defaultdict(list)
    for row, item in enumerate(data["train"], 1):
        text = item["support"].strip()
        if text:
            train_passages[text].append(row)
    status = {(r["train"], r["test"]): bucket for bucket, rows in judged.items() for r in rows}
    return [
        {"train": train, "test": test, "above_threshold": (train, test) in exact,
         "retrieved": (train, test) in trace, "outcome": status.get((train, test))}
        for test, item in enumerate(data["test"], 1)
        for train in train_passages.get(item["support"].strip(), ())
    ]


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory with pinned SciQ train/test Parquet files.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--view", choices=("both", "question_only", "with_support"), default="both")
    args = parser.parse_args()
    data = read(args.source)
    old, new = load_revision(BASELINE), load_revision(V2)
    result = []
    views = (False, True) if args.view == "both" else (args.view == "with_support",)
    for support in views:
        value = audit(data, support, old, new)
        result.append(value)
        print(json.dumps({k: v for k, v in value.items() if k not in ("samples", "coverage_before", "coverage_after")}),
              flush=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    cli()
