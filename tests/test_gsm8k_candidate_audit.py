import pytest

from evalproof.similarity import compute_exact_jaccard, extract_shingles
from gsm8k_candidate_audit import exhaustive, read_inputs, retrieve


STORY = "The museum received thirteen landscape paintings from a visitor who donated them to the city."
VARIANT = "The museum received fourteen landscape paintings from a visitor who donated them to the city."


def test_exhaustive_reference_agrees_with_direct_jaccard_and_excludes_exact_pairs():
    inputs = {"train": [STORY, "The lighthouse needs a new lantern."], "test": [VARIANT, STORY]}
    score = compute_exact_jaccard(extract_shingles(STORY), extract_shingles(VARIANT))
    reference, stats = exhaustive(inputs, .65)
    assert reference == {(1, 1): score}
    assert stats["same_shingle_sets"] == 1


def test_retrieval_uses_cross_split_input_and_prunes_exact_matches():
    inputs = {"train": [STORY, VARIANT], "test": [STORY]}
    reference, _ = exhaustive(inputs, .65)
    retrieved, _ = retrieve(inputs, .65)
    assert retrieved == reference
    assert set(retrieved) == {(2, 1)}


def test_changed_source_is_rejected_before_running_the_audit(tmp_path):
    (tmp_path / "train.jsonl").write_text('{"question": "Substitute record."}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="does not match the pinned GSM8K source"):
        read_inputs(tmp_path)
