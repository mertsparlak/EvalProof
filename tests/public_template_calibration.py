"""Run the pinned Super-NaturalInstructions calibration against the offline CLI."""

import argparse
from collections import Counter
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import random
import re
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from near_duplicate_calibration import RULE, dump_json, findings_by_target, load_json, score_panel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evalproof.cli import main
from evalproof.similarity import SimilarityIndex
from evalproof.template_similarity import CONTENT, REVIEW, TEMPLATE

SEED = 42
# allenai/natural-instructions at 55a365637381ce7f3748fa2eac7aef1a113bbb82
TASKS = {
    "task1293_kilt_tasks_hotpotqa_question_answering.json":
        "cfe0c5357d817de4ad0b29d0572d9c3c7f2ae1db1d8801b60eda203a9c364da3",
    "task1541_agnews_classification.json":
        "d074eb97f3f73b090ee1af8a01b64101862f25a34bbde737ee2731fae0f8dc3b",
    "task379_agnews_topic_classification.json":
        "874af29bc6ed354967e9752772f9fac70083c19c1ea37a087de4b0f1c9a3a51a",
    "task381_boolq_question_generation.json":
        "3c2fbf58ac316e630fc4cee641eb6f8b84f9297df09d49d6c0d64e7bea399e2f",
    "task629_dbpedia_14_classification.json":
        "96839e630af1e9031b19fe600545f1d10dea490c469c661efd0b999e0fe00cab",
    "task630_dbpedia_14_classification.json":
        "3c2a265ee7c13cea2e372d6d83e20eec1f7067e1fa4fb21ce583117785636bff",
}
# Human input review found that these two instances repeat a source passage
# with conflicting titles. Different upstream record IDs are not enough.
SHARED_SOURCE_PASSAGE = frozenset((
    "task630-09a68e8f02b942e7918c32bec7df818a",
    "task630-60603405c0cc482bac522f43e7926d3c",
))


def render(task, payload, task_name=False):
    # Zero extra code from the upstream renderer is executed.
    definition = task["Definition"][0].strip()
    demos = "\n\n".join(
        f"Example {i}. Input: {example['input'].strip()}\nOutput: {example['output'].strip()}"
        for i, example in enumerate(task["Positive Examples"])
    )
    name = f"{task['name']}\n" if task_name else ""
    return f"{name}Definition: {definition}\n\n{demos}\n\nInput: {payload}\nOutput:"


def words(text):
    return len(re.findall(r"\w+", text))


def baseline(a, b):
    index = SimilarityIndex()
    index.add_item("train", a)
    index.add_item("holdout", b)
    return next(index.iter_pairs(exclude_exact=True), None)


def build(source):
    rng = random.Random(SEED)
    records = {TEMPLATE: [], CONTENT: [], REVIEW: []}
    rejected = Counter()
    excluded_shared_passage = 0
    quotas = {TEMPLATE: 26, CONTENT: 12, REVIEW: 12}
    for name, expected_hash in TASKS.items():
        path = source / name
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected_hash:
            raise ValueError(f"Unexpected source checksum for {name}.")
        task = json.loads(data)
        task["name"] = path.stem
        candidates = list(task["Instances"])
        rng.shuffle(candidates)
        local = Counter()
        for l, r in zip(candidates[::2], candidates[1::2]):
            if local[TEMPLATE] >= 5 or len(records[TEMPLATE]) >= quotas[TEMPLATE]:
                break
            a, b = l["input"].strip(), r["input"].strip()
            # Different source inputs and targets are required before manual input review.
            if l["output"] == r["output"] or a == b or min(words(a), words(b)) < 12:
                continue
            if {l["id"], r["id"]} == SHARED_SOURCE_PASSAGE:
                excluded_shared_passage += 1
                continue
            pair = baseline(render(task, a), render(task, b))
            if pair is None:
                rejected[TEMPLATE] += 1
                continue
            records[TEMPLATE].append([path.stem, l["id"], r["id"], "distinct_native", a, b,
                                      render(task, a), render(task, b), pair.jaccard_similarity])
            local[TEMPLATE] += 1

        for s in candidates:
            if local[CONTENT] >= 2 or len(records[CONTENT]) >= quotas[CONTENT]:
                break
            a = s["input"].strip()
            if words(a) < 20 or len(a) > 2500:
                continue
            preface = local[CONTENT] == 1
            b = "Example: " + a if preface else a
            pair = baseline(render(task, a), render(task, b, task_name=True))
            if pair is None:
                rejected[CONTENT] += 1
                continue
            records[CONTENT].append([path.stem, s["id"], s["id"], "same_with_preface" if preface else "same",
                                     a, b, render(task, a), render(task, b, task_name=True), pair.jaccard_similarity])
            local[CONTENT] += 1

        for s in candidates:
            if local[REVIEW] >= 2 or len(records[REVIEW]) >= quotas[REVIEW]:
                break
            a = s["input"].strip()
            if words(a) < 20 or len(a) > 2500:
                continue
            if local[REVIEW] == 0:
                b = re.sub(r"\b[0-9]+\b", lambda match: "99" if match[0] != "99" else "98", a, count=1)
                if b == a:
                    continue
                declared_b, variant = b, "numeric_edit"
            else:
                b = a
                declared_b, variant = None, "explicit_input_missing"
            pair = baseline(render(task, a), render(task, b, task_name=True))
            if pair is None:
                rejected[REVIEW] += 1
                continue
            records[REVIEW].append([path.stem, s["id"], s["id"], variant,
                                    a, declared_b, render(task, a), render(task, b, task_name=True),
                                    pair.jaccard_similarity])
            local[REVIEW] += 1
        if all(len(records[k]) == n for k, n in quotas.items()):
            break
    if {k: len(v) for k, v in records.items()} != quotas:
        raise ValueError("The fixed public source did not supply the complete cohort.")
    panel = []
    for expected, cases in records.items():
        for task, left, right, variant, a, b, prompt_a, prompt_b, score in cases:
            panel.append(dict(id=len(panel) + 1, expected=expected, task=task, variant=variant, upstream_ids=[left, right],
                              train=dict(prompt=prompt_a, payload=a), holdout=dict(prompt=prompt_b, payload=b),
                              legacy_score=score))
    return panel, {"expected": Counter(case["expected"] for case in panel),
            "variants": Counter(case["variant"] for case in panel), "baseline_misses_before_fill": rejected,
            "excluded_shared_passage": excluded_shared_passage,
            "tasks": sorted({case["task"] for case in panel})}


def config(enabled):
    return {
        "include": ["train.jsonl", "test.jsonl"],
        "similarity": {"focus_fields": ["prompt"], "template_aware": enabled},
        "artifacts": [
            {"path": f"{part}.jsonl", "roles": [role], "split": part, "model_input": {"fields": ["payload"]}}
            for part, role in (("train", "training_dataset"), ("test", "evaluation_dataset"))
        ],
    }


def scan(root, enabled):
    cfg = root / "config.json"
    report = root / "report.json"
    dump_json(cfg, config(enabled))
    start = perf_counter()
    with redirect_stdout(StringIO()):
        exit_code = main(["scan", str(root), "--rules", RULE, "--config", str(cfg),
                          "--json", "--output", str(report), "--fail-on", "high"])
    result = load_json(report)
    if result["diagnostics"]:
        raise ValueError("Unexpected scan diagnostics in the public calibration.")
    return exit_code, result, perf_counter() - start


def stage(root, train, test):
    root.mkdir(exist_ok=True)
    for part, rows in (("train", train), ("test", test)):
        (root / f"{part}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def run_calibration(work, panel):
    out = []
    elapsed = Counter()
    for case in panel:
        root = work / f"case-{case['id']:02}"
        stage(root, [case["train"]], [case["holdout"]])
        for enabled in (False, True):
            code, report, duration = scan(root, enabled)
            elapsed["opt_in" if enabled else "legacy"] += duration
            assert len(report["findings"]) == 1, (case["id"], enabled, code)
            finding = report["findings"][0]
            ev = finding["evidence"]
            assert ev["overlap_count"] == 1
            assert ev["similarity_score"] == round(case["legacy_score"], 4)
            if not enabled:
                assert code == 1 and "near_duplicate_kind" not in ev
                continue
            assert code == (1 if finding["severity"] == "high" else 0)
            assert all(payload not in json.dumps(finding, ensure_ascii=False)
                       for payload in (case["train"]["payload"], case["holdout"]["payload"]) if payload)
            out.append({"id": case["id"], "expected": case["expected"], "actual": ev["near_duplicate_kind"],
                        "severity": finding["severity"], "exit": code})
    result = score_panel(out)
    return dict(result, elapsed=elapsed, details=out)


def run_native_smoke(source, work, panel):
    taken = {}
    for case in panel:
        taken.setdefault(case["task"], set()).update(case["upstream_ids"])
    rng = random.Random(43)
    train, test = [], []
    for task, excluded in sorted(taken.items()):
        data = load_json(source / f"{task}.json")
        rows = rng.sample([v for v in data["Instances"] if v["id"] not in excluded], 60)
        for n, instance in enumerate(rows):
            payload = instance["input"].strip()
            row = {"payload": payload, "prompt": render(data, payload)}
            (train if n < 30 else test).append(row)
    project = work / "native-multi-task"
    stage(project, train, test)
    scans = [scan(project, mode) for mode in (False, True)]
    baseline, opted_in = [findings_by_target(report) for _, report, _ in scans]
    assert baseline.keys() == opted_in.keys()
    for key in baseline:
        assert baseline[key]["evidence"]["overlap_count"] == opted_in[key]["evidence"]["overlap_count"]
    coverage = scans[1][1]["scan"]["rule_coverage"][RULE]
    best = Counter(f["evidence"]["near_duplicate_kind"] for f in opted_in.values())
    return dict(train=len(train), holdout=len(test), groups=len(baseline), kinds=best, coverage=coverage,
                  candidate_matches=sum(f["evidence"]["overlap_count"] for f in baseline.values()),
                  seconds=[round(duration, 3) for _, _, duration in scans])


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing the six pinned source JSON files.")
    parser.add_argument("--output", type=Path, required=True, help="Where to write the local calibration report.")
    args = parser.parse_args()
    panel, construction = build(args.source)
    with TemporaryDirectory(prefix="evalproof-public-calibration-") as temp:
        calibration = run_calibration(Path(temp), panel)
        native = run_native_smoke(args.source, Path(temp), panel)
    dump_json(args.output, {"construction": construction, "calibration": calibration, "native_smoke": native})
    print(json.dumps({"construction": construction, "gates": calibration["gates"],
                      "transitions": calibration["transitions"], "native_smoke": native}, sort_keys=True))
    return 0 if all(calibration["gates"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(cli())
