"""Manual scanner benchmark. Run from the checkout with Python and psutil."""

import argparse
from collections import Counter
import hashlib
from itertools import combinations
import json
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import time


RULES = {
    "exact": "contamination.train_eval_overlap",
    "cross": "contamination.train_eval_near_duplicate",
    "train": "contamination.duplicate_train_near_duplicate",
}
SEED = 42


def worker(checkout, metrics_path, cli_arguments):
    sys.path.insert(0, str(Path(checkout).resolve()))
    from evalproof import similarity
    from evalproof.cli import main

    timings = Counter()
    skipped = Counter()
    minhash = similarity.compute_minhash_signature
    jaccard = similarity.compute_exact_jaccard
    all_pairs = similarity.SimilarityIndex.find_all_pairs

    def time_minhash(*args, **kwargs):
        start = time.perf_counter()
        value = minhash(*args, **kwargs)
        timings["signature_seconds"] += time.perf_counter() - start
        return value

    def time_jaccard(*args, **kwargs):
        start = time.perf_counter()
        value = jaccard(*args, **kwargs)
        timings["verification_seconds"] += time.perf_counter() - start
        timings["verified_pairs"] += 1
        return value

    def inspect_legacy_buckets(index, *args, **kwargs):
        result = all_pairs(index, *args, **kwargs)
        limit = kwargs.get("max_bucket_size", 100)
        for members in getattr(index, "lsh_buckets", {}).values():
            if len(members) > limit:
                skipped[len(members)] += 1
        return result

    similarity.compute_minhash_signature = time_minhash
    similarity.compute_exact_jaccard = time_jaccard
    similarity.SimilarityIndex.find_all_pairs = inspect_legacy_buckets
    code = main(cli_arguments)
    Path(metrics_path).write_text(json.dumps({
        "signature_seconds": round(timings["signature_seconds"], 2),
        "verification_seconds": round(timings["verification_seconds"], 2),
        "verified_pairs": timings["verified_pairs"],
        "legacy_skipped_bucket_sizes": dict(sorted(skipped.items())),
    }), encoding="utf-8")
    return code


def make_project(root, rows, dense):
    rng = random.Random(SEED)
    split_at = rows * 4 // 5
    with (root / "train.jsonl").open("w", encoding="utf-8") as train, (
        root / "test.jsonl"
    ).open("w", encoding="utf-8") as test:
        for index in range(rows):
            digest = hashlib.sha256(rng.randbytes(16)).hexdigest()
            prompt = " ".join(digest[i:i + 6] for i in range(0, 36, 6))
            if dense:
                if index % 5 == 0:
                    prompt = "short"
                elif index % 5 < 4:
                    prompt = f"The recurring template asks about category {index % 257:03d}."
            if index in (0, rows - 1):
                prompt = "shared exact comparison sentinel"
            output = train if index < split_at else test
            row_id = 0 if index == rows - 1 else index
            output.write(json.dumps({"id": row_id, "prompt": prompt}) + "\n")


def oracle():
    from evalproof.similarity import SimilarityIndex, compute_exact_jaccard, extract_shingles

    prompts = [
        "A shared phrase about a reference check with stable wording version one",
        "A shared phrase about a reference check with stable wording version two",
        "Independent words cover an unrelated example.",
        "Independent words cover an unrelated example!",
        "This is an independent example about paper.",
        "The reference check is about a phrase with stable wording version one.",
    ]
    index = SimilarityIndex(threshold=0.85)
    shingles = {}
    for number, prompt in enumerate(prompts):
        key = str(number)
        index.add_item(key, prompt)
        shingles[key] = extract_shingles(prompt)
    expected = {pair for pair in combinations(shingles, 2)
                if compute_exact_jaccard(*(shingles[key] for key in pair)) >= 0.85}
    actual = {(match.source_id, match.target_id) for match in index.find_all_pairs()}
    assert actual <= expected
    assert expected
    return {"precision": [len(actual & expected), len(actual)], "recall": [len(actual & expected), len(expected)]}


def measure(root, scratch, rows, workload, mode, checkout, timeout):
    import psutil

    output = scratch / "report.json"
    config = scratch / "benchmark.json"
    metrics = scratch / "worker.json"
    config.write_text(json.dumps({
        "limits": {"max_file_mb": 2048, "max_rows_per_artifact": rows},
        "similarity": {"enabled": mode != "exact"},
        "include": ["train.jsonl", "validation.jsonl", "test.jsonl"],
    }), encoding="utf-8")
    output.unlink(missing_ok=True)
    metrics.unlink(missing_ok=True)
    start = time.perf_counter()
    process = psutil.Popen(
        [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(checkout), str(metrics),
         "scan", str(root), "--config", str(config),
         "--rules", RULES[mode], "--json", "--output", str(output)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    peak = disk = 0
    stop_reason = None
    try:
        while process.poll() is None:
            try:
                memory = process.memory_info()
            except psutil.NoSuchProcess:
                break
            peak = max(peak, getattr(memory, "peak_wset", memory.rss))
            disk = max(disk, sum(file.stat().st_size for file in scratch.glob("*") if file.is_file()))
            if peak > 5 * 1024**3:
                stop_reason = "memory"
                break
            if time.perf_counter() - start > timeout:
                stop_reason = "timeout"
                break
            time.sleep(0.08)
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
    _, stderr = process.communicate()
    stopped = stop_reason is not None
    if not stopped and process.returncode not in (0, 1):
        raise RuntimeError(stderr.decode(errors="replace"))
    report = json.loads(output.read_text(encoding="utf-8")) if not stopped else {}
    disk = max(disk, sum(file.stat().st_size for file in scratch.glob("*") if file.is_file()))
    indexed = sum(item["rows_indexed"] for item in report.get("scan", {}).get("artifacts", []))
    if not stopped:
        assert indexed == rows
        assert not report["diagnostics"]
    return {
        "rows": rows, "workload": workload, "mode": mode, "seconds": round(time.perf_counter() - start, 2),
        "peak_mib": round(peak / 1024**2, 1), "scratch_mib": round(disk / 1024**2, 2),
        "stopped": stopped, "stop_reason": stop_reason, "indexed": indexed, "findings": len(report.get("findings", [])),
        "findings_sha256": (
            hashlib.sha256(json.dumps(report["findings"], sort_keys=True).encode("utf-8")).hexdigest()
            if not stopped else None
        ),
        "rule_coverage": report.get("scan", {}).get("rule_coverage", {}).get(RULES[mode]),
        "phases": json.loads(metrics.read_text(encoding="utf-8")) if metrics.exists() else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, nargs="+", default=[100000, 250000])
    parser.add_argument("--workloads", nargs="+", choices=["diverse", "dense"], default=["diverse", "dense"])
    parser.add_argument("--modes", nargs="+", choices=list(RULES), default=list(RULES))
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=300, help="Per-run time limit in seconds.")
    parser.add_argument("--checkout", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--real-root", type=Path, help="Existing local dataset root. Provide one expected total in --rows.")
    parser.add_argument("--oracle-only", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.checkout.resolve()))
    print(json.dumps({"python": platform.python_version(), "platform": platform.system(),
                      "seed": SEED, "oracle": oracle()}), flush=True)
    if args.oracle_only:
        return
    with tempfile.TemporaryDirectory(prefix="evalproof-benchmark-") as folder:
        if args.real_root is not None:
            if len(args.rows) != 1:
                parser.error("--real-root requires one expected total in --rows")
            for mode in args.modes:
                for _ in range(args.repeats):
                    print(json.dumps(measure(args.real_root, Path(folder), args.rows[0], "real", mode, args.checkout, args.timeout)),
                          flush=True)
            return
        root = Path(folder) / "project"
        root.mkdir()
        for rows in args.rows:
            for workload in args.workloads:
                make_project(root, rows, workload == "dense")
                for mode in args.modes:
                    for _ in range(args.repeats):
                        print(json.dumps(measure(root, root.parent, rows, workload, mode, args.checkout, args.timeout)), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        raise SystemExit(worker(sys.argv[2], sys.argv[3], sys.argv[4:]))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
