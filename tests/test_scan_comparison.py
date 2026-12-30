import json

import pytest

from evalproof import cli


RULE = "contamination.split_input_overlap"
OTHER_RULE = "dataset.sample_id_collision"


def scan(parent, name, rows, *, fields=("question",), rules=RULE, limits=None, rename=None):
    root = parent / name
    root.mkdir()
    config = {"artifacts": [], "similarity": {"enabled": False}}
    if limits:
        config["limits"] = limits
    for split, texts in rows.items():
        filename = f"{rename or split}.jsonl" if split == "train" else f"{split}.jsonl"
        (root / filename).write_text("".join(json.dumps({"question": text, "other": text, "id": i}) + "\n"
                                            for i, text in enumerate(texts)), encoding="utf-8")
        config["artifacts"].append({
            "path": filename, "split": split, "model_input": {"fields": list(fields)},
            "roles": ["training_dataset" if split == "train" else "evaluation_dataset"],
        })
    config_path = root / "evalproof.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    output = parent / f"{name}.json"
    assert cli.main(["scan", str(root), "--config", str(config_path), "--rules", rules,
                     "--json", "--output", str(output)]) in (0, 1)
    return output


def compare(before, after, capsys):
    capsys.readouterr()
    assert cli.main(["compare", str(before), str(after), "--json"]) == 0
    encoded = capsys.readouterr().out
    return json.loads(encoded), encoded


def direction(report, source="train", target="test"):
    return next(row for row in report["changes"] if row.get("splits") == [source, target])


def edit(path, change):
    report = json.loads(path.read_bytes())
    change(report)
    path.write_text(json.dumps(report), encoding="utf-8")


def test_exact_groups_survive_row_movement_and_track_directional_impact(tmp_path, capsys, monkeypatch):
    before = scan(tmp_path, "baseline", {"train": ["private retained", "removed", "added"],
                    "test": ["removed", "first", "private retained"], "validation": ["private retained"]})
    after = scan(tmp_path, "candidate", {"train": ["added", "private retained", "removed"],
                   "test": ["private retained", "first", "added", "private retained"],
                   "validation": ["private retained"]}, rules=RULE + "," + OTHER_RULE)

    def forbidden(*args, **kwargs):
        pytest.fail("Compare must not run a scan or read its inputs")

    monkeypatch.setattr(cli, "run_scan", forbidden)
    monkeypatch.setattr(cli, "load_config", forbidden)
    report, encoded = compare(before, after, capsys)
    assert report["comparison"]["input_type"] == "scan"
    assert "private retained" not in encoded and "input_hash" not in encoded and str(tmp_path) not in encoded
    pair = direction(report)
    assert pair["status"] == "comparable" and pair["reasons"] == []
    assert pair["baseline"]["affected_target_rows"] == 2
    assert pair["candidate"]["affected_target_rows"] == 3
    assert pair["delta"] == {"affected_target_rows": 1, "affected_target_ratio": pytest.approx(3/4 - 2/3)}
    assert pair["groups"]["counts"] == {"added": 1, "no_longer_observed": 1, "retained": 1}
    assert pair["groups"]["retained_impact_changed"] == 1
    retained, = pair["groups"]["representatives"]["retained"]
    assert retained["baseline"]["finding_fingerprint"] != retained["candidate"]["finding_fingerprint"]
    assert retained["baseline"]["affected_target_rows"] == 1
    assert retained["candidate"]["affected_target_rows"] == 2
    assert direction(report, "validation", "test")["candidate"]["affected_target_rows"] == 2
    rule = next(row for row in report["changes"] if row["rule_id"] == OTHER_RULE)
    assert rule == {"type": "rule_observation", "rule_id": OTHER_RULE, "status": "observed_only",
                    "baseline": None, "candidate": 0}
    edit(after, lambda doc: (doc["findings"].reverse(), doc["scan"]["rule_coverage"][RULE]["pairs"].reverse(),
                             doc["scan"]["rules"]["ids"].reverse(), doc["scan"].update(started_at="ignored")))
    assert compare(before, after, capsys)[1] == encoded
    assert cli.main(["compare", str(before), str(after)]) == 0
    visible = capsys.readouterr().out
    assert "1 added, 1 no longer observed, 1 retained (1 changed impact)" in visible
    assert "CI result" not in visible


@pytest.mark.parametrize(("options", "expected"), [
    ({"fields": ("other",)}, "model_input_mismatch"),
    ({"rename": "train-alternate"}, "artifact_scope_mismatch"),
    ({"limits": {"max_rows_per_artifact": 1}}, "candidate_coverage_not_applied"),
    ({"rules": OTHER_RULE}, "candidate_rule_inactive"),
])
def test_scan_abstains_on_scope_mismatch(tmp_path, capsys, options, expected):
    rows = {"train": ["same", "extra"], "test": ["same", "different"]}
    before = scan(tmp_path, "baseline", rows)
    after = scan(tmp_path, "candidate", rows, **options)
    report, _ = compare(before, after, capsys)
    pair = direction(report)
    assert pair["status"] == "not_comparable" and expected in pair["reasons"]
    assert pair["delta"] is None and pair["groups"] is None
    assert direction(report, "train", "validation")["status"] == "not_comparable"


@pytest.mark.parametrize(("change", "reason"), [
    (lambda doc: doc["tool"].update(version="0.9.0"), "tool_version_mismatch"),
    (lambda doc: doc["scan"]["rule_coverage"].clear(), "candidate_missing_pair_coverage"),
    (lambda doc: doc["scan"]["rule_coverage"][RULE]["model_inputs"].clear(), "candidate_missing_model_input"),
    (lambda doc: doc["findings"].clear(), "candidate_group_count_mismatch"),
    (lambda doc: doc["findings"].append(doc["findings"][0]), "candidate_invalid_group_evidence"),
    (lambda doc: doc["findings"][0]["evidence"].pop("input_hash"), "candidate_invalid_group_evidence"),
])
def test_incomplete_or_ambiguous_evidence_cannot_imply_a_resolved_group(tmp_path, capsys, change, reason):
    rows = {"train": ["same"], "test": ["same"]}
    before = scan(tmp_path, "baseline", rows)
    after = scan(tmp_path, "candidate", rows)
    edit(after, change)
    report, _ = compare(before, after, capsys)
    pair = direction(report)
    assert pair["status"] == "not_comparable" and reason in pair["reasons"]
    assert pair["delta"] is None and pair["groups"] is None


def test_capped_row_evidence_and_representatives_keep_full_group_totals(tmp_path, capsys):
    groups = [f"group {i}" for i in range(12)]
    before = scan(tmp_path, "baseline", {"train": groups, "test": ["different"]})
    after = scan(tmp_path, "candidate", {"train": groups, "test": groups + [groups[0]] * 30})
    assert any(finding["evidence"]["evidence_truncated"] for finding in json.loads(after.read_bytes())["findings"])
    report, _ = compare(before, after, capsys)
    pair = direction(report)
    assert pair["status"] == "comparable" and pair["baseline"]["affected_target_rows"] == 0
    assert pair["candidate"]["affected_target_rows"] == 42
    assert pair["groups"]["counts"] == {"added": 12, "no_longer_observed": 0, "retained": 0}
    assert len(pair["groups"]["representatives"]["added"]) == 10


def test_compare_rejects_mixed_types_and_inconsistent_rule_scope(tmp_path, capsys):
    actual_scan = scan(tmp_path, "baseline", {"train": ["same"], "test": ["same"]})
    profile = tmp_path / "profile.json"
    assert cli.main(["profile", str(tmp_path / "baseline"), "--json", "--output", str(profile)]) == 0
    capsys.readouterr()
    assert cli.main(["compare", str(actual_scan), str(profile)]) == 3
    assert "same type" in capsys.readouterr().err
    edit(actual_scan, lambda doc: doc["scan"]["rules"]["ids"].clear())
    assert cli.main(["compare", str(actual_scan), str(actual_scan)]) == 3
    assert "active rule" in capsys.readouterr().err
