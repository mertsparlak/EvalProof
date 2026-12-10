"""contamination.train_eval_near_duplicate rule implementation."""

from collections import Counter
from typing import Any, Dict, List, Set, Tuple

from evalproof import declared_input_similarity
from evalproof.finding import Confidence, Finding, Location, Severity
from evalproof.rule_engine import Rule, ScanContext
from evalproof.rules._evidence import add_bounded_sample
from evalproof.template_similarity import CONTENT, PRIORITY, REVIEW, TEMPLATE, VERSION, classify

RULE_ID = "contamination.train_eval_near_duplicate"


def _sample_key(item):
    return item["path"], item["row"], -item["similarity_score"]


def _score_key(item):
    return -item["similarity_score"], item["path"], item["row"]


def _representative_key(kind, item):
    if kind == CONTENT:
        return (-item["residual_score"], *_score_key(item))
    if kind == TEMPLATE:
        return (-item["template_ratio"], item["residual_score"], *_score_key(item))
    return _score_key(item)


def _annotate_pair(group, sample, train_input, eval_input):
    kind, reason, scores = classify(train_input, eval_input)
    group.setdefault("kind_counts", Counter())[kind] += 1
    reps = group.setdefault("kind_representatives", {})
    annotated = {**sample, **scores, "reason": reason}
    if kind not in reps or _representative_key(kind, annotated) < _representative_key(kind, reps[kind]):
        reps[kind] = annotated
    if "highest_similarity_match" not in group or _score_key(sample) < _score_key(group["highest_similarity_match"]):
        group["highest_similarity_match"] = sample
    return train_input is None or eval_input is None


TEMPLATE_OUTCOMES = {
    CONTENT: (
        "Declared model inputs overlap",
        "Repeated sample-specific input can inflate scores across splits.",
        "Verify source lineage before keeping these samples in separate splits.",
    ),
    TEMPLATE: (
        "Shared rendered template with different declared model inputs",
        "The shared envelope explains much of the similarity; the declared inputs differ.",
        "Verify that the declared field covers the sample-specific input before dismissing the overlap.",
    ),
    REVIEW: (
        "Rendered similarity needs review",
        "The scan could not establish whether the similarity extends to the sample-specific input.",
        "Check the declared input boundary and inspect related rows before drawing a contamination conclusion.",
    ),
}


class TrainEvalNearDuplicateRule(Rule):
    @property
    def id(self) -> str:
        return RULE_ID

    @property
    def title(self) -> str:
        return "Train/eval near-duplicate record overlap detected"

    @property
    def default_severity(self) -> str:
        return Severity.HIGH.value

    @property
    def description(self) -> str:
        return "Detect near-duplicate record overlap between training datasets and evaluation or benchmark datasets."

    @property
    def artifact_roles(self) -> List[str]:
        return ["training_dataset", "evaluation_dataset", "benchmark_dataset"]

    @property
    def tags(self) -> List[str]:
        return ["contamination", "near_duplicate", "split_leakage"]

    def evaluate(self, ctx: ScanContext) -> List[Finding]:
        if not ctx.config.similarity.enabled:
            return []
        if ctx.config.similarity.declared_input_candidates:
            return self._evaluate_declared_inputs(ctx)

        threshold = ctx.config.similarity.threshold
        train_roles = {"training_dataset"}
        eval_roles = {"evaluation_dataset", "benchmark_dataset"}
        candidates = ctx.iter_near_duplicates(self.id, train_roles, eval_roles)
        eval_groups: Dict[Tuple[str, int], Dict[str, Any]] = {}
        template_aware = ctx.config.similarity.template_aware
        observations = ctx.project_index.template_inputs if template_aware else {}
        observed_pairs = unobserved_pairs = 0

        for cand in candidates:
            src_meta = cand.metadata.get("source_metadata", {})
            tgt_meta = cand.metadata.get("target_metadata", {})
            src_roles = set(src_meta.get("roles", []))
            tgt_roles = set(tgt_meta.get("roles", []))

            is_src_train = bool(src_roles.intersection(train_roles))
            is_src_eval = bool(src_roles.intersection(eval_roles))
            is_tgt_train = bool(tgt_roles.intersection(train_roles))
            is_tgt_eval = bool(tgt_roles.intersection(eval_roles))
            if is_src_train and is_tgt_eval:
                train_meta, eval_meta = src_meta, tgt_meta
                train_id, eval_id = cand.source_id, cand.target_id
            elif is_src_eval and is_tgt_train:
                train_meta, eval_meta = tgt_meta, src_meta
                train_id, eval_id = cand.target_id, cand.source_id
            else:
                continue

            exact_hash_train = train_meta.get("exact_hash")
            exact_hash_eval = eval_meta.get("exact_hash")
            if exact_hash_train and exact_hash_eval and exact_hash_train == exact_hash_eval:
                continue
            if cand.jaccard_similarity >= 1.0:
                continue

            sim_score = round(cand.jaccard_similarity, 4)
            if sim_score < threshold:
                continue

            train_path = train_meta.get("path", "")
            train_row = train_meta.get("row_number", 1)
            eval_path = eval_meta.get("path", "")
            eval_row = eval_meta.get("row_number", 1)
            if train_path == eval_path:
                continue

            eval_key = (eval_path, eval_row)
            group = eval_groups.setdefault(
                eval_key,
                {"matches": [], "count": 0, "max_similarity_score": sim_score},
            )
            group["count"] += 1
            sample = {
                "path": train_path,
                "row": train_row,
                "similarity_score": sim_score,
                "configured_threshold": threshold,
            }
            if template_aware:
                if _annotate_pair(group, sample, observations.get(train_id), observations.get(eval_id)):
                    unobserved_pairs += 1
                else:
                    observed_pairs += 1
            add_bounded_sample(group["matches"], sample, _sample_key)
            group["max_similarity_score"] = max(group["max_similarity_score"], sim_score)

        if template_aware:
            coverage = ctx.rule_coverage[self.id]
            coverage["template_aware"] = {
                "method_version": VERSION,
                "observed_pairs": observed_pairs,
                "unobserved_pairs": unobserved_pairs,
                "observation_budget_exhausted": ctx.project_index.template_input_budget_exhausted,
            }
            if unobserved_pairs and coverage["status"] == "applied":
                coverage["status"] = "partial"

        findings: List[Finding] = []
        for eval_path, eval_row in sorted(eval_groups):
            group = eval_groups[(eval_path, eval_row)]
            matched_train = group["matches"]
            first_train = matched_train[0]
            sim_score = group["max_similarity_score"]
            kind = None
            template_evidence = {}
            severity, confidence = self.default_severity, Confidence.LIKELY.value
            impact = "Near-duplicate records between training and evaluation splits inflate evaluation scores due to data leakage."
            recommendation = "Remove or replace near-duplicate evaluation samples to ensure benchmark validity."
            if template_aware:
                kind = next(label for label in PRIORITY if group["kind_counts"][label])
                first_train = group["kind_representatives"][kind]
                sim_score = first_train["similarity_score"]
                template_evidence = {
                    "near_duplicate_kind": kind,
                    "kind_counts": {label: group["kind_counts"][label] for label in PRIORITY},
                    "kind_representatives": group["kind_representatives"],
                    "highest_similarity_match": group["highest_similarity_match"],
                    "method_version": VERSION,
                }
            match_count = group["count"]
            evidence_truncated = match_count > len(matched_train)
            loc_target = Location(role="target", path=eval_path, row=eval_row)
            loc_source = Location(role="source", path=first_train["path"], row=first_train["row"])
            if kind is not None:
                description, impact, recommendation = TEMPLATE_OUTCOMES[kind]
                msg = f"{description} in '{eval_path}' (row {eval_row}); {match_count} eligible training match(es)."
                if kind != CONTENT:
                    severity, confidence = Severity.MEDIUM.value, Confidence.HEURISTIC.value
            elif match_count == 1:
                msg = (
                    f"Near-duplicate evaluation record in '{eval_path}' (row {eval_row}) resembles "
                    f"training record in '{first_train['path']}' (row {first_train['row']}) with similarity score {sim_score:.4f}."
                )
            else:
                msg = (
                    f"Near-duplicate evaluation record in '{eval_path}' (row {eval_row}) resembles "
                    f"{match_count} training records (highest similarity score: {sim_score:.4f})."
                )

            findings.append(
                Finding(
                    rule_id=self.id,
                    severity=severity,
                    confidence=confidence,
                    title=self.title,
                    message=msg,
                    impact=impact,
                    recommendation=recommendation,
                    locations=[loc_target, loc_source],
                    evidence={
                        "evaluation_artifact": eval_path,
                        "evaluation_row": eval_row,
                        "training_artifact": first_train["path"],
                        "training_row": first_train["row"],
                        "similarity_score": sim_score,
                        "configured_threshold": threshold,
                        "overlap_count": match_count,
                        "matched_training_records": matched_train,
                        "evidence_truncated": evidence_truncated,
                        **template_evidence,
                    },
                )
            )

        return findings

    def _evaluate_declared_inputs(self, ctx: ScanContext) -> List[Finding]:
        index = ctx.project_index
        question_index = index.declared_input_similarity_index
        threshold = declared_input_similarity.THRESHOLD
        if question_index is None:
            exhausted = index.declared_input_budget_exhausted
            ctx.rule_coverage[self.id] = {
                "method": declared_input_similarity.VERSION, "threshold": threshold,
                "status": "partial" if exhausted else "not_applicable",
                "reason": "input_observation_budget_exhausted" if exhausted else "no_declared_input_index",
            }
            return []
        groups = {}
        rejected = Counter()
        train_roles = {"training_dataset"}
        eval_roles = {"evaluation_dataset", "benchmark_dataset"}
        pairs = ctx.iter_near_duplicates(
            self.id, train_roles, eval_roles, index=question_index, threshold=threshold, exclude_exact=False,
        )
        for pair in pairs:
            source, target = pair.metadata["source_metadata"], pair.metadata["target_metadata"]
            src_id, tgt_id = pair.source_id, pair.target_id
            if train_roles.isdisjoint(source["roles"]) or eval_roles.isdisjoint(target["roles"]):
                if train_roles.isdisjoint(target["roles"]) or eval_roles.isdisjoint(source["roles"]):
                    continue
                source, target = target, source
                src_id, tgt_id = tgt_id, src_id
            if source["path"] == target["path"]:
                continue
            decision, evidence = declared_input_similarity.assess_declared_pair(
                index.declared_similarity_inputs[src_id], index.declared_similarity_inputs[tgt_id],
            )
            if decision != "review":
                rejected[decision] += 1
                continue
            key = target["path"], target["row_number"]
            group = groups.setdefault(key, {"count": 0, "matches": []})
            group["count"] += 1
            add_bounded_sample(group["matches"], {
                "path": source["path"], "row": source["row_number"],
                "similarity_score": round(pair.jaccard_similarity, 4), **evidence,
            }, _score_key)

        ctx.rule_coverage[self.id].update(
            method=declared_input_similarity.VERSION,
            rejected_pairs=dict(sorted(rejected.items())),
            reported_pairs=sum(group["count"] for group in groups.values()),
        )
        findings = []
        for (path, row), group in sorted(groups.items()):
            matches = group["matches"]
            primary = matches[0]
            count = group["count"]
            findings.append(Finding(
                rule_id=self.id, severity=Severity.MEDIUM.value, confidence=Confidence.HEURISTIC.value,
                title="Declared question overlap needs review",
                message=f"Declared question in '{path}' (row {row}) resembles {count} training question(s).",
                impact="Similar questions can be reused across splits even when answer choices or values differ.",
                recommendation="Inspect the source questions, choices, and math before treating them as duplicates.",
                locations=[Location(role="target", path=path, row=row),
                           Location(role="source", path=primary["path"], row=primary["row"])],
                evidence={
                    "evaluation_artifact": path, "evaluation_row": row,
                    "training_artifact": primary["path"], "training_row": primary["row"],
                    "candidate_source": "declared_question", "near_duplicate_kind": "needs_review",
                    "method_version": declared_input_similarity.VERSION,
                    "configured_threshold": threshold, "similarity_score": primary["similarity_score"],
                    "overlap_count": count, "matched_training_records": matches,
                    "evidence_truncated": count > len(matches),
                },
            ))
        return findings
