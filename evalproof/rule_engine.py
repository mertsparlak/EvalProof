"""Rule Engine framework, ScanContext, Rule interface, Registry, and execution."""

from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple, Any

from evalproof.artifact import Artifact
from evalproof.config import Config
from evalproof.finding import Finding, Diagnostic, DiagnosticSeverity, DiagnosticCode, Severity
from evalproof.project_index import ProjectIndex
from evalproof.similarity import PairCoverage


@dataclass
class ScanContext:
    scan_root: str
    config: Config
    artifacts: Dict[str, Artifact]
    project_index: ProjectIndex
    diagnostics: List[Diagnostic] = field(default_factory=list)
    rule_coverage: Dict[str, Any] = field(default_factory=dict)

    def iter_near_duplicates(self, rule_id, source_roles, target_roles, *, index=None,
                             threshold=None, exclude_exact=True):
        if index is None:
            index = self.project_index.similarity_index
        if threshold is None:
            threshold = self.config.similarity.threshold
        counts = Counter(item["metadata"]["path"] for item in index.items.values())
        artifacts = self.project_index.get_artifact_coverage([])
        source = [a["path"] for a in artifacts if not source_roles.isdisjoint(a["roles"])]
        target = [a["path"] for a in artifacts if not target_roles.isdisjoint(a["roles"])]
        facts = {
            "source_artifacts": source, "target_artifacts": target,
            "indexed_rows": {path: counts[path] for path in sorted(set(source + target))},
            "threshold": threshold, "method": "minhash_lsh_exact_jaccard",
        }
        self.rule_coverage[rule_id] = facts
        if not sum(counts[p] for p in source) or not sum(counts[p] for p in target):
            facts.update(status="not_applicable", reason="no_comparable_rows")
            return
        if source_roles != target_roles and len(set(source + target)) < 2:
            facts.update(status="not_applicable", reason="missing_distinct_split")
            return
        if source_roles == target_roles and sum(counts[p] for p in source) < 2:
            facts.update(status="not_applicable", reason="fewer_than_two_rows")
            return
        coverage = PairCoverage()
        yield from index.iter_pairs(threshold, coverage, source_roles, target_roles, exclude_exact=exclude_exact)
        incomplete = [a["path"] for a in artifacts if a["path"] in facts["indexed_rows"]
                      and (a["index_status"] != "indexed" or (a["rows_indexed"] or 0) != counts[a["path"]])]
        facts.update(
            status="partial" if incomplete or coverage.skipped_bucket_sizes else "applied",
            incomplete_artifacts=incomplete, candidate_pairs=coverage.candidate_pairs,
            max_bucket_size=coverage.max_bucket_size,
            skipped_buckets=[{"members": size, "bucket_count": count}
                             for size, count in sorted(coverage.skipped_bucket_sizes.items())],
        )


class Rule(ABC):
    @property
    @abstractmethod
    def id(self) -> str:
        """Stable rule identifier namespaced by family (e.g. contamination.train_eval_overlap)."""
        pass

    @property
    @abstractmethod
    def title(self) -> str:
        """Short human-readable summary of the rule."""
        pass

    @property
    @abstractmethod
    def default_severity(self) -> str:
        """Default severity level: critical, high, medium, low."""
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """Detailed description of what the rule checks."""
        pass

    @property
    @abstractmethod
    def artifact_roles(self) -> List[str]:
        """Artifact roles applicable to this rule."""
        pass

    @property
    @abstractmethod
    def tags(self) -> List[str]:
        """Categorization tags."""
        pass

    @abstractmethod
    def evaluate(self, ctx: ScanContext) -> List[Finding]:
        """Execute rule logic against the scan context and return findings."""
        pass


class RuleSelectionError(ValueError):
    """Raised when a requested rule selection cannot be resolved."""

    pass


class RuleRegistry:
    def __init__(self):
        self._rules: Dict[str, Rule] = {}

    def register(self, rule: Rule):
        self._rules[rule.id] = rule

    def get_rule(self, rule_id: str) -> Optional[Rule]:
        return self._rules.get(rule_id)

    def get_all_rules(self) -> List[Rule]:
        return sorted(self._rules.values(), key=lambda rule: rule.id)

    def get_enabled_rules(self, config: Config, selected_rule_ids: Optional[Iterable[str]] = None) -> List[Rule]:
        disabled_set = set(config.disabled_rules)
        all_rules = self.get_all_rules()

        if selected_rule_ids is None:
            candidates = all_rules
        else:
            selected_ids = list(selected_rule_ids)
            known_ids = {rule.id for rule in all_rules}
            unknown_ids = sorted(set(selected_ids) - known_ids)
            if unknown_ids:
                raise RuleSelectionError("Unknown rule id(s): " + ", ".join(unknown_ids))
            selected_set = set(selected_ids)
            candidates = [rule for rule in all_rules if rule.id in selected_set]

        enabled_rules = [rule for rule in candidates if rule.id not in disabled_set]
        if selected_rule_ids is not None and not enabled_rules:
            raise RuleSelectionError("Rule selection resolved to no enabled rules.")
        return enabled_rules


default_registry = RuleRegistry()


def execute_rules(
    ctx: ScanContext,
    registry: Optional[RuleRegistry] = None,
    selected_rule_ids: Optional[Iterable[str]] = None,
) -> Tuple[List[Finding], List[Diagnostic]]:
    """Execute all enabled rules, apply severity overrides, and collect findings & diagnostics."""
    if registry is None:
        registry = default_registry

    enabled_rules = registry.get_enabled_rules(ctx.config, selected_rule_ids=selected_rule_ids)
    findings: List[Finding] = []
    diagnostics: List[Diagnostic] = list(ctx.diagnostics)

    for rule in enabled_rules:
        try:
            rule_findings = rule.evaluate(ctx)
            for f in rule_findings:
                # Apply severity override if configured
                if f.rule_id in ctx.config.rule_severities:
                    override_sev = ctx.config.rule_severities[f.rule_id]
                    f.severity = override_sev
                    f.fingerprint = f.compute_fingerprint()
                findings.append(f)
        except Exception as err:
            ctx.rule_coverage[rule.id] = {"status": "error"}
            diag = Diagnostic(
                severity=DiagnosticSeverity.ERROR.value,
                code=DiagnosticCode.RULE_RECOVERABLE_ERROR.value,
                message=f"Rule '{rule.id}' encountered a recoverable execution error: {err}",
                details={"rule_id": rule.id, "error": str(err)},
            )
            diagnostics.append(diag)

    return findings, diagnostics
