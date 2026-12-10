import json
from collections import Counter

from evalproof.cli import main
from evalproof.config import Config
from near_duplicate_calibration import RULE, dump_json, findings_by_target, load_json, score_panel
from near_duplicate_template_experiment import (
    CONTENT,
    MAX_CHARS,
    REVIEW,
    TEMPLATE,
    classify,
    count_training_support,
    declared_user_text,
    measure_declared_user,
    observe,
    pair_evidence,
    replay,
    summarize_pairs,
    windows,
)


SHELL = (
    "the museum catalog entry follows a fixed layout with standard headings for "
    "each object including collection department opening hours accessibility and visitor information"
)
STORY = (
    "Mira traced the faded watermark across an old map and connected the southern island "
    "to the lighthouse where a brass compass had been buried beneath the stairs."
)


def test_training_support_is_based_on_distinct_projected_texts():
    common = windows(observe(SHELL))
    assert set(count_training_support([f"{SHELL} item"] * 30, common).values()) == {1}
    assert set(count_training_support([f"{SHELL} item {i}" for i in range(20)], common).values()) == {20}


def test_divergent_inputs_with_frequent_shell_are_template_only():
    left = f"{SHELL}. Winter tulip seedlings flourish under misty mornings with gentle sunlight near coastal wetlands."
    right = f"{SHELL}. Copper sculptures require careful packing before shipment across narrow streets around busy markets."
    evidence = pair_evidence(observe(left), observe(right), windows(observe(SHELL)))
    assert evidence["template_ratio"] >= .5
    assert classify(evidence)[0] == TEMPLATE
    serialized = json.dumps(evidence)
    assert all(word not in serialized for word in ("museum", "tulip", "sculptures"))


def test_distinctive_ordered_story_remains_visible_with_an_added_preface():
    evidence = pair_evidence(observe(STORY), observe("A short introduction to the archive. " + STORY), set())
    assert classify(evidence, long_anchor=True, min_content_words=20)[0] == CONTENT


def test_guessing_from_a_changed_numeric_operand_or_missing_content_is_disallowed():
    baseline = observe(STORY + " Set the drawer latch to 3 on the marked scale.")
    changed = observe(STORY + " Set the drawer latch to 4 on the marked scale.")
    assert classify(pair_evidence(baseline, changed, set())) == (REVIEW, "unresolved_structured_edit")
    assert classify(pair_evidence(observe("x" * (MAX_CHARS + 1)), changed, set())) == (
        REVIEW, "observation_unavailable"
    )
    whole_shell = observe(SHELL)
    assert classify(pair_evidence(whole_shell, whole_shell, windows(whole_shell))) == (
        REVIEW, "insufficient_residual"
    )


def test_representatives_and_priority_use_candidates_beyond_the_first_twenty():
    template = {"template_ratio": .8, "residual_score": .1, "residual_words": [15, 16],
                "distinct_words": [15, 16], "longest_anchor_words": 0, "structured_edit": False}
    pairs = [{**template, "row": row, "score": .98} for row in range(1, 21)]
    pairs += [{"reason": "observation_unavailable", "row": 21, "score": .99}]
    opts = {"long_anchor": False, "min_content_words": 12}
    assert summarize_pairs(pairs, **opts)["actual"] == REVIEW
    pairs += [{**template, "residual_score": .91, "longest_anchor_words": 12, "row": 22, "score": .86}]
    forward = summarize_pairs(pairs, **opts)
    reversed_result = summarize_pairs(reversed(pairs), **opts)
    assert forward["actual"] == CONTENT
    assert forward["counts"] == Counter({TEMPLATE: 20, REVIEW: 1, CONTENT: 1})
    assert forward["representatives"] == reversed_result["representatives"]
    assert forward["representatives"][CONTENT]["row"] == 22
    assert forward["representatives"][CONTENT]["score"] == .86
    assert forward["representatives"][TEMPLATE]["row"] == 1


def test_lower_severity_alone_cannot_pass_calibration():
    rows = [{"expected": expected, "actual": REVIEW, "severity": "medium"}
            for expected, count in ((TEMPLATE, 26), (CONTENT, 12), (REVIEW, 12)) for _ in range(count)]
    gates = score_panel(rows)["gates"]
    assert gates["template_high_remaining_at_most_5"]
    assert gates["all_content_candidates_visible"]
    assert not gates["direct_template_at_least_13"]
    assert not gates["content_candidates_at_least_10"]


def test_replay_uses_the_same_scores_as_the_unmodified_scanner(tmp_path):
    root = tmp_path / "data"
    root.mkdir()

    def write_chat(path, system, user):
        row = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user},
                            {"role": "assistant", "content": "Response omitted."}]}
        (root / path).write_text(json.dumps(row) + "\n", encoding="utf-8")

    write_chat("train.jsonl", "Archive catalog instructions.", STORY)
    write_chat("test.jsonl", "Use the museum exhibit guide.", STORY + " Look again.")
    (root / "validation.jsonl").write_text("", encoding="utf-8")
    report = tmp_path / "near-report.json"
    assert main(["scan", str(root), "--rules", RULE, "--json", "--output", str(report)]) == 1
    evidence = findings_by_target(load_json(report))[("test.jsonl", 1)]["evidence"]
    record = {"id": 1, "path": "test.jsonl", "row": 1, "candidate_count": evidence["overlap_count"],
              "legacy_score": evidence["similarity_score"]}
    result = replay(tmp_path, Config(), [record])
    assert result == [{"id": 1, "path": "test.jsonl", "row": 1,
                       "matches": [{"row": 1, "score": evidence["similarity_score"]}]}]
    dump_json(tmp_path / "panel-455.json", result)
    dump_json(tmp_path / "calibration-50.json", {"records": [{**record, "expected": CONTENT}]})
    measured = measure_declared_user(tmp_path, Config())
    assert measured["rows_identical_to_legacy"] == 2
    assert measured["pairs"] == {"unchanged": 1}
    assert measured["legacy_threshold_high_by_expected"] == {CONTENT: 1}
    assert measured["direct_template_classification"] == 0


def test_declared_user_projection_does_not_infer_an_input_from_another_field():
    assert declared_user_text({"prompt": STORY}) is None
    assert declared_user_text({"messages": [{"role": "system", "content": STORY}]}) is None
    assert declared_user_text({"messages": [{"role": "user", "content": STORY}] * 2}) is None
