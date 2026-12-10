"""Offline template classifier calibration. Run against a private frozen audit directory."""

import argparse
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sys
import time

from near_duplicate_calibration import dump_json, findings_by_target, load_json, score_panel


TEMPLATE = "shared_template"
CONTENT = "content_overlap_candidate"
REVIEW = "needs_review"
PRIORITY = (CONTENT, REVIEW, TEMPLATE)
WINDOW = 8
MIN_SPAN = 16
TRAIN_SUPPORT = 20
MAX_CHARS = 16_384
MAX_TOKENS = 1_024
MAX_WINDOWS = 100_000
TOKEN = re.compile(r"\w+|[^\w\s]")
SYMBOLS = frozenset("=<>!&|+*/%^~")


def words(tokens):
    return sum(token[0].isalnum() or token[0] == "_" for token in tokens)


@lru_cache(maxsize=1024)
def observe(text):
    if not text or len(text) > MAX_CHARS:
        return ()
    tokens = tuple(TOKEN.findall(text))
    return tokens if len(tokens) <= MAX_TOKENS else ()


def windows(tokens):
    return {tokens[i:i + WINDOW] for i in range(len(tokens) - WINDOW + 1)}


def count_training_support(texts, wanted):
    counts = Counter()
    seen = set()
    for text in texts:
        tokens = observe(text)
        if len(tokens) < WINDOW:
            continue
        digest = hashlib.sha256("\x00".join(tokens).encode("utf-8")).digest()
        if digest not in seen:
            seen.add(digest)
            counts.update(windows(tokens).intersection(wanted))
    return counts


def shared_mask(a, blocks, frequent):
    masks = [set(), set()]
    for i, j, span in blocks:
        if span < MIN_SPAN:
            continue
        start = None
        for k in range(i, i + span - WINDOW + 2):
            if k <= i + span - WINDOW and a[k:k + WINDOW] in frequent:
                if start is None:
                    start = k
            elif start is not None:
                end = k + WINDOW - 1
                if end - start >= MIN_SPAN:
                    masks[0].update(range(start, end))
                    masks[1].update(range(j + start - i, j + end - i))
                start = None
    return masks


def residual(tokens, mask):
    return [token for pos, token in enumerate(tokens) if pos not in mask], [
        pos for pos in range(len(tokens)) if pos not in mask
    ]


def longest_anchor(data, positions, blocks):
    longest = 0
    for i, j, size in blocks:
        length = 0
        for offset in range(size):
            if offset and any(p[start + offset] != p[start + offset - 1] + 1
                              for p, start in zip(positions, (i, j))):
                length = 0
            length += words((data[i + offset],))
            longest = max(longest, length)
    return longest


def pair_evidence(a, b, frequent):
    if not a or not b:
        return {"reason": "observation_unavailable"}
    whole = SequenceMatcher(None, a, b, autojunk=False)
    masks = shared_mask(a, whole.get_matching_blocks(), frequent)
    (left, left_pos), (right, right_pos) = [residual(tokens, mask) for tokens, mask in zip((a, b), masks)]
    matcher = SequenceMatcher(None, left, right, autojunk=False)
    blocks = matcher.get_matching_blocks()
    edits = [(left[i:k], right[j:l]) for tag, i, k, j, l in matcher.get_opcodes() if tag != "equal"]
    a_diff = [token for a_edit, _ in edits for token in a_edit]
    b_diff = [token for _, b_edit in edits for token in b_edit]

    def significant(tokens):
        return [token for token in tokens if token in SYMBOLS or any(c.isdecimal() for c in token)]

    return {
        "template_ratio": min(len(mask) / len(tokens) for mask, tokens in zip(masks, (a, b))),
        "residual_score": matcher.ratio() if left and right else None,
        "residual_words": [words(left), words(right)],
        "longest_anchor_words": longest_anchor(left, (left_pos, right_pos), blocks),
        "distinct_words": [words(a_diff), words(b_diff)],
        "structured_edit": significant(a_diff) != significant(b_diff),
    }


def classify(evidence, long_anchor=False, min_content_words=12):
    if "reason" in evidence:
        return REVIEW, evidence["reason"]
    length = min(evidence["residual_words"])
    score = evidence["residual_score"]
    if length < 12:
        return REVIEW, "insufficient_residual"
    if evidence["template_ratio"] >= .5 and score <= .5 and min(evidence["distinct_words"]) >= 4:
        return TEMPLATE, "frequent_shared_block_and_divergent_residual"
    if evidence["structured_edit"]:
        return REVIEW, "unresolved_structured_edit"
    anchor = evidence["longest_anchor_words"]
    if length >= min_content_words and (
        (score >= .85 and anchor >= 8) or (long_anchor and score >= .72 and anchor >= 24)
    ):
        return CONTENT, "substantial_ordered_residual_overlap"
    return REVIEW, "inconclusive_residual"


def summarize_pairs(pairs, *, long_anchor, min_content_words):
    classified = []
    representatives = {}
    counts = Counter()
    for pair in pairs:
        kind, reason = classify(pair, long_anchor=long_anchor, min_content_words=min_content_words)
        observation = {**pair, "kind": kind, "reason": reason}
        classified.append(observation)
        counts[kind] += 1
        previous = representatives.get(kind)
        if previous is None or (-pair["score"], pair["row"]) < (-previous["score"], previous["row"]):
            representatives[kind] = observation
    kind = next(kind for kind in PRIORITY if counts[kind])
    return {"actual": kind, "severity": "high" if kind == CONTENT else "medium",
            "counts": counts, "representatives": representatives, "pairs": classified}


def projection_reader(path, config, requested=None):
    from evalproof.similarity import extract_target_similarity_text

    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            if requested is None or number in requested:
                yield number, extract_target_similarity_text(json.loads(line), config)


def replay(audit, config, records):
    """Rebuild only the bands intersecting the frozen holdouts, with the scanner's bucket cap."""
    from evalproof.similarity import PairCoverage, SimilarityIndex, compute_exact_jaccard, normalize_similarity_text

    baseline = findings_by_target(load_json(audit / "near-report.json"))
    cfg = config.similarity
    index = SimilarityIndex(cfg.shingle_size, cfg.num_hashes, cfg.bands, cfg.threshold)
    bucket_limit = PairCoverage().max_bucket_size
    requested = defaultdict(set)
    for record in records:
        requested[record["path"]].add(record["row"])

    def band_keys(normalized):
        # This is the signature path used by SimilarityIndex.add_item.
        signature, _ = (index._cached_signature(normalized) if len(normalized) <= 4096
                        else index._make_signature(normalized))
        return {(n, key) for n, (_, key) in enumerate(index._band_keys(signature))}

    targets = {}
    wanted = set()
    for path, rows in requested.items():
        for row, text in projection_reader(audit / "data" / path, cfg, rows):
            normalized = normalize_similarity_text(text)
            keys = band_keys(normalized)
            targets[path, row] = (normalized, keys)
            wanted.update(keys)

    support = Counter()
    members = defaultdict(list)
    for path in ("train.jsonl", "test.jsonl", "validation.jsonl"):
        for row, text in projection_reader(audit / "data" / path, cfg):
            if not text:
                continue
            normalized = normalize_similarity_text(text)
            for key in band_keys(normalized) & wanted:
                support[key] += 1
                if path == "train.jsonl" and support[key] <= bucket_limit:
                    members[key].append((row, normalized))

    result = []
    for record in records:
        key = (record["path"], record["row"])
        normalized, keys = targets[key]
        holdout_shingles = index._item_shingles(normalized)
        seen = set()
        pairs = {}
        for band in keys:
            if support[band] > bucket_limit:
                continue
            for row, train in members[band]:
                if row in seen or train == normalized:
                    continue
                seen.add(row)
                score = compute_exact_jaccard(holdout_shingles, index._item_shingles(train))
                if cfg.threshold <= score < 1:
                    pairs[row] = round(score, 4)
        visible = baseline[key]["evidence"]["matched_training_records"]
        if (len(pairs) != record["candidate_count"] or max(pairs.values(), default=0) != record["legacy_score"]
                or any(p["path"] != "train.jsonl" or pairs.get(p["row"]) != p["similarity_score"] for p in visible)):
            raise ValueError(f"Candidate replay drifted for case {record['id']}.")
        result.append({"id": record["id"], "path": key[0], "row": key[1],
                       "matches": [{"row": row, "score": score} for row, score in sorted(pairs.items())]})
    return result


def run(audit, cfg):
    start = time.perf_counter()
    panel = load_json(audit / "panel-455.json")
    manifest = {case["id"]: case for case in load_json(audit / "calibration-50.json")["records"]}
    if [case["id"] for case in panel] != list(manifest):
        raise ValueError("The replayed holdouts must match the complete frozen panel.")
    expected = defaultdict(set)
    for case in panel:
        expected[case["path"]].add(case["row"])
        expected["train.jsonl"].update(pair["row"] for pair in case["matches"])
    tokens = {(path, row): observe(text)
              for path, requested in sorted(expected.items())
              for row, text in projection_reader(audit / "data" / path, cfg.similarity, requested)}
    sets = {key: windows(value) for key, value in tokens.items()}
    pair_windows = set()
    for case in panel:
        for pair in case["matches"]:
            pair_windows.update(sets[(case["path"], case["row"])] & sets[("train.jsonl", pair["row"])])
            if len(pair_windows) > MAX_WINDOWS:
                raise ValueError("Calibration exceeded the observation window budget.")
    support = count_training_support(
        (text for _, text in projection_reader(audit / "data" / "train.jsonl", cfg.similarity)), pair_windows
    )
    frequent = {key for key, count in support.items() if count >= TRAIN_SUPPORT}
    results = {}
    observations = {}
    for case in panel:
        baseline = manifest[case["id"]]
        if (baseline["row"] != case["row"] or baseline["path"] != case["path"]
                or len(case["matches"]) != baseline["candidate_count"]
                or max(pair["score"] for pair in case["matches"]) != baseline["legacy_score"]):
            raise ValueError("Candidate replay does not match the full pinned panel.")
        holdout = tokens[(case["path"], case["row"])]
        observations[case["id"]] = [
            {**pair, **pair_evidence(tokens[("train.jsonl", pair["row"])], holdout, frequent)}
            for pair in case["matches"]
        ]

    for mode, long_anchor, min_content_words in (
        ("initial", False, 12), ("long_anchor", True, 12), ("long_anchor_min_20", True, 20),
    ):
        rows = [
            {"id": case_id, "expected": manifest[case_id]["expected"], **summarize_pairs(
                pairs, long_anchor=long_anchor, min_content_words=min_content_words)}
            for case_id, pairs in observations.items()
        ]
        results[mode] = {**score_panel(rows), "details": rows}
    threshold_only = {
        str(threshold): Counter(case["expected"] for case in manifest.values() if case["legacy_score"] >= threshold)
        for threshold in (.85, .90, .92, .95, .97, .98)
    }
    return {"threshold_only": threshold_only, "models": results,
            "wanted_windows": len(pair_windows), "frequent_windows": len(frequent),
            "seconds": round(time.perf_counter() - start, 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--replay", action="store_true", help="Rebuild and verify the full 455 candidate panel.")
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from evalproof.config import load_config

    cfg = load_config(str(args.audit / "data"), str(args.audit / "config.json"))
    if args.replay:
        rows = load_json(args.audit / "calibration-50.json")["records"]
        dump_json(args.audit / "panel-455.json", replay(args.audit, cfg, rows))
    result = run(args.audit, cfg)
    dump_json(args.audit / "template-experiment.json", result)
    for model in result["models"].values():
        model.pop("details")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
