from collections import Counter
import json

import pytest

from evalproof.cli import main
from evalproof.rules.train_eval_near_duplicate import RULE_ID, _annotate_pair
from evalproof.template_similarity import CONTENT, REVIEW, TEMPLATE, classify, observe_input


SHELL = (
    "Format the museum inventory using the fixed catalog convention below. List the accession department "
    "and exhibition location. Preserve the calendar terms, attribution labels, and condition notes in the "
    "same sequence. Keep dates beside each loan and identify the storage room after the opening hours. "
    "The catalog manager expects accessibility information, contact details, and conservation summaries "
    "for requested exhibits. For sculpture use dimensions and material; for prints use edition and ink. "
    "Return a brief description of packaging, photography permissions, insurance confirmation, and "
    "climate control requirements. Mark entries pending approval as provisional and finish with archival "
    "references, donor credits, gallery number, transport instructions, and the reviewing conservator."
)
STORY = (
    "Mira traced the watermark across an old map and linked the southern island to a lighthouse "
    "with a brass compass buried under stairs."
)
OTHER = (
    "Urban sparrows often survive cold winter mornings by gathering near railway gardens and "
    "feeding on sunflower seeds left beside neighborhood hedges."
)
EXACT_RULE = "contamination.train_eval_overlap"
INTERNAL_RULE = "contamination.duplicate_train_near_duplicate"


def record(payload, *, changed="", declared=True):
    value = {"prompt": f"{SHELL}\nInput: {payload}\nOutput: {changed}"}
    if declared:
        value["payload"] = payload
    return value


def setup_scan(root, train, test):
    for name, rows in (("train", train), ("test", test)):
        (root / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def scan(root, enabled, rules=RULE_ID, severity=None):
    cfg = {
        "include": ["train.jsonl", "test.jsonl"],
        "similarity": {"focus_fields": ["prompt"], "threshold": .75},
        "artifacts": [
            {"path": f"{name}.jsonl", "roles": [role], "split": name, "model_input": {"fields": ["payload"]}}
            for name, role in (("train", "training_dataset"), ("test", "evaluation_dataset"))
        ],
    }
    if enabled is not None:
        cfg["similarity"]["template_aware"] = enabled
    if severity is not None:
        cfg["rules"] = {"severity": {RULE_ID: severity}}
    config = root / "config.json"
    output = root / "report.json"
    config.write_text(json.dumps(cfg), encoding="utf-8")
    if output.exists():
        output.unlink()
    code = main(["scan", str(root), "--rules", rules, "--config", str(config), "--json", "--output", str(output)])
    if not output.exists():
        return code, None
    report = json.loads(output.read_text(encoding="utf-8"))
    for key in ("started_at", "completed_at"):
        del report["scan"][key]
    return code, report


@pytest.mark.parametrize(("test_row", "kind", "code"), [
    (record(OTHER), TEMPLATE, 0),
    (record(STORY, changed="Use this format."), CONTENT, 1),
    (record(STORY, changed="Use this format.", declared=False), REVIEW, 0),
])
def test_scanner_preserves_candidates_and_classifies_declared_input(tmp_path, test_row, kind, code):
    setup_scan(tmp_path, [record(STORY)], [test_row])
    legacy_code, legacy = scan(tmp_path, None)
    assert legacy_code == 1
    assert scan(tmp_path, False) == (legacy_code, legacy)
    result, report = scan(tmp_path, True)
    assert result == code
    assert scan(tmp_path, True) == (result, report)
    finding, = report["findings"]
    evidence = finding["evidence"]
    assert evidence["near_duplicate_kind"] == kind
    assert finding["confidence"] == ("likely" if code else "heuristic")
    assert evidence["kind_counts"][kind] == evidence["overlap_count"] == 1
    representative = evidence["kind_representatives"][kind]
    assert representative["row"] == 1
    assert representative["similarity_score"] == evidence["highest_similarity_match"]["similarity_score"]
    assert representative["similarity_score"] == legacy["findings"][0]["evidence"]["similarity_score"]
    coverage = report["scan"]["rule_coverage"][RULE_ID]
    assert coverage["status"] == ("partial" if kind == REVIEW else "applied")
    assert coverage["template_aware"]["unobserved_pairs"] == int(kind == REVIEW)
    assert all(value not in json.dumps(report) for value in (SHELL, STORY, OTHER))


def test_opt_in_respects_severity_overrides_and_other_rules(tmp_path):
    setup_scan(tmp_path, [record(STORY), record(OTHER), record(STORY, changed="Use this format.")],
               [record(STORY)])
    rules = ",".join((RULE_ID, EXACT_RULE, INTERNAL_RULE))
    _, legacy = scan(tmp_path, False, rules)
    _, opted_in = scan(tmp_path, True, rules)
    other = lambda r: [f for f in r["findings"] if f["rule_id"] != RULE_ID]
    assert {finding["rule_id"] for finding in other(legacy)} == {EXACT_RULE, INTERNAL_RULE}
    assert other(legacy) == other(opted_in)
    setup_scan(tmp_path, [record(STORY)], [record(OTHER)])
    code, report = scan(tmp_path, True, severity="high")
    assert code == 1
    assert report["findings"][0]["severity"] == "high"
    assert report["findings"][0]["confidence"] == "heuristic"


def test_template_opt_in_requires_a_boolean(tmp_path):
    assert scan(tmp_path, "true") == (3, None)


def test_project_budget_reports_partial_instead_of_using_only_early_observations(tmp_path, monkeypatch):
    monkeypatch.setattr("evalproof.project_index.MAX_STORED_UNITS", 200)
    setup_scan(tmp_path, [record(STORY)], [record(OTHER)])
    code, report = scan(tmp_path, True)
    assert code == 0
    coverage = report["scan"]["rule_coverage"][RULE_ID]
    assert coverage["status"] == "partial"
    assert coverage["template_aware"]["observation_budget_exhausted"]
    assert not coverage["template_aware"]["observed_pairs"]
    assert report["findings"][0]["evidence"]["near_duplicate_kind"] == REVIEW


def test_ambiguous_span_and_meaningful_lexical_changes_are_not_promoted():
    assert observe_input(f"{STORY} {STORY}", STORY) is None
    assert observe_input("notebook", "book") is None
    assert observe_input(SHELL * 40, STORY) is None
    assert classify(observe_input("Input: A brief inquiry", "A brief inquiry"),
                    observe_input("User: A brief inquiry", "A brief inquiry"))[0] == REVIEW
    original = STORY + " Set the latch to 4."
    changed = STORY + " Set the latch to 5."
    assert classify(observe_input(original, original), observe_input(changed, changed))[0] == REVIEW
    indented = STORY + "\n    second line"
    unindented = STORY + "\nsecond line"
    assert classify(observe_input(indented, indented), observe_input(unindented, unindented))[0] == REVIEW


def test_group_representatives_include_candidates_beyond_evidence_cap():
    def observation(payload):
        return observe_input(SHELL + "\n" + payload, payload)

    source = observation(STORY)
    different = observation(OTHER)

    def group(rows):
        state = {}
        for row, score, observed in rows:
            _annotate_pair(state, {"path": "train.jsonl", "row": row, "similarity_score": score}, observed, source)
        return state

    rows = [(row, .95, different) for row in range(1, 21)] + [(21, .99, None), (22, .87, source)]
    result = group(rows)
    assert result == group(reversed(rows))
    assert result["kind_counts"] == Counter({TEMPLATE: 20, REVIEW: 1, CONTENT: 1})
    assert result["kind_representatives"][CONTENT]["row"] == 22
    assert result["kind_representatives"][CONTENT]["similarity_score"] == .87
    assert result["highest_similarity_match"]["row"] == 21
