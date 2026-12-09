"""Detect exact overlap of configured input projections across dataset splits."""

from collections import Counter, defaultdict

from evalproof.config import DATASET_SCHEMA_ROLES
from evalproof.finding import Finding, Location
from evalproof.rule_engine import Rule
from evalproof.rules._evidence import cap_evidence_items


SPLIT_PAIRS = (("train", "validation"), ("train", "test"), ("validation", "test"))


def comparable_splits(ctx, hashes, exclusions, configured):
    coverage = {item["path"]: item for item in ctx.project_index.get_artifact_coverage([])}
    splits = defaultdict(list)
    for item in sorted(ctx.config.artifacts, key=lambda artifact: artifact.path):
        if item.split:
            splits[item.split].append(item)

    populations, groups = {}, {}
    for split, artifacts in splits.items():
        by_hash = defaultdict(list)
        excluded = Counter()
        observed = 0
        complete = True
        for artifact in artifacts:
            path = artifact.path
            item = coverage.get(path)
            if item is None or item["rows_indexed"] is None:
                excluded["unindexed_artifacts"] += 1
                complete = False
                continue
            observed += item["rows_indexed"] + item["rows_rejected"]
            excluded["row_parse_failed"] += item["rows_rejected"]
            if item["truncated"]:
                excluded["truncated_artifacts"] += 1
                complete = False
            if not configured(artifact):
                excluded["unconfigured"] += item["rows_indexed"]
                continue
            excluded.update(exclusions.get(path, {}))
            for row, digest in hashes.get(path, ()):
                by_hash[digest].append((path, row))
        groups[split] = by_hash
        populations[split] = {
            "artifacts": [artifact.path for artifact in artifacts],
            "observed_rows": observed,
            "total_rows": observed if complete else None,
            "comparable_rows": sum(len(rows) for rows in by_hash.values()),
            "excluded": dict(sorted((reason, count) for reason, count in excluded.items() if count)),
        }
    return populations, groups


class SplitOverlapRule(Rule):
    default_severity = "high"
    artifact_roles = sorted(DATASET_SCHEMA_ROLES)
    tags = ["contamination", "split_leakage"]

    def compare(self, ctx, hashes, exclusions, selections):
        populations, groups = comparable_splits(ctx, hashes, exclusions, lambda artifact: artifact.path in selections)
        findings, affected, pairs = [], set(), []
        for source_split, target_split in SPLIT_PAIRS:
            source = populations.get(source_split)
            target = populations.get(target_split)
            split_pair = [source_split, target_split]
            pair = {"splits": split_pair, "source": source, "target": target,
                    "affected_target_rows": 0, "affected_target_ratio": None}
            pairs.append(pair)
            if source is None or target is None:
                pair.update(status="not_applicable", reason="missing_split")
                continue
            if not source["comparable_rows"] or not target["comparable_rows"]:
                pair.update(status="not_applicable", reason="no_comparable_rows")
                continue

            pair["status"] = "partial" if source["excluded"] or target["excluded"] else "applied"
            left, right = groups[source_split], groups[target_split]
            for digest in sorted(left.keys() & right.keys()):
                source_rows, target_rows = left[digest], right[digest]
                pair["affected_target_rows"] += len(target_rows)
                affected.update(target_rows)
                findings.append(self._finding(split_pair, digest, source_rows, target_rows))
            pair["affected_target_ratio"] = pair["affected_target_rows"] / target["comparable_rows"]

        statuses = {pair["status"] for pair in pairs if pair.get("reason") != "missing_split"}
        if not statuses or statuses == {"not_applicable"}:
            status = "not_applicable"
        elif statuses == {"applied"}:
            status = "applied"
        else:
            status = "partial"
        ctx.rule_coverage[self.id] = {
            "status": status, "pairs": pairs, "affected_target_rows": len(affected),
            self.selection_key: selections,
        }
        return findings

    def _finding(self, splits, digest, source, target):
        sample_source, source_truncated = cap_evidence_items(source)
        sample_target, target_truncated = cap_evidence_items(target)
        return Finding(
            rule_id=self.id, severity=self.default_severity, confidence="confirmed", title=self.title,
            message=f"Shared {self.subject} affects {len(target)} {splits[1]} row(s) and appears in {len(source)} {splits[0]} row(s).",
            impact=self.impact,
            recommendation=self.recommendation,
            locations=[Location(role="source", path=source[0][0], row=source[0][1]),
                       Location(role="target", path=target[0][0], row=target[0][1])],
            evidence={
                "splits": splits, self.hash_key: digest,
                "source_match_count": len(source), "affected_target_rows": len(target),
                "sample_source_rows": [{"path": path, "row": row} for path, row in sample_source],
                "sample_target_rows": [{"path": path, "row": row} for path, row in sample_target],
                "evidence_truncated": source_truncated or target_truncated,
            },
        )


class SplitInputOverlapRule(SplitOverlapRule):
    id = "contamination.split_input_overlap"
    title = "Configured input appears in multiple dataset splits"
    description = "Compares explicitly selected input fields across train, validation, and test splits."
    subject = "configured input"
    impact = "Repeated model inputs can overstate performance on an independent split."
    recommendation = "Verify the configured input matches training preprocessing and assign repeated inputs to one split."
    hash_key = "input_hash"
    selection_key = "model_inputs"

    def evaluate(self, ctx):
        index = ctx.project_index
        selections = {}
        for path, model_input in sorted(index.input_selections.items()):
            selection = {"fields": list(model_input.fields)}
            if model_input.message_field is not None:
                selection["messages"] = {"field": model_input.message_field, "roles": list(model_input.message_roles)}
            selections[path] = selection
        return self.compare(ctx, index.input_hashes, index.input_exclusions, selections)


class SplitGroupOverlapRule(SplitOverlapRule):
    id = "contamination.split_group_overlap"
    title = "Declared source group crosses dataset splits"
    description = "Checks whether different splits contain the same explicitly configured source group."
    subject = "source group"
    impact = "Related records across splits can overstate performance on independent sources."
    recommendation = "Assign each source group to one split and rerun the evaluation."
    hash_key = "group_hash"
    selection_key = "group_fields"

    def evaluate(self, ctx):
        index = ctx.project_index
        selections = {path: list(field) for path, field in sorted(index.group_fields.items())}
        return self.compare(ctx, index.group_hashes, index.group_exclusions, selections)
