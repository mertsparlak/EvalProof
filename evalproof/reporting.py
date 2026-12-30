"""Reporting pipeline: finding sorting, terminal summary rendering, and JSON report generation."""

import json
from typing import Any, Dict, List, Optional

from evalproof import __version__
from evalproof.finding import Diagnostic, Finding, SEVERITY_RANK, Severity
from evalproof.measurement import Measurement


def sort_findings_deterministically(findings: List[Finding]) -> List[Finding]:
    """Sort findings by severity, rule id, primary path, primary location, and fingerprint."""
    def get_sort_key(f: Finding):
        sev_rank = -SEVERITY_RANK.get(f.severity.lower(), 0)
        rule_id = f.rule_id

        primary_path = ""
        primary_line_row = 0
        for loc in f.locations:
            if loc.role in {"primary", "source"}:
                primary_path = loc.path or ""
                primary_line_row = loc.line or loc.row or 0
                break
        if not primary_path and f.locations:
            primary_path = f.locations[0].path or ""
            primary_line_row = f.locations[0].line or f.locations[0].row or 0

        return (sev_rank, rule_id, primary_path, primary_line_row, f.fingerprint)

    return sorted(findings, key=get_sort_key)


def sort_diagnostics_deterministically(diagnostics: List[Diagnostic]) -> List[Diagnostic]:
    """Sort diagnostics by path, line/row, and code."""
    def get_sort_key(d: Diagnostic):
        path = d.path or ""
        line_row = d.line or d.row or 0
        return (path, line_row, d.code)

    return sorted(diagnostics, key=get_sort_key)


def generate_json_report(
    scan_root: str,
    config_path: Optional[str],
    artifacts_scanned: int,
    findings: List[Finding],
    diagnostics: List[Diagnostic],
    started_at: str,
    completed_at: str,
    rule_mode: str = "all",
    active_rule_ids: Optional[List[str]] = None,
    artifact_coverage: Optional[List[Dict[str, Any]]] = None,
    rule_coverage: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Generate machine-readable JSON report structure matching json-report.md v1.0."""
    sorted_findings = sort_findings_deterministically(findings)
    sorted_diagnostics = sort_diagnostics_deterministically(diagnostics)

    counts = {
        Severity.CRITICAL.value: 0,
        Severity.HIGH.value: 0,
        Severity.MEDIUM.value: 0,
        Severity.LOW.value: 0,
    }
    for f in sorted_findings:
        if f.severity.lower() in counts:
            counts[f.severity.lower()] += 1

    return {
        "schema_version": "1.0",
        "tool": {
            "name": "evalproof",
            "version": __version__,
        },
        "scan": {
            "root": scan_root,
            "started_at": started_at,
            "completed_at": completed_at,
            "config_path": config_path,
            "rules": {
                "mode": rule_mode,
                "ids": sorted(active_rule_ids or []),
            },
            "artifacts": artifact_coverage or [],
            "rule_coverage": dict(sorted((rule_coverage or {}).items())),
        },
        "summary": {
            "artifacts_scanned": artifacts_scanned,
            "findings_total": len(sorted_findings),
            "findings_by_severity": counts,
        },
        "findings": [f.to_dict() for f in sorted_findings],
        "diagnostics": [d.to_dict() for d in sorted_diagnostics],
    }


def generate_profile_report(config_path, artifact_coverage, measurements: List[Measurement], diagnostics, started_at, completed_at):
    coverage = [
        {key: value for key, value in item.items() if key != "role_matched_rule_ids"}
        for item in sorted(artifact_coverage, key=lambda item: item["path"])
    ]
    ordered = sorted(measurements, key=lambda item: (
        item.artifact_path, item.measurement_id,
        json.dumps(item.scope, sort_keys=True, separators=(",", ":"), ensure_ascii=False), item.fingerprint,
    ))
    return {
        "schema_version": "1.0", "report_type": "profile",
        "tool": {"name": "evalproof", "version": __version__},
        "profile": {"root": ".", "started_at": started_at, "completed_at": completed_at,
                    "config_path": config_path, "artifacts": coverage},
        "summary": {"artifacts_profiled": len(coverage), "measurements_total": len(ordered)},
        "measurements": [item.to_dict() for item in ordered],
        "diagnostics": [item.to_dict() for item in sort_diagnostics_deterministically(diagnostics)],
    }


def render_profile_summary(root, report, output_path):
    coverage = report["profile"]["artifacts"]
    counts = {status: sum(item["index_status"] == status for item in coverage)
              for status in ("indexed", "partial", "skipped")}
    return "\n".join([
        "=== EvalProof Dataset Profile ===",
        f"Profile root: {root}",
        f"Dataset artifacts: {report['summary']['artifacts_profiled']}",
        f"Measurements: {report['summary']['measurements_total']}",
        f"Coverage: indexed={counts['indexed']} partial={counts['partial']} skipped={counts['skipped']}",
        f"Diagnostics: {len(report['diagnostics'])}",
        f"JSON report: {output_path}",
    ])


def _finding_primary_path(finding: Finding) -> str:
    for loc in finding.locations:
        if loc.path:
            return loc.path
    return "-"


def render_terminal_summary(
    scan_root: str,
    artifacts_scanned: int,
    findings: List[Finding],
    diagnostics: Optional[List[Diagnostic]] = None,
    output_json_path: Optional[str] = None,
    fail_on: str = Severity.HIGH.value,
    ci_failed: bool = False,
    no_color: bool = False,
    rule_mode: str = "all",
    active_rule_ids: Optional[List[str]] = None,
    artifact_coverage: Optional[List[Dict[str, Any]]] = None,
    rule_coverage: Optional[Dict[str, Any]] = None,
) -> str:
    """Render human-readable terminal summary for local and CI usage."""
    sorted_findings = sort_findings_deterministically(findings)
    sorted_diagnostics = sort_diagnostics_deterministically(diagnostics or [])
    counts = {
        Severity.CRITICAL.value: 0,
        Severity.HIGH.value: 0,
        Severity.MEDIUM.value: 0,
        Severity.LOW.value: 0,
    }
    for f in sorted_findings:
        if f.severity.lower() in counts:
            counts[f.severity.lower()] += 1

    lines = [
        "=== EvalProof Trust Preflight ===",
        f"Scan root: {scan_root}",
        f"Artifacts scanned: {artifacts_scanned}",
        f"Rules: {rule_mode} ({len(active_rule_ids or [])} active)",
        f"Findings: {len(sorted_findings)} total | critical={counts['critical']} high={counts['high']} medium={counts['medium']} low={counts['low']}",
        f"Diagnostics: {len(sorted_diagnostics)}",
    ]

    coverage = artifact_coverage or []
    indexed = sum(item.get("index_status") == "indexed" for item in coverage)
    partial = sum(item.get("index_status") == "partial" for item in coverage)
    skipped = sum(item.get("index_status") == "skipped" for item in coverage)
    role_conflicts = sum(
        "artifact.role_conflict" in item.get("diagnostic_codes", [])
        for item in coverage
    )
    lines.append(
        f"Coverage: indexed={indexed} partial={partial} skipped={skipped} role_conflicts={role_conflicts}"
    )

    for rule, details in sorted((rule_coverage or {}).items()):
        result = details["status"]
        if details.get("reason"):
            result += f" ({details['reason']})"
        lines.append(f"{rule}: {result}")
        if details.get("skipped_buckets"):
            skipped = sum(bucket["bucket_count"] for bucket in details["skipped_buckets"])
            lines.append(f"  {skipped} dense candidate bucket(s) skipped. See JSON for sizes.")
        if details.get("incomplete_artifacts"):
            lines.append(f"  {len(details['incomplete_artifacts'])} artifact(s) had incomplete similarity input.")
        for pair in details.get("pairs", []):
            source, target = pair["splits"]
            if pair["status"] == "not_applicable":
                lines.append(f"  {source} -> {target}: {pair['reason']}")
                continue
            population = pair["target"]
            total = population["total_rows"] if population["total_rows"] is not None else "unknown"
            lines.append(
                f"  {source} -> {target}: {pair['affected_target_rows']} affected / "
                f"{population['comparable_rows']} comparable / {total} total"
            )
    if output_json_path:
        lines.append(f"JSON report: {output_json_path}")

    if ci_failed:
        lines.append(f"CI result: fail (finding at or above {fail_on})")
    else:
        lines.append("CI result: pass")

    if sorted_findings:
        lines.append("")
        lines.append("Top findings:")
        for f in sorted_findings[:5]:
            primary_path = _finding_primary_path(f)
            lines.append(
                f"  - {f.severity.lower()} {f.confidence.lower()} {f.rule_id} ({primary_path}): {f.message}"
            )

    if sorted_diagnostics:
        lines.append("")
        lines.append("Diagnostics:")
        for d in sorted_diagnostics[:5]:
            path = d.path or "-"
            lines.append(f"  - {d.severity.lower()} {d.code} ({path}): {d.message}")
        if len(sorted_diagnostics) > 5:
            lines.append(f"  - ... {len(sorted_diagnostics) - 5} more diagnostics in JSON report")

    return "\n".join(lines)


def render_comparison_summary(report):
    summary = report["summary"]
    baseline = report["comparison"]["baseline"]["tool_version"]
    candidate = report["comparison"]["candidate"]["tool_version"]
    if report["comparison"]["input_type"] == "scan":
        return _render_scan_comparison(report, baseline, candidate)
    lines = [f"EvalProof Profile Comparison (baseline {baseline} -> candidate {candidate})"]
    for kind, label in (("artifact", "Artifacts"), ("measurement", "Measurements")):
        counts = summary[kind]
        breakdown = ", ".join(f"{name.replace('_', ' ')}: {count}" for name, count in counts.items())
        lines.append(f"{label}: {breakdown or 'none'}")
    unsupported = summary["unsupported_measurements"]
    if any(unsupported.values()):
        lines.append(f"Measurements outside comparison scope: {unsupported['baseline']} baseline, "
                     f"{unsupported['candidate']} candidate")

    def describe(observation, unit):
        if observation is None:
            return "-"
        value = observation["value"]
        if value is None:
            value = "unavailable"
        elif unit == "fraction":
            value = f"{value:.2%}"
        elif unit == "sha256":
            value = "fingerprint present"
        return f"{value} (n={observation['population_count']}, {observation['coverage']})"

    visible = [item for item in report["changes"]
               if item["status"] not in {"matched", "same"} and item.get("delta") != 0]
    for item in visible[:20]:
        status = item["status"].replace("_", " ")
        name = item["artifact_path"]
        if item["type"] == "artifact":
            lines.append(f"  {name}: {status} in reports")
            continue
        name += f" | {item['measurement_id']}"
        if item["scope"]["type"] == "field":
            name += f" [{item['scope']['field']}]"
        if item["component"] is not None:
            name += f" / {item['component']}"
        left, right, unit = item["baseline"], item["candidate"], item["unit"]
        before = describe(left, left.get("unit", unit) if left else unit)
        after = describe(right, right.get("unit", unit) if right else unit)
        reasons = ", ".join(reason.replace("_", " ") for reason in item["reasons"])
        if item["delta"] is not None:
            delta = item["delta"]
            status = f"{delta * 100:+.2f} pp" if unit == "fraction" else f"{delta:+}"
        elif reasons:
            status += f": {reasons}"
        lines.append(f"  {name}: {before} -> {after} [{status}]")
    if len(visible) > 20:
        lines.append(f"  ... {len(visible) - 20} additional rows in JSON output")
    if not visible:
        lines.append("No differences or coverage limitations to display.")
    return "\n".join(lines)


def _render_scan_comparison(report, baseline, candidate):
    lines = [f"EvalProof Scan Comparison (baseline {baseline} -> candidate {candidate})"]

    def observed(side):
        if side is None:
            return "unavailable"
        if side["affected_target_ratio"] is None:
            return side.get("reason", side["status"]).replace("_", " ")
        return (f"{side['affected_target_rows']}/{side['target']['comparable_rows']} affected "
                f"({side['affected_target_ratio']:.2%}, {side['status']})")

    pairs = [item for item in report["changes"] if item["type"] == "split_pair"]
    if pairs:
        lines.append("Exact split-input overlap:")
    for pair in pairs:
        direction = " -> ".join(pair["splits"])
        effect = f"{observed(pair['baseline'])} -> {observed(pair['candidate'])}"
        if pair["groups"] is None:
            reason = ", ".join(code.replace("_", " ") for code in pair["reasons"])
            lines.append(f"  {direction}: {effect} [not comparable: {reason}]")
        else:
            groups = pair["groups"]
            counts = groups["counts"]
            lines.append(f"  {direction}: {effect}; groups: {counts['added']} added, "
                         f"{counts['no_longer_observed']} no longer observed, {counts['retained']} retained "
                         f"({groups['retained_impact_changed']} changed impact)")

    observations = [item for item in report["changes"] if item["type"] == "rule_observation"]
    lines.append(f"Reported findings by rule ({len(observations)} rules; counts only):")
    visible = [item for item in observations if item["baseline"] != item["candidate"] or item["baseline"]]
    for item in visible[:20]:
        before, after = ("inactive" if item[key] is None else item[key] for key in ("baseline", "candidate"))
        lines.append(f"  {item['rule_id']}: {before} -> {after}")
    if not visible:
        lines.append("  No nonzero counts or rule selection changes.")
    if len(visible) > 20:
        lines.append(f"  ... {len(visible) - 20} additional rows in JSON output")
    return "\n".join(lines)
