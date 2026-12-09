import json

import yaml

from evalproof import cli


RULE = "contamination.split_input_overlap"


def artifact(name, split, **model_input):
    role = "training_dataset" if split == "train" else "evaluation_dataset"
    return {"path": name, "roles": [role], "split": split, "model_input": model_input}


def write_lines(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def scan(root, artifacts, output, **settings):
    config = {"artifacts": artifacts, "similarity": {"enabled": False}, **settings}
    (root / "evalproof.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    code = cli.main(["scan", str(root), "--rules", RULE, "--json", "--output", str(output)])
    return code, json.loads(output.read_text(encoding="utf-8"))


def test_unique_impact_across_three_splits_and_multiple_shards(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    inputs = [artifact("train.jsonl", "train", fields=["text"]),
              artifact("shard.jsonl", "train", fields=["text"]),
              artifact("validation.jsonl", "validation", fields=["prompt"]),
              artifact("test.jsonl", "test", fields=["input"])]
    write_lines(root / "train.jsonl", [{"text": "private example", "id": i} for i in range(39)])
    write_lines(root / "shard.jsonl", [{"text": "private example", "id": 39}])
    write_lines(root / "validation.jsonl", [{"prompt": "private example"}])
    write_lines(root / "test.jsonl", [{"input": "private example", "id": 42}, {"input": "clean"}, {}, {"input": []}])
    output = tmp_path / "report.json"
    code, report = scan(root, inputs, output)
    assert code == 1
    coverage = report["scan"]["rule_coverage"][RULE]
    assert coverage["status"] == "partial"
    pair = next(pair for pair in coverage["pairs"] if pair["splits"] == ["train", "test"])
    assert pair["target"]["total_rows"] == 4
    assert pair["target"]["comparable_rows"] == 2
    assert pair["target"]["excluded"]["missing"] == 1
    assert pair["target"]["excluded"]["unsupported"] == 1
    assert pair["affected_target_rows"] == 1
    assert pair["affected_target_ratio"] == 0.5
    assert coverage["affected_target_rows"] == 2
    assert len(report["findings"]) == 3
    match = next(f["evidence"] for f in report["findings"] if f["evidence"]["splits"] == ["train", "test"])
    assert match["source_match_count"] == 40
    assert match["evidence_truncated"]
    assert "private example" not in json.dumps(report)
    original = cli.discover_files
    monkeypatch.setattr(cli, "discover_files", lambda *a: list(reversed(original(*a))))
    _, repeated = scan(root, inputs, output)
    for item in [report, repeated]:
        del item["scan"]["started_at"], item["scan"]["completed_at"]
    assert report == repeated


def test_chat_projection_preserves_context_order_and_exact_characters(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    settings = {"messages": {"field": "messages", "roles": ["system", "user"]}}
    inputs = [artifact("train.jsonl", "train", **settings), artifact("test.jsonl", "test", **settings)]
    system = {"role": "system", "content": "policy"}
    user = {"role": "user", "content": "  code()"}
    write_lines(root / "train.jsonl", [{"messages": [system, user], "id": 1}])
    write_lines(root / "test.jsonl", [
        {"messages": [system, user, {"role": "assistant", "content": "target"}], "id": 2},
        {"messages": [user, system]},
        {"messages": [system, {**user, "content": "code()"}]},
        {"messages": [{**system, "content": "other policy"}, user]},
    ])
    _, report = scan(root, inputs, tmp_path / "report.json")
    pair = report["scan"]["rule_coverage"][RULE]["pairs"][1]
    assert pair["status"] == "applied"
    assert pair["affected_target_rows"] == 1
    assert pair["target"]["comparable_rows"] == 4
    assert report["findings"][0]["evidence"]["sample_target_rows"] == [{"path": "test.jsonl", "row": 1}]


def test_empty_and_truncated_split_report_denominators(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    inputs = [artifact("train.jsonl", "train", fields=["text"]), artifact("test.jsonl", "test", fields=["text"])]
    write_lines(root / "train.jsonl", [{"text": "ok"}, {"text": "truncated"}])
    write_lines(root / "test.jsonl", [])
    _, report = scan(root, inputs, tmp_path / "report.json", limits={"max_rows_per_artifact": 1})
    pair = report["scan"]["rule_coverage"][RULE]["pairs"][1]
    assert pair["status"] == "not_applicable"
    assert pair["source"]["total_rows"] is None
    assert pair["target"]["total_rows"] == 0
    assert pair["affected_target_ratio"] is None
