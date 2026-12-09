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


class SplitInputOverlapRule(Rule):
    id = "contamination.split_input_overlap"
    title = "Configured input appears in multiple dataset splits"
    default_severity = "high"
    description = "Compares explicitly selected input fields across train, validation, and test splits."
    artifact_roles = sorted(DATASET_SCHEMA_ROLES)
    tags = ["contamination", "split_leakage"]

    def evaluate(self, ctx):
        index = ctx.project_index
        populations, groups = comparable_splits(
            ctx, index.input_hashes, index.input_exclusions, lambda artifact: artifact.model_input is not None,
        )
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
            "model_inputs": {
                artifact.path: self._selection(artifact.model_input)
                for artifact in sorted(ctx.config.artifacts, key=lambda artifact: artifact.path)
                if artifact.model_input is not None
            },
        }
        return findings

    @staticmethod
    def _selection(model_input):
        result = {"fields": list(model_input.fields)}
        if model_input.message_field is not None:
            result["messages"] = {"field": model_input.message_field, "roles": list(model_input.message_roles)}
        return result

    def _finding(self, splits, digest, source, target):
        sample_source, source_truncated = cap_evidence_items(source)
        sample_target, target_truncated = cap_evidence_items(target)
        return Finding(
            rule_id=self.id, severity=self.default_severity, confidence="confirmed", title=self.title,
            message=f"Identical configured input affects {len(target)} {splits[1]} row(s) and appears in {len(source)} {splits[0]} row(s).",
            impact="Repeated model inputs can overstate performance on an independent split.",
            recommendation="Verify the configured input matches training preprocessing and assign repeated inputs to one split.",
            locations=[Location(role="source", path=source[0][0], row=source[0][1]),
                       Location(role="target", path=target[0][0], row=target[0][1])],
            evidence={
                "splits": splits, "input_hash": digest,
                "source_match_count": len(source), "affected_target_rows": len(target),
                "sample_source_rows": [{"path": path, "row": row} for path, row in sample_source],
                "sample_target_rows": [{"path": path, "row": row} for path, row in sample_target],
                "evidence_truncated": source_truncated or target_truncated,
            },
        )
