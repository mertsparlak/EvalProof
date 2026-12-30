"""Find conflicting single-label targets for the same configured train input."""

from collections import defaultdict

from evalproof.finding import Finding, Location
from evalproof.rule_engine import Rule
from evalproof.rules._evidence import cap_evidence_items
from evalproof.rules.split_input_overlap import comparable_splits


class TrainingLabelInconsistencyRule(Rule):
    id = "dataset.training_label_inconsistency"
    title = "Configured training input has conflicting labels"
    default_severity = "high"
    description = "Checks explicit single-label training targets against the configured input identity."
    artifact_roles = ["training_dataset"]
    tags = ["dataset_integrity", "label_consistency"]

    def evaluate(self, ctx):
        index = ctx.project_index
        populations, groups = comparable_splits(
            ctx, index.training_label_hashes, index.training_label_exclusions,
            lambda artifact: artifact.training_target is not None,
        )
        training = populations.get("train")
        coverage = {"status": "not_applicable", "training": training, "affected_training_rows": 0}
        ctx.rule_coverage[self.id] = coverage
        if training is None or not training["comparable_rows"]:
            coverage["reason"] = "no_comparable_training_rows"
            return []
        coverage["status"] = "partial" if training["excluded"] else "applied"
        inputs = defaultdict(list)
        for (input_hash, label_hash), rows in sorted(groups["train"].items()):
            inputs[input_hash].append((label_hash, rows))

        findings = []
        for input_hash, labels in inputs.items():
            if len(labels) < 2:
                continue
            affected = sum(len(rows) for _, rows in labels)
            coverage["affected_training_rows"] += affected
            examples, labels_truncated = cap_evidence_items(labels)
            samples = []
            for label_hash, rows in examples:
                locations, truncated = cap_evidence_items(rows)
                samples.append({
                    "label_hash": label_hash, "row_count": len(rows), "evidence_truncated": truncated,
                    "sample_rows": [{"path": path, "row": row} for path, row in locations],
                })
            findings.append(Finding(
                rule_id=self.id, severity=self.default_severity, confidence="confirmed", title=self.title,
                message=f"{affected} training rows assign {len(labels)} distinct labels to the same configured input.",
                impact="Conflicting labels teach competing classifications for identical inputs.",
                recommendation="Review the intended labeling policy and correct the conflicting annotations at their source.",
                locations=[Location(role="primary", path=rows[0][0], row=rows[0][1]) for _, rows in examples],
                evidence={
                    "input_hash": input_hash, "affected_training_rows": affected, "conflicting_target_count": len(labels),
                    "label_groups": samples, "evidence_truncated": labels_truncated or any(s["evidence_truncated"] for s in samples),
                },
            ))
        return findings
