"""CLI entry point and command handler for evalproof."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from stat import S_ISREG
import textwrap
import sys
import tempfile
from typing import List, Optional

from evalproof.artifact import create_artifact_from_file
from evalproof.comparison import InvalidReport, compare_profiles, decode_document, parse_profile
from evalproof.config import (
    ALLOWED_SEVERITIES,
    DEFAULT_FAIL_ON,
    ConfigError,
    load_config,
    validate_schema_artifact_paths,
)
from evalproof.discovery import discover_files, select_files
from evalproof.finding import Diagnostic, SEVERITY_RANK
from evalproof.project_index import ProjectIndex
from evalproof.profiling import collect_measurements
from evalproof.reporting import (
    generate_json_report,
    generate_profile_report,
    render_comparison_summary,
    render_profile_summary,
    render_terminal_summary,
    sort_findings_deterministically,
)
from evalproof.rule_engine import RuleSelectionError, ScanContext, default_registry, execute_rules
import evalproof.rules  # Ensures built-in MVP rules are registered
from evalproof.rules.train_eval_near_duplicate import RULE_ID as CROSS_SPLIT_NEAR_RULE
from evalproof.scan_comparison import compare_scans, parse_scan


RULE_CONFIDENCE = {
    "contamination.train_eval_overlap": "confirmed",
    "contamination.split_input_overlap": "confirmed",
    "contamination.split_group_overlap": "confirmed",
    "dataset.training_label_inconsistency": "confirmed",
    "contamination.train_eval_near_duplicate": "likely",
    "contamination.duplicate_eval_sample": "confirmed",
    "contamination.duplicate_eval_near_duplicate": "likely",
    "contamination.duplicate_train_sample": "confirmed",
    "contamination.duplicate_train_near_duplicate": "likely",
    "contamination.rag_answer_leakage": "likely",
    "contamination.missing_repro_metadata": "confirmed",
    "contamination.fingerprint_mismatch": "confirmed",
    "contamination.untrusted_context_interpolation": "heuristic",
    "contamination.sensitive_value_exposure": "heuristic",
    "evaluation.sample_alignment_mismatch": "confirmed",
    "dataset.label_inconsistency": "confirmed",
    "evaluation.metric_out_of_bounds": "confirmed",
    "rag.unreachable_context_id": "confirmed",
    "prompt.unresolved_placeholder": "heuristic",
    "dataset.sample_id_collision": "confirmed",
    "dataset.empty_evaluation_input": "confirmed",
    "dataset.partial_sample_id_coverage": "confirmed",
    "dataset.schema_contract_violation": "confirmed",
    "dataset.invalid_text_encoding": "confirmed",
    "provenance.required_metadata_missing": "confirmed",
    "provenance.manifest_fingerprint_mismatch": "confirmed",
    "provenance.local_source_unresolved": "confirmed",
    "rag.chunk_id_collision": "confirmed",
    "reproducibility.nondeterministic_generation_without_seed": "likely",
    "rag.empty_or_corrupted_document": "confirmed",
    "rag.duplicate_chunk_in_corpus": "confirmed",
    "rag.empty_referenced_document": "confirmed",
}

SIMILARITY_RULES = {
    "contamination.train_eval_near_duplicate",
    "contamination.duplicate_train_near_duplicate",
    "contamination.duplicate_eval_near_duplicate",
}
MAX_COMPARE_REPORT_BYTES = 64 * 1024 * 1024


def write_json_report(path: Path, report: dict) -> None:
    """Publish a report only after serialization and writing both succeed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(report, stream, indent=2, ensure_ascii=False)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def output_is_input(output: Path, inputs) -> bool:
    resolved = output.resolve()
    exists = output.exists()
    return any(resolved == path.resolve() or (exists and path.exists() and output.samefile(path)) for path in inputs)


def rule_fails_default_ci(rule_id: str, severity: str) -> bool:
    confidence = RULE_CONFIDENCE.get(rule_id, "likely")
    if confidence == "heuristic":
        return False
    return SEVERITY_RANK.get(severity.lower(), 0) >= SEVERITY_RANK[DEFAULT_FAIL_ON]


def render_rules_listing() -> str:
    """Render a stable, human-readable rule catalogue for terminal users."""
    rules = sorted(default_registry.get_all_rules(), key=lambda r: r.id)
    lines = [
        "EvalProof Built-in Rules",
        "========================",
        f"{len(rules)} rules available. Use --rules <id[,id...]> to run a focused scan.",
        "",
    ]
    for number, rule in enumerate(rules, 1):
        confidence = RULE_CONFIDENCE.get(rule.id, "likely")
        ci_behavior = (
            "fails default CI"
            if rule_fails_default_ci(rule.id, rule.default_severity)
            else "does not fail default CI"
        )
        lines.extend([
            f"[{number:02d}] {rule.id}",
            f"     {rule.title}",
            f"     severity={rule.default_severity} | confidence={confidence}",
            f"     default CI: {ci_behavior}",
            f"     tags: {', '.join(rule.tags)}",
        ])
        lines.extend(
            textwrap.fill(
                f"Description: {rule.description}",
                width=96,
                initial_indent="     ",
                subsequent_indent="     ",
            ).splitlines()
        )
        if number != len(rules):
            lines.append("")
    return "\n".join(lines)


def parse_rule_selection(raw: Optional[str]) -> Optional[List[str]]:
    if raw is None:
        return None

    parts = [part.strip() for part in raw.split(",")]
    if not parts or any(not part for part in parts):
        raise RuleSelectionError("Rule selection must contain non-empty rule ids separated by commas.")
    return sorted(set(parts))


def has_failing_finding(findings, fail_on: str) -> bool:
    fail_on_rank = SEVERITY_RANK.get(fail_on.lower(), 3)
    for finding in findings:
        finding_rank = SEVERITY_RANK.get(finding.severity.lower(), 0)
        if finding_rank >= fail_on_rank:
            return True
    return False


def run_scan(args: argparse.Namespace, progress=None) -> int:
    started_at = datetime.now(timezone.utc).isoformat()

    scan_root_input = args.path if args.path else "."
    scan_root_path = Path(scan_root_input).resolve()

    if not scan_root_path.exists() or not scan_root_path.is_dir():
        print(f"Error: Scan root directory not found or unreadable: '{scan_root_input}'", file=sys.stderr)
        return 4

    scan_root = str(scan_root_path)
    selected_paths = None
    if getattr(args, "files", None):
        try:
            selected_paths = select_files(scan_root, args.files)
        except ValueError as err:
            print(f"Invalid CLI usage: {err}", file=sys.stderr)
            return 2
        except OSError as err:
            print(f"Error: {err}", file=sys.stderr)
            return 4

    try:
        cfg = load_config(scan_root, explicit_config_path=args.config)
        validate_schema_artifact_paths(scan_root, cfg, None if selected_paths is None else set(selected_paths))
        if selected_paths is not None:
            cfg.artifacts = [item for item in cfg.artifacts if item.path in selected_paths]
    except ConfigError as err:
        print(f"Configuration error: {err}", file=sys.stderr)
        return 3
    except Exception as err:
        print(f"Failed to load configuration: {err}", file=sys.stderr)
        return 3

    fail_on = args.fail_on if args.fail_on else cfg.fail_on
    if fail_on.lower() not in ALLOWED_SEVERITIES:
        print(f"Invalid CLI usage: invalid --fail-on value '{fail_on}'", file=sys.stderr)
        return 2

    try:
        selected_rule_ids = parse_rule_selection(getattr(args, "rules", None))
        active_rules = default_registry.get_enabled_rules(cfg, selected_rule_ids=selected_rule_ids)
    except RuleSelectionError as err:
        print(f"Invalid CLI usage: {err}", file=sys.stderr)
        return 2
    active_rule_ids = [rule.id for rule in active_rules]
    if SIMILARITY_RULES.isdisjoint(active_rule_ids):
        cfg.similarity.enabled = False
    rule_mode = "selected" if selected_rule_ids is not None else "all"

    try:
        candidate_paths = discover_files(scan_root, cfg) if selected_paths is None else selected_paths
    except FileNotFoundError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 4
    except Exception as err:
        print(f"Error discovering files: {err}", file=sys.stderr)
        return 4

    artifacts_map = {}
    collected_diagnostics: List[Diagnostic] = []

    for rel_path in candidate_paths:
        artifact = create_artifact_from_file(scan_root, rel_path, cfg)
        if artifact is not None:
            artifacts_map[artifact.path] = artifact
            collected_diagnostics.extend(artifact.diagnostics)

    try:
        lightweight_rule_ids = {
            "contamination.split_input_overlap",
            "contamination.split_group_overlap",
            "dataset.training_label_inconsistency",
            "contamination.train_eval_overlap",
            "contamination.duplicate_train_sample",
            "contamination.duplicate_eval_sample",
            "dataset.invalid_text_encoding",
        } | SIMILARITY_RULES
        retain_row_data = not set(active_rule_ids).issubset(lightweight_rule_ids)
        project_idx = ProjectIndex(
            cfg, scan_root=scan_root, retain_row_data=retain_row_data,
            observe_cross_split_inputs=CROSS_SPLIT_NEAR_RULE in active_rule_ids,
            index_rendered_similarity=not cfg.similarity.declared_input_candidates or bool(
                (SIMILARITY_RULES - {CROSS_SPLIT_NEAR_RULE}).intersection(active_rule_ids)
            ),
        )
        if progress is None:
            project_idx.build(list(artifacts_map.values()))
        else:
            progress({"stage": "index", "total": len(artifacts_map), "completed": 0})
            project_idx.build(list(artifacts_map.values()), on_artifact=progress)
        collected_diagnostics.extend(project_idx.diagnostics)
    except Exception as err:
        print(f"Unexpected internal error building project index: {err}", file=sys.stderr)
        return 6

    artifact_coverage = project_idx.get_artifact_coverage(active_rules)

    try:
        if progress is not None:
            progress({"stage": "rules"})
        ctx = ScanContext(
            scan_root=scan_root,
            config=cfg,
            artifacts=artifacts_map,
            project_index=project_idx,
            diagnostics=collected_diagnostics,
        )
        findings, diagnostics = execute_rules(ctx, selected_rule_ids=selected_rule_ids)
        if not cfg.similarity.enabled:
            for rule_id in SIMILARITY_RULES.intersection(active_rule_ids):
                ctx.rule_coverage.setdefault(rule_id, {"status": "not_applicable", "reason": "similarity_disabled"})
    except Exception as err:
        print(f"Unexpected internal error executing rules: {err}", file=sys.stderr)
        return 6

    completed_at = datetime.now(timezone.utc).isoformat()
    sorted_findings = sort_findings_deterministically(findings)
    ci_failed = has_failing_finding(sorted_findings, fail_on)

    json_report_dict = generate_json_report(
        scan_root=".",
        config_path=cfg.config_path,
        artifacts_scanned=len(artifacts_map),
        findings=sorted_findings,
        diagnostics=diagnostics,
        started_at=started_at,
        completed_at=completed_at,
        rule_mode=rule_mode,
        active_rule_ids=active_rule_ids,
        artifact_coverage=artifact_coverage,
        rule_coverage=ctx.rule_coverage,
    )

    output_path = args.output
    if not output_path:
        output_path = str(Path(scan_root) / "evalproof_report.json")

    try:
        if progress is not None:
            progress({"stage": "report"})
        output_file_path = Path(output_path)
        if not output_file_path.is_absolute():
            output_file_path = Path.cwd() / output_file_path
        write_json_report(output_file_path, json_report_dict)
    except Exception as err:
        print(f"Error writing output to '{output_path}': {err}", file=sys.stderr)
        return 5

    if args.json:
        if not args.output:
            print(json.dumps(json_report_dict, indent=2, ensure_ascii=False))
        else:
            print(f"Scan complete. JSON report written to {args.output}")
    else:
        summary_text = render_terminal_summary(
            scan_root=scan_root,
            artifacts_scanned=len(artifacts_map),
            findings=sorted_findings,
            diagnostics=diagnostics,
            output_json_path=str(output_file_path),
            fail_on=fail_on,
            ci_failed=ci_failed,
            no_color=args.no_color,
            rule_mode=rule_mode,
            active_rule_ids=active_rule_ids,
            artifact_coverage=artifact_coverage,
            rule_coverage=ctx.rule_coverage,
        )
        print(summary_text)

    return 1 if ci_failed else 0


def run_profile(args: argparse.Namespace) -> int:
    started_at = datetime.now(timezone.utc).isoformat()
    root = Path(args.path).resolve()
    if not root.is_dir():
        print("Error: Profile root directory not found or unreadable.", file=sys.stderr)
        return 4
    try:
        cfg = load_config(str(root), explicit_config_path=args.config)
        validate_schema_artifact_paths(str(root), cfg)
    except Exception as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 3
    cfg = deepcopy(cfg)
    cfg.similarity.enabled = False
    output = Path(args.output) if args.output else root / "evalproof_profile.json"
    output = output.resolve()
    try:
        candidates = discover_files(str(root), cfg)
    except Exception:
        print("Error: Could not discover profile artifacts.", file=sys.stderr)
        return 4
    artifacts = []
    diagnostics = []
    for path in candidates:
        if (root / path).resolve() == output:
            continue
        artifact = create_artifact_from_file(str(root), path, cfg)
        if artifact and "configuration" not in artifact.roles and artifact.roles.intersection(
            {"training_dataset", "evaluation_dataset", "benchmark_dataset"}
        ):
            artifacts.append(artifact)
            diagnostics.extend(artifact.diagnostics)
    try:
        index = ProjectIndex(cfg, scan_root=str(root))
        index.build(artifacts)
        diagnostics.extend(index.diagnostics)
        measurements = collect_measurements(index)
        report = generate_profile_report(
            cfg.config_path, index.get_artifact_coverage([]), measurements, diagnostics,
            started_at, datetime.now(timezone.utc).isoformat(),
        )
        encoded = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
    except Exception:
        print("Unexpected internal error producing dataset profile.", file=sys.stderr)
        return 6
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(encoded, encoding="utf-8")
    except OSError:
        print(f"Error writing profile output to '{output}'.", file=sys.stderr)
        return 5
    if args.json:
        print(f"Profile complete. JSON report written to {args.output}" if args.output else encoded)
    else:
        print(render_profile_summary(str(root), report, str(output)))
    return 0


def _read_comparison_input(path: Path):
    if not S_ISREG(path.stat().st_mode):
        raise OSError("Report must be a regular file.")
    with path.open("rb") as stream:
        data = stream.read(MAX_COMPARE_REPORT_BYTES + 1)
    if len(data) > MAX_COMPARE_REPORT_BYTES:
        raise InvalidReport("Report exceeds the 64 MiB input limit.")
    document, kind, version = decode_document(data)
    parse = parse_profile if kind == "profile" else parse_scan
    return kind, parse(document, version)


def run_compare(args: argparse.Namespace) -> int:
    paths = (Path(args.baseline), Path(args.candidate))
    output = Path(args.output) if args.output else None
    inputs = []
    for label, path in zip(("Baseline", "Candidate"), paths):
        try:
            inputs.append(_read_comparison_input(path))
        except OSError:
            print(f"{label} report could not be read.", file=sys.stderr)
            return 4
        except InvalidReport as error:
            print(f"{label} report: {error}", file=sys.stderr)
            return 3

    (kind, baseline), (right_kind, candidate) = inputs
    if kind != right_kind:
        print("Compare requires two reports of the same type.", file=sys.stderr)
        return 3
    compare = compare_profiles if kind == "profile" else compare_scans
    report = compare(baseline, candidate)
    if output is not None:
        try:
            if output_is_input(output, paths):
                print("Invalid CLI usage: output must not overwrite an input report.", file=sys.stderr)
                return 2
            write_json_report(output, report)
        except (OSError, RuntimeError):
            print("Error writing comparison report.", file=sys.stderr)
            return 5
        print(f"Comparison report written to {output}")
    elif args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2, allow_nan=False))
    else:
        print(render_comparison_summary(report))
    return 0


def main(sys_args: Optional[List[str]] = None, *, progress=None) -> int:
    if sys_args is None:
        sys_args = sys.argv[1:]

    parser = argparse.ArgumentParser(
        prog="evalproof",
        description="EvalProof static preflight scanner for LLM evaluation artifacts",
        add_help=True,
    )

    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")
    scan_parser = subparsers.add_parser("scan", help="Scan repository for contamination and trust issues")
    subparsers.add_parser("rules", help="List built-in EvalProof rules")
    profile_parser = subparsers.add_parser("profile", help="Profile dataset artifacts without executing trust rules")
    profile_parser.add_argument("path", nargs="?", default=".", help="Dataset root directory (default: current working directory)")
    profile_parser.add_argument("--config", type=str, help="Use an explicit configuration file.")
    profile_parser.add_argument("--json", action="store_true", help="Write JSON profile to stdout.")
    profile_parser.add_argument("--output", type=str, help="Write JSON profile to a file. Requires --json.")
    profile_parser.add_argument("--no-color", action="store_true", help="Disable terminal colors.")
    compare_parser = subparsers.add_parser("compare", help="Compare two existing profile or scan reports")
    compare_parser.add_argument("baseline", help="Baseline EvalProof report.")
    compare_parser.add_argument("candidate", help="Candidate EvalProof report of the same type.")
    compare_parser.add_argument("--json", action="store_true", help="Emit a JSON comparison report.")
    compare_parser.add_argument("--output", help="Write the comparison to this file. Requires --json.")

    scan_parser.add_argument("path", nargs="?", default=".", help="Scan root directory (default: current working directory)")
    scan_parser.add_argument("--config", type=str, help="Use an explicit configuration file.")
    scan_parser.add_argument("--json", action="store_true", help="Write JSON report to stdout.")
    scan_parser.add_argument("--output", type=str, help="Write JSON report to a file. Requires --json.")
    scan_parser.add_argument("--fail-on", type=str, help="Override configured failing severity.")
    scan_parser.add_argument("--no-color", action="store_true", help="Disable terminal colors.")
    scan_parser.add_argument("--rules", type=str, help="Run only the selected comma-separated rule ids.")
    scan_parser.add_argument("--file", dest="files", action="append",
                             help="Scan a literal file under the root. Repeat to choose multiple files.")
    subparsers.add_parser("gui", help="Open the local desktop scanner")

    try:
        parsed_args = parser.parse_args(sys_args)
    except SystemExit as error:
        return 0 if error.code == 0 else 2

    if parsed_args.command == "rules":
        print(render_rules_listing())
        return 0
    if parsed_args.command == "gui":
        from evalproof.desktop import launch
        return launch()

    if parsed_args.command not in {"scan", "profile", "compare"}:
        print("Invalid command. Available commands: scan, rules, profile, compare, gui", file=sys.stderr)
        return 2

    if parsed_args.output and not parsed_args.json:
        print("Invalid CLI usage: --output requires --json.", file=sys.stderr)
        return 2

    if parsed_args.command == "scan" and parsed_args.fail_on and parsed_args.fail_on.lower() not in ALLOWED_SEVERITIES:
        print(f"Invalid CLI usage: invalid --fail-on value '{parsed_args.fail_on}'.", file=sys.stderr)
        return 2

    try:
        if parsed_args.command == "compare":
            return run_compare(parsed_args)
        if parsed_args.command == "profile":
            return run_profile(parsed_args)
        return run_scan(parsed_args) if progress is None else run_scan(parsed_args, progress=progress)
    except FileNotFoundError as err:
        print(f"File not found: {err}", file=sys.stderr)
        return 4
    except ConfigError as err:
        print(f"Configuration error: {err}", file=sys.stderr)
        return 3
    except Exception as err:
        print(f"Unexpected internal error: {err}", file=sys.stderr)
        return 6


if __name__ == "__main__":
    sys.exit(main())
