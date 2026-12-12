import json

import pytest

from evalproof.cli import main
from evalproof.declared_input_similarity import THRESHOLD, assess_declared_pair, observe_declared_input
from evalproof.rules.train_eval_near_duplicate import RULE_ID


QUESTION = (
    "A museum catalog lists twenty paintings in the main gallery and sixteen in the annex. "
    "The curator moves 3 paintings from the annex. How many paintings remain in the annex?"
)
EXACT_RULE = "contamination.split_input_overlap"
INTERNAL_RULE = "contamination.duplicate_train_near_duplicate"


def write_rows(root, part, rows):
    (root / f"{part}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def run(root, *, enabled=True, template=False, fields=("question", "choices"), rules=RULE_ID,
        fail_on="high", threshold=.99):
    config = root / "config.json"
    output = root / "report.json"
    cfg = {
        "include": ["train.jsonl", "test.jsonl"],
        "similarity": {"threshold": threshold, "template_aware": template},
        "artifacts": [
            {"path": f"{split}.jsonl", "split": split, "roles": [role], "model_input": {"fields": list(fields)}}
            for split, role in (("train", "training_dataset"), ("test", "evaluation_dataset"))
        ],
    }
    if enabled is not None:
        cfg["similarity"]["declared_input_candidates"] = enabled
    config.write_text(json.dumps(cfg), encoding="utf-8")
    output.unlink(missing_ok=True)
    code = main(["scan", str(root), "--config", str(config), "--rules", rules,
                 "--json", "--output", str(output), "--fail-on", fail_on])
    if not output.exists():
        return code, None
    report = json.loads(output.read_text(encoding="utf-8"))
    for key in ("started_at", "completed_at"):
        del report["scan"][key]
    return code, report


def test_same_question_different_choices_is_review_and_keeps_scores_separate(tmp_path):
    train_choices = "A) eleven\nB) thirteen\nC) fifteen"
    test_choices = "A) twelve\nB) fourteen\nC) sixteen"
    write_rows(tmp_path, "train", [{"question": QUESTION, "choices": train_choices}])
    write_rows(tmp_path, "test", [{"question": QUESTION, "choices": test_choices}])
    code, report = run(tmp_path)
    assert code == 0
    assert run(tmp_path) == (code, report)
    finding, = report["findings"]
    assert finding["severity"] == "medium" and finding["confidence"] == "heuristic"
    ev = finding["evidence"]
    match, = ev["matched_training_records"]
    assert ev["configured_threshold"] == THRESHOLD
    assert ev["candidate_source"] == "declared_question"
    assert ev["similarity_score"] == match["similarity_score"] == 1.0
    assert match["options_score"] < 1 and not match["options_equal"]
    assert match["math_difference"] == "unchanged"
    serialized = json.dumps(report)
    assert all(value not in serialized for value in (QUESTION, train_choices, test_choices, "museum catalog"))
    assert run(tmp_path, fail_on="medium")[0] == 1


def test_different_expressions_without_prose_do_not_generate_reviews():
    left = observe_declared_input("What is the units digit of 6^5 + 9?", "A) 2\nB) 5")
    right = observe_declared_input("What is the units digit of 7^3 - 2?", "A) 2\nB) 5")
    assert assess_declared_pair(left, right) == ("insufficient_context", {})


@pytest.mark.parametrize(("left_token", "right_token", "difference"), [
    ("3", "7", "value_change"), ("+ 3", "- 3", "operator_change"),
])
def test_lexical_math_changes_are_evidence_not_proof(left_token, right_token, difference):
    left = observe_declared_input(QUESTION.replace("3 paintings", f"{left_token} paintings"))
    right = observe_declared_input(QUESTION.replace("3 paintings", f"{right_token} paintings"))
    kind, evidence = assess_declared_pair(left, right)
    assert kind == "review"
    assert evidence["math_difference"] == difference
    assert evidence["options_score"] is None and evidence["options_equal"] is None


def test_exact_and_train_internal_near_rules_are_independent(tmp_path):
    first = {"question": QUESTION, "prompt": QUESTION, "choices": "A) twelve\nB) thirteen"}
    second = {**first, "prompt": QUESTION + " Please answer."}
    write_rows(tmp_path, "train", [first, second])
    write_rows(tmp_path, "test", [first])
    rules = ",".join((RULE_ID, EXACT_RULE, INTERNAL_RULE))
    _, default = run(tmp_path, enabled=None, rules=rules, threshold=.85)
    _, explicit_off = run(tmp_path, enabled=False, rules=rules, threshold=.85)
    _, opted_in = run(tmp_path, rules=rules, threshold=.85)
    assert default == explicit_off

    def other_findings(report):
        return [finding for finding in report["findings"] if finding["rule_id"] != RULE_ID]

    assert {f["rule_id"] for f in other_findings(default)} == {EXACT_RULE, INTERNAL_RULE}
    assert other_findings(default) == other_findings(opted_in)
    assert all(finding["rule_id"] != RULE_ID for finding in opted_in["findings"])
    assert opted_in["scan"]["rule_coverage"][RULE_ID]["rejected_pairs"] == {"exact_input": 2}


def test_invalid_choices_in_one_row_do_not_fall_back_to_question_only(tmp_path):
    row = {"question": QUESTION, "choices": "A) twelve\nB) thirteen"}
    write_rows(tmp_path, "train", [row])
    write_rows(tmp_path, "test", [row, {**row, "choices": ["A) 3", "B) 7"]}])
    code, report = run(tmp_path)
    coverage = report["scan"]["rule_coverage"][RULE_ID]
    assert code == 0 and not report["findings"]
    assert coverage["status"] == "partial"
    assert coverage["indexed_rows"] == {"train.jsonl": 1, "test.jsonl": 1}
    assert coverage["incomplete_artifacts"] == ["test.jsonl"]


def test_budget_exhaustion_is_partial(tmp_path, monkeypatch):
    monkeypatch.setattr("evalproof.project_index.MAX_OBSERVATION_UNITS", 1)
    write_rows(tmp_path, "train", [{"question": QUESTION}])
    write_rows(tmp_path, "test", [{"question": QUESTION}])
    _, report = run(tmp_path, fields=("question",))
    assert report["scan"]["rule_coverage"][RULE_ID]["status"] == "partial"
    assert report["scan"]["rule_coverage"][RULE_ID]["reason"] == "input_observation_budget_exhausted"


def test_template_and_declared_input_profiles_cannot_be_enabled_together(tmp_path):
    assert run(tmp_path, template=True) == (3, None)
    assert run(tmp_path, enabled="true") == (3, None)


def test_short_question_with_changed_choices_is_review(tmp_path):
    question = "Where do green plants get the energy to make food?"
    write_rows(tmp_path, "train", [{"question": question, "choices": "A) sunlight\nB) soil"}])
    write_rows(tmp_path, "test", [{"question": question, "choices": "B) air\nA) sunlight"}])
    code, report = run(tmp_path)
    assert code == 0
    finding, = report["findings"]
    assert finding["severity"] == "medium" and finding["confidence"] == "heuristic"
    ev = finding["evidence"]
    assert ev["configured_threshold"] == .65
    assert ev["method_version"] == "declared_question_v3"
    match, = ev["matched_training_records"]
    assert match["review_basis"] == "short_question_shared_choice"
    assert match["shared_choice_count"] == 1 and not match["options_equal"]


@pytest.mark.parametrize(("left", "right", "choices_a", "choices_b"), [
    ("Which of the following statements is true?", "Which of the following statements is true?",
     "A) sunlight\nB) soil", "B) air\nA) sunlight"),
    ("Which device uses sunlight?", "Which device does not use sunlight?",
     "A) solar cell\nB) soil", "A) solar cell\nB) air"),
    ("Which objects should students safely recycle?", "Which objects should students not safely recycle?",
     "A) clean paper\nB) rubber", "A) clean paper\nB) air"),
    ("Which metal has the chemical symbol Co?", "Which metal has the chemical symbol CO?",
     "A) cobalt\nB) nickel", "A) cobalt\nB) copper"),
    ("Which plant part absorbs water?", "Which plant part absorbs water?",
     "A) roots\nB) none of the above", "A) stem\nB) none of the above"),
    ("Which plant part absorbs water?", "Which plant part absorbs water?",
     "roots\nleaves", "roots\nstem"),
    ("Which plant part absorbs water?", "Which plant part absorbs water?",
     "A) roots\nA) leaves", "A) roots\nB) stem"),
])
def test_short_question_ambiguous_witnesses_are_not_reported(left, right, choices_a, choices_b):
    assert assess_declared_pair(observe_declared_input(left, choices_a),
                                observe_declared_input(right, choices_b)) == ("insufficient_context", {})


def test_shared_passage_and_different_asks_do_not_generate_a_finding(tmp_path):
    passage = (
        "The museum stores drawings and maps in a spacious archive. The curator updates the inventory "
        "on Monday after the public exhibition has been open for several weeks."
    )
    train = {"question": passage + " Which department manages the insurance policy?",
             "choices": "A) finance office\nB) archive committee"}
    test = {"question": "Use the information below. " + passage + " What should visitors bring to the gallery?",
            "choices": "A) admission ticket\nB) travel guide"}
    write_rows(tmp_path, "train", [train])
    write_rows(tmp_path, "test", [test])
    code, report = run(tmp_path)
    assert code == 0 and not report["findings"]
    assert report["scan"]["rule_coverage"][RULE_ID]["rejected_pairs"] == {
        "shared_passage_different_question": 1
    }
    left = observe_declared_input(train["question"])
    right = observe_declared_input(test["question"])
    assert assess_declared_pair(left, right)[0] == "review"
    right = observe_declared_input(train["question"], test["choices"])
    left = observe_declared_input(train["question"], train["choices"])
    assert assess_declared_pair(left, right)[0] == "review"
    first_ask = "What does the exhibit contain? "
    left = observe_declared_input(first_ask + train["question"], train["choices"])
    right = observe_declared_input(first_ask + test["question"], test["choices"])
    assert assess_declared_pair(left, right)[0] == "review"


def test_similar_passages_with_different_asks_have_a_separate_rejection(tmp_path):
    passage = (
        "The museum stores drawings and maps in a spacious archive. The curator updates the inventory "
        "on Monday after the public exhibition has been open for several weeks. Shipping records and "
        "packing instructions are stored alongside the old collection catalogs so that the conservators "
        "can check the provenance of prints and sculptures before they prepare the next exhibition."
    )
    adapted = passage.replace("spacious", "large")
    train = {"question": passage + " Which department manages the insurance policy?",
             "choices": "A) finance office\nB) archive committee"}
    test = {"question": adapted + " What should visitors bring to the gallery?",
            "choices": "A) admission ticket\nB) travel guide"}
    write_rows(tmp_path, "train", [train])
    write_rows(tmp_path, "test", [test])
    code, report = run(tmp_path)
    assert code == 0 and not report["findings"]
    assert report["scan"]["rule_coverage"][RULE_ID]["rejected_pairs"] == {
        "similar_passage_different_question": 1,
    }

    left = observe_declared_input(**train)
    right = observe_declared_input(test["question"], "A) insurance office\nB) travel guide")
    assert assess_declared_pair(left, right)[0] == "review"

    left = observe_declared_input(passage + " How does the librarian preserve the maps?", train["choices"])
    right = observe_declared_input(
        adapted + " What can keep maps safe when the librarian must preserve them?", test["choices"],
    )
    assert assess_declared_pair(left, right)[0] == "review"
