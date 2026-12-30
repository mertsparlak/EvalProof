"""Compare reported counts and verified exact split-input groups."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from evalproof.comparison import HASH, ID, InvalidReport, _count, _matches, _path, _require, _safe_text, comparison_report
from evalproof.rules.split_input_overlap import SPLIT_PAIRS, SplitInputOverlapRule


EXACT_RULE = SplitInputOverlapRule.id
REPRESENTATIVE_LIMIT = 10
GROUP_STATES = ("added", "no_longer_observed", "retained")
COVERAGE_REASONS = ("missing_split", "no_comparable_rows")


@dataclass
class SplitObservation:
    coverage: dict | None
    selections: dict
    groups: dict
    reasons: set


@dataclass(frozen=True)
class ScanReport:
    version: str
    counts: dict
    pairs: dict


def _direction(value):
    return next((pair for pair in SPLIT_PAIRS if value == list(pair)), None)


def _population(value):
    if value is None:
        return None
    _require(isinstance(value, dict))
    paths = value.get("artifacts")
    observed, total, comparable = (value.get(key) for key in ("observed_rows", "total_rows", "comparable_rows"))
    _require(isinstance(paths, list) and bool(paths) and _count(observed) and _count(comparable)
             and (total is None or _count(total)) and comparable <= observed and (total is None or observed <= total))
    paths = sorted(_path(path) for path in paths)
    _require(len(set(paths)) == len(paths))
    excluded = value.get("excluded")
    _require(isinstance(excluded, dict) and all(_count(count) for count in excluded.values()))
    return {"artifacts": paths, "observed_rows": observed, "total_rows": total,
            "comparable_rows": comparable, "has_exclusions": any(excluded.values())}


def _selection(value):
    if not isinstance(value, dict) or value.keys() - {"fields", "messages"}:
        return None
    fields, messages = value.get("fields"), value.get("messages")
    if not isinstance(fields, list) or not all(_safe_text(field) for field in fields) or len(set(fields)) != len(fields):
        return None
    if "messages" not in value:
        return (tuple(fields), None) if fields else None
    if not isinstance(messages, dict) or messages.keys() != {"field", "roles"}:
        return None
    name, roles = messages["field"], messages["roles"]
    if (not _safe_text(name) or name in fields or not isinstance(roles, list) or not roles
            or not all(_safe_text(role) for role in roles) or len(set(roles)) != len(roles)):
        return None
    return (tuple(fields), (name, tuple(roles)))


def _pair_observation(raw, model_inputs):
    status = raw.get("status")
    _require(status in ("applied", "partial", "not_applicable"))
    source, target = (_population(raw.get(side)) for side in ("source", "target"))
    rows, ratio = raw.get("affected_target_rows"), raw.get("affected_target_ratio")
    _require(_count(rows))
    if status == "not_applicable":
        _require(rows == 0 and ratio is None)
    else:
        _require(source and target and target["comparable_rows"] > 0 and rows <= target["comparable_rows"]
                 and type(ratio) in (int, float) and ratio == rows / target["comparable_rows"])
    coverage = {"status": status, "source": source, "target": target,
                "affected_target_rows": rows if status != "not_applicable" else None,
                "affected_target_ratio": ratio}
    if status == "not_applicable" and raw.get("reason") in COVERAGE_REASONS:
        coverage["reason"] = raw["reason"]
    result = SplitObservation(coverage, {}, {}, set())
    if status != "applied":
        result.reasons.add("coverage_not_applied")
        return result
    paths = source["artifacts"] + target["artifacts"]
    if (len(paths) != len(set(paths)) or any(
        population["has_exclusions"] or population["total_rows"] != population["observed_rows"]
        or population["comparable_rows"] != population["observed_rows"] or not population["comparable_rows"]
        for population in (source, target)
    )):
        result.reasons.add("incomplete_population")
    if not isinstance(model_inputs, dict):
        result.reasons.add("missing_model_input")
    else:
        for path in paths:
            selection = _selection(model_inputs.get(path))
            if selection is None:
                result.reasons.add("missing_model_input")
            else:
                result.selections[path] = selection
    return result


def _extract_pairs(coverage):
    pairs = {}
    if not isinstance(coverage, dict) or not isinstance(coverage.get("pairs"), list):
        return pairs
    for raw in coverage["pairs"]:
        direction = _direction(raw.get("splits")) if isinstance(raw, dict) else None
        if direction is None:
            continue
        if direction in pairs:
            pairs[direction] = SplitObservation(None, {}, {}, {"invalid_pair_coverage"})
            continue
        try:
            pairs[direction] = _pair_observation(raw, coverage.get("model_inputs"))
        except InvalidReport:
            pairs[direction] = SplitObservation(None, {}, {}, {"invalid_pair_coverage"})
    return pairs


def parse_scan(envelope, version):
    scan, findings = envelope["scan"], envelope.get("findings")
    rules = scan.get("rules")
    _require(scan.get("root") == "." and isinstance(rules, dict) and isinstance(findings, list),
             "Scan is missing its active rules or findings.")
    ids = rules.get("ids")
    _require(isinstance(ids, list) and all(_matches(ID, rule) for rule in ids) and len(set(ids)) == len(ids),
             "Invalid scan active rule IDs.")
    counts = dict.fromkeys(ids, 0)
    coverage = scan.get("rule_coverage")
    pairs = _extract_pairs(coverage.get(EXACT_RULE)) if isinstance(coverage, dict) and EXACT_RULE in counts else {}
    unknown_group_direction = False
    for finding in findings:
        _require(isinstance(finding, dict) and _matches(ID, finding.get("rule_id")) and finding["rule_id"] in counts,
                 "Scan finding does not identify an active rule.")
        rule = finding["rule_id"]
        counts[rule] += 1
        if rule != EXACT_RULE:
            continue
        evidence = finding.get("evidence")
        direction = _direction(evidence.get("splits")) if isinstance(evidence, dict) else None
        if direction is None or direction not in pairs:
            unknown_group_direction = True
            continue
        pair = pairs[direction]
        digest, rows = evidence.get("input_hash"), evidence.get("affected_target_rows")
        fingerprint = finding.get("fingerprint")
        if (not _matches(HASH, digest) or not _matches(HASH, fingerprint) or not _count(rows)
                or not rows or digest in pair.groups):
            pair.reasons.add("invalid_group_evidence")
            continue
        pair.groups[digest] = {"finding_fingerprint": fingerprint, "affected_target_rows": rows}
    for pair in pairs.values():
        if unknown_group_direction:
            pair.reasons.add("invalid_group_evidence")
        if pair.coverage and pair.coverage["status"] == "applied":
            if sum(group["affected_target_rows"] for group in pair.groups.values()) != pair.coverage["affected_target_rows"]:
                pair.reasons.add("group_count_mismatch")
    return ScanReport(version, counts, pairs)


def _comparison_side(report, direction, side, reasons):
    if EXACT_RULE not in report.counts:
        reasons.add(f"{side}_rule_inactive")
        return None
    pair = report.pairs.get(direction)
    if pair is None:
        reasons.add(f"{side}_missing_pair_coverage")
    else:
        reasons.update(f"{side}_{reason}" for reason in pair.reasons)
    return pair


def _impact_changes(left, right):
    counts = dict.fromkeys(GROUP_STATES, 0)
    samples = defaultdict(list)
    changed = 0
    for digest in sorted(left.keys() | right.keys()):
        before, after = left.get(digest), right.get(digest)
        state = "retained" if before and after else "no_longer_observed" if before else "added"
        counts[state] += 1
        if state == "retained" and before["affected_target_rows"] != after["affected_target_rows"]:
            changed += 1
        if len(samples[state]) < REPRESENTATIVE_LIMIT:
            samples[state].append({"baseline": before, "candidate": after})
    return {"counts": counts, "retained_impact_changed": changed,
            "representatives": {state: samples[state] for state in GROUP_STATES}}


def _compare_pair(baseline, candidate, direction):
    reasons = set()
    left = _comparison_side(baseline, direction, "baseline", reasons)
    right = _comparison_side(candidate, direction, "candidate", reasons)
    if baseline.version != candidate.version:
        reasons.add("tool_version_mismatch")
    if not reasons:
        if any(left.coverage[side]["artifacts"] != right.coverage[side]["artifacts"] for side in ("source", "target")):
            reasons.add("artifact_scope_mismatch")
        elif left.selections != right.selections:
            reasons.add("model_input_mismatch")

    before, after = (item.coverage if item else None for item in (left, right))
    return {
        "type": "split_pair", "rule_id": EXACT_RULE, "splits": list(direction),
        "status": "not_comparable" if reasons else "comparable", "reasons": sorted(reasons),
        "baseline": before, "candidate": after,
        "delta": None if reasons else {
            key: after[key] - before[key] for key in ("affected_target_rows", "affected_target_ratio")
        },
        "groups": None if reasons else _impact_changes(left.groups, right.groups),
    }


def compare_scans(baseline, candidate):
    rules = baseline.counts.keys() | candidate.counts.keys()
    observations = [{"type": "rule_observation", "rule_id": rule, "status": "observed_only",
                     "baseline": baseline.counts.get(rule), "candidate": candidate.counts.get(rule)}
                    for rule in sorted(rules)]
    pairs = [_compare_pair(baseline, candidate, pair) for pair in sorted(SPLIT_PAIRS)] if EXACT_RULE in rules else []
    summary = {"rule_observation": {"observed_only": len(observations)},
               "split_pair": dict(sorted(Counter(pair["status"] for pair in pairs).items()))}
    return comparison_report("scan", baseline.version, candidate.version, summary, observations + pairs)
