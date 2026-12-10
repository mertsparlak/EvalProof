"""Evidence for the opt-in question-based cross-split review."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from evalproof.similarity import compute_exact_jaccard, extract_shingles


THRESHOLD = 0.65
VERSION = "declared_question_v1"
MIN_SHARED_PROSE_WORDS = 12
MAX_OBSERVATION_UNITS = 32_000_000
WORDS = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*")
MATH = re.compile(r"\d+(?:[.,]\d+)*|<=|>=|!=|==|[+\-\u2212\u00d7\u00f7*/^<>=\u2264\u2265\u2260%|!]")


@dataclass(frozen=True, slots=True)
class DeclaredInput:
    question: str
    choices: str | None
    prose: tuple[str, ...]
    math: tuple[str, ...]
    operators: tuple[str, ...]

    @property
    def size(self):
        return len(self.question) + len(self.choices or "") + 16 * (
            len(self.prose) + len(self.math) + len(self.operators)
        )


def observe_declared_input(question: object, choices: object = None) -> DeclaredInput | None:
    if not isinstance(question, str) or len(question) > 4096 or not question.strip():
        return None
    if choices is not None and (not isinstance(choices, str) or len(choices) > 4096 or not choices.strip()):
        return None
    prose = tuple(token for token in WORDS.findall(question.casefold()) if len(token) >= 2)
    math = tuple(MATH.findall(question))
    if len(prose) + len(math) > 512:
        return None
    operators = tuple(token for token in math if not token[0].isdecimal())
    return DeclaredInput(question, choices, prose, math, operators)


def assess_declared_pair(left: DeclaredInput, right: DeclaredInput) -> tuple[str, dict]:
    if left.question == right.question and left.choices == right.choices:
        return "exact_input", {}
    matcher = SequenceMatcher(None, left.prose, right.prose, autojunk=False)
    shared = sum(block.size for block in matcher.get_matching_blocks())
    if shared < MIN_SHARED_PROSE_WORDS:
        return "insufficient_context", {}

    if left.choices is None or right.choices is None:
        options_score, options_equal = None, None
    else:
        options_score = round(compute_exact_jaccard(extract_shingles(left.choices), extract_shingles(right.choices)), 4)
        options_equal = left.choices == right.choices
    if not left.math and not right.math:
        math_difference = "no_tokens"
    elif left.math == right.math:
        math_difference = "unchanged"
    elif left.operators != right.operators:
        math_difference = "operator_change"
    else:
        math_difference = "value_change"
    return "review", {"matched_prose_words": shared, "options_score": options_score,
                      "options_equal": options_equal, "math_difference": math_difference}
