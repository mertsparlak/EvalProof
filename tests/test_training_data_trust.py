import json

import yaml

from evalproof.cli import main


GROUP = "contamination.split_group_overlap"
LABEL = "dataset.training_label_inconsistency"


def run(root, tmp_path, train, test):
    artifacts = []
    for split, role, rows in [("train", "training_dataset", train), ("test", "evaluation_dataset", test)]:
        path = f"{split}.jsonl"
        (root / path).write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        artifact = {
            "path": path, "roles": [role], "split": split,
            "group_field": ["meta", "source"],
            "model_input": {"fields": ["policy", "prompt"]},
        }
        if split == "train":
            artifact["training_target"] = {"field": ["meta", "label"], "values": ["ALLOW", "BLOCK"]}
        artifacts.append(artifact)
    (root / "evalproof.yaml").write_text(yaml.safe_dump({"artifacts": artifacts}), encoding="utf-8")
    output = tmp_path / "result.json"
    code = main(["scan", str(root), "--rules", f"{GROUP},{LABEL}", "--json", "--output", str(output)])
    return code, json.loads(output.read_text(encoding="utf-8"))


def record(prompt, label=None, source=None, policy="policy one"):
    return {"policy": policy, "prompt": prompt, "meta": {"source": source, "label": label}}


def test_group_overlap_uses_explicit_group_and_ignores_same_split(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    code, report = run(root, tmp_path, [
        record("first generated item", source="private-group"), record("second item", source="private-group"),
        record("one local row", source="train-only"), record("another local row", source="train-only"),
    ], [record("unrelated words", source="private-group"), record("no group")])
    assert code == 1
    assert [finding["rule_id"] for finding in report["findings"]] == [GROUP]
    evidence = report["findings"][0]["evidence"]
    assert evidence["source_match_count"] == 2
    assert evidence["affected_target_rows"] == 1
    assert "private-group" not in json.dumps(report)
    pair = report["scan"]["rule_coverage"][GROUP]["pairs"][1]
    assert pair["status"] == "partial"
    assert pair["target"]["excluded"] == {"missing": 1}


def test_training_label_conflict_uses_same_input_and_one_declared_label(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    code, report = run(root, tmp_path, [
        record("shared private input", "ALLOW"),
        record("shared private input", "BLOCK"),
        record("shared private input", "BLOCK", policy="policy two"),
        record("shared private input", ["ALLOW", "BLOCK"]),
        record("shared private input", "free-form output"),
        record("another input", "ALLOW"),
    ], [])
    assert code == 1
    assert [finding["rule_id"] for finding in report["findings"]] == [LABEL]
    evidence = report["findings"][0]["evidence"]
    assert evidence["conflicting_target_count"] == 2
    assert evidence["affected_training_rows"] == 2
    coverage = report["scan"]["rule_coverage"][LABEL]
    assert coverage["training"]["comparable_rows"] == 4
    assert coverage["training"]["excluded"] == {"outside_label_vocabulary": 1, "unsupported": 1}
    assert "shared private input" not in json.dumps(report)
