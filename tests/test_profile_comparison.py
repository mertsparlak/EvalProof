import json
import os
from pathlib import Path

import pytest

import evalproof.cli as cli


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def make_profile(parent, name, rows=10, duplicates=0):
    root = parent / name
    root.mkdir()
    (root / "train.jsonl").write_text(
        "".join(json.dumps({"id": i, "question": f"Question {i}?"}) + "\n"
                for i in [*range(rows - duplicates), *([0] * duplicates)]),
        encoding="utf-8",
    )
    output = parent / f"{name}.json"
    assert cli.main(["profile", str(root), "--json", "--output", str(output)]) == 0
    return output


def edit_profile(path, f):
    report = json.loads(path.read_text(encoding="utf-8"))
    f(report)
    write_json(path, report)


def measure(report, name):
    return next(row for row in report["measurements"] if row["measurement_id"] == "dataset." + name)


def results(report, metric, component=None):
    return next(row for row in report["changes"] if row.get("measurement_id") == "dataset." + metric
                and row["component"] == component)


def compare(before, after, *options):
    return cli.main(["compare", str(before), str(after), *map(str, options)])


@pytest.mark.parametrize("subcommand", ["scan", "profile"])
def test_default_discovery_does_not_index_comparison_exports(tmp_path, subcommand):
    profile_path = make_profile(tmp_path, "baseline")
    root = tmp_path / "baseline"
    other_json = root / "evaluation_data.json"
    write_json(other_json, [{"question": "an intended dataset"}])
    output = tmp_path / "scan_or_profile.json"
    args = [subcommand, str(root), "--json", "--output", str(output)]
    assert cli.main(args) == 0
    before = json.loads(output.read_bytes())[subcommand]["artifacts"]
    assert any(artifact["path"] == other_json.name for artifact in before)
    (root / "exports").mkdir()
    for folder in (root, root / "exports"):
        path = folder / "evalproof_comparison.json"
        assert compare(profile_path, profile_path, "--json", "--output", path) == 0
        assert path.exists()
    assert cli.main(args) == 0
    assert json.loads(output.read_bytes())[subcommand]["artifacts"] == before


def forbidden(*args, **kwargs):
    pytest.fail("Compare must not inspect datasets, config, or execute rules")


def test_compares_real_profiles_without_reopening_datasets(tmp_path, capsys, monkeypatch):
    before = make_profile(tmp_path, "baseline", 100, 5)
    after = make_profile(tmp_path, "candidate", 120, 9)
    for filename in tmp_path.glob("*/train.jsonl"):
        filename.unlink()
    for name in ("discover_files", "load_config", "execute_rules"):
        monkeypatch.setattr(cli, name, forbidden)
    capsys.readouterr()

    assert compare(before, after) == 0
    summary = capsys.readouterr().out
    assert "EvalProof Profile Comparison" in summary and "+2.50 pp" in summary
    assert "CI result" not in summary
    assert {p.name for p in tmp_path.glob("*.json")} == {"baseline.json", "candidate.json"}
    assert compare(before, after, "--json") == 0
    printed = capsys.readouterr().out
    report = json.loads(printed)
    assert set(report) == {"schema_version", "report_type", "tool", "comparison", "summary", "changes"}
    assert report["schema_version"] == "1.0" and report["report_type"] == "comparison"
    assert report["comparison"]["input_type"] == "profile"
    count = results(report, "row_count")
    rate = results(report, "exact_duplicate_rate")
    assert count["delta"] == 20
    assert (rate["baseline"]["population_count"], rate["candidate"]["population_count"]) == (100, 120)
    assert rate["delta"] == pytest.approx(.025)
    assert results(report, "canonical_field_coverage", "question")["delta"] == 0
    assert results(report, "artifact_fingerprint")["status"] == "different"
    assert results(report, "artifact_fingerprint")["delta"] is None

    def reshuffle(doc):
        doc["profile"]["started_at"] = "ignored timestamp"
        doc["profile"]["artifacts"].reverse()
        doc["measurements"].reverse()
        for measurement in doc["measurements"]:
            measurement["parameters"] = dict(reversed(list(measurement["parameters"].items())))
    edit_profile(after, reshuffle)
    assert compare(before, after, "--json") == 0
    assert capsys.readouterr().out == printed
    assert compare(before, after, "--json", "--output", tmp_path / "diff.json") == 0
    assert json.loads((tmp_path / "diff.json").read_text(encoding="utf-8")) == report
    assert str(tmp_path) not in printed and "ignored timestamp" not in printed


def test_mismatch_and_partial_coverage_keep_observations_without_deltas(tmp_path, capsys):
    before = make_profile(tmp_path, "baseline")
    after = make_profile(tmp_path, "candidate")
    capsys.readouterr()

    def change_metadata(doc):
        artifact = doc["profile"]["artifacts"][0]
        artifact["roles"] = ["evaluation_dataset"]
        artifact["index_status"] = "partial"
        m = measure(doc, "exact_duplicate_rate")
        m.update(method="normalized_row_duplicates/v2", unit="percent", parameters={"changed": True})
        m.update(coverage={"status": "partial"}, value=None)
        measure(doc, "artifact_fingerprint")["evidence"]["fingerprint_basis"] = "parsed_object"
    edit_profile(after, change_metadata)
    assert compare(before, after, "--json") == 0
    report = json.loads(capsys.readouterr().out)
    rate = results(report, "exact_duplicate_rate")
    assert rate["reasons"] == [
        "incomplete_coverage", "method_mismatch", "missing_value", "parameters_mismatch",
        "role_mismatch", "unit_mismatch",
    ]
    assert rate["status"] == "not_comparable" and rate["delta"] is None
    assert rate["baseline"]["value"] == 0 and rate["candidate"]["value"] is None
    assert rate["candidate"]["index_status"] == "partial"
    assert "fingerprint_basis_mismatch" in results(report, "artifact_fingerprint")["reasons"]


def test_artifact_and_field_scope_are_not_inferred(tmp_path, capsys):
    before = make_profile(tmp_path, "baseline")
    after = make_profile(tmp_path, "candidate")
    for root, file in (("baseline", "test.jsonl"), ("candidate", "validation.jsonl")):
        (tmp_path / root / file).write_text("{}\n", encoding="utf-8")
        assert cli.main(["profile", str(tmp_path / root), "--json", "--output", str(tmp_path / f"{root}.json")]) == 0

    def scope_change(doc):
        m = next(row for row in doc["measurements"] if row["artifact_path"] == "train.jsonl"
                 and row["measurement_id"] == "dataset.input_character_lengths")
        m["scope"] = {"type": "field", "field": "question"}
    edit_profile(after, scope_change)
    capsys.readouterr()
    assert compare(before, after, "--json") == 0
    report = json.loads(capsys.readouterr().out)
    artifacts = {row["artifact_path"]: row["status"] for row in report["changes"] if row["type"] == "artifact"}
    assert artifacts == {"test.jsonl": "baseline_only", "validation.jsonl": "candidate_only", "train.jsonl": "matched"}
    rows = [row for row in report["changes"] if row.get("measurement_id") == "dataset.input_character_lengths"]
    assert {row["status"] for row in rows} == {"candidate_only", "baseline_only"}
    assert all(row["delta"] is None and row["artifact_path"] == "train.jsonl" for row in rows)


def test_zero_denominators_and_private_unknown_values(tmp_path, capsys):
    before = make_profile(tmp_path, "baseline", rows=0)
    after = make_profile(tmp_path, "candidate", rows=0)

    def add_unknown(doc):
        doc["measurements"].append({**measure(doc, "row_count"),
            "measurement_id": "dataset.categorical_distribution", "value": {"raw": "private category"}})
        measure(doc, "row_count")["evidence"]["raw"] = "private evidence"
    edit_profile(after, add_unknown)
    capsys.readouterr()
    assert compare(before, after, "--json") == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert "private" not in output
    assert report["summary"]["unsupported_measurements"] == {"baseline": 0, "candidate": 1}
    assert results(report, "row_count")["delta"] == 0
    assert results(report, "exact_duplicate_rate")["reasons"] == ["missing_value"]
    assert results(report, "input_character_lengths", "p95")["delta"] is None


@pytest.mark.parametrize("content", [b"{", b'{"a":0,"a":1}', b'{"v":NaN}', b'{"v":1e999}', b"\xff",
    b'{"schema_version":"1.0","scan":{}}', b'{"report_type":"profile","schema_version":"2.0"}'])
def test_rejects_bad_inputs(tmp_path, capsys, content):
    first = tmp_path / "input.json"
    first.write_bytes(content)
    output = tmp_path / "diff.json"
    assert compare(first, first, "--json", "--output", output) == 3
    assert not output.exists() and "Baseline report:" in capsys.readouterr().err


@pytest.mark.parametrize("path", ["../data", "/data", "a/./b", "a//b", "C:/data", "a\\b", "a\x1b"])
def test_invalid_report_path_is_rejected(tmp_path, path):
    first = make_profile(tmp_path, "input")
    edit_profile(first, lambda doc: doc["profile"]["artifacts"][0].update(path=path))
    assert compare(first, first) == 3


def test_duplicate_measurement_identity_and_wrong_known_type(tmp_path):
    first = make_profile(tmp_path, "input")
    edit_profile(first, lambda doc: measure(doc, "row_count").update(value=True))
    assert compare(first, first) == 3
    edit_profile(first, lambda doc: (measure(doc, "row_count").update(value=10),
                                     doc["measurements"].append(measure(doc, "row_count"))))
    assert compare(first, first) == 3


def test_cli_failures_and_hardlink_protection(tmp_path, monkeypatch):
    first = make_profile(tmp_path, "baseline")
    alias = tmp_path / "alias.json"
    os.link(first, alias)
    previous = first.read_bytes()
    assert compare(first, first, "--json", "--output", alias) == 2
    assert alias.read_bytes() == first.read_bytes() == previous
    assert compare(first, first, "--json", "--output", first) == 2
    assert compare(first, first, "--output", "ignored.json") == 2
    assert compare(first, first, "--fail-on", "high") == 2
    assert compare(first, Path("missing-profile.json")) == 4
    assert compare(tmp_path, first) == 4
    assert compare(first, first, "--json", "--output", tmp_path) == 5
    first.write_bytes(b"\xef\xbb\xbf" + previous)
    assert compare(first, first) == 0
    monkeypatch.setattr(cli, "MAX_COMPARE_REPORT_BYTES", len(previous))
    assert compare(first, first) == 3
    first.write_bytes(previous)
    assert compare(first, first) == 0
