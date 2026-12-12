"""Evidence for the opt-in question-based cross-split review."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from evalproof.similarity import compute_exact_jaccard, extract_shingles


THRESHOLD = 0.65
VERSION = "declared_question_v4"
MIN_SHARED_PROSE_WORDS = 12
MIN_SECONDARY_PROSE_RUN = 5
MIN_SHORT_CHOICE_STEM_LENGTH = 8
MAX_OBSERVATION_UNITS = 32_000_000
WORDS = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)*")
MATH = re.compile(r"\d+(?:[.,]\d+)*|<=|>=|!=|==|[+\-\u2212\u00d7\u00f7*/^<>=\u2264\u2265\u2260%|!]")
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
PARAGRAPH_BOUNDARY = re.compile(r"\r?\n[ \t]*\r?\n")
CHOICE_LINE = re.compile(r"^([A-Za-z]|\d{1,2})[).:]\s*(\S.*)$")
LITERAL_QUESTION_TOKEN = re.compile(r"\w+|[^\w\s]")
GENERIC_CHOICES = frozenset({
    "true", "false", "yes", "no", "none", "all of the above", "none of the above",
    "all of these", "none of these", "cannot be determined", "not enough information",
})
QUESTION_FRAME_WORDS = frozenset(
    "all an are as at be by can could do does for from had has have how in is it its may might "
    "must of on or should than that the their them these they this those to was were what when "
    "where which who why will with would following statement statements example examples".split()
)
POLARITY_WORDS = frozenset("not never no except least most only always all more less before after".split())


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


def choice_values(text: str | None) -> set[str]:
    if text is None:
        return set()
    labels, values = set(), set()
    for line in text.splitlines():
        match = CHOICE_LINE.fullmatch(line.strip())
        if match is None or match[1].casefold() in labels:
            return set()
        labels.add(match[1].casefold())
        value = " ".join(match[2].split()).removesuffix(".")
        if value.casefold() not in GENERIC_CHOICES and any(char.isalpha() for char in value):
            values.add(value)
    return values if len(labels) >= 2 else set()


def _passage_and_ask(question):
    question = question.rstrip()
    if not question.endswith("?"):
        return None
    paragraphs = PARAGRAPH_BOUNDARY.split(question)
    if len(paragraphs) > 1:
        ask = paragraphs[-1].strip()
        passage = " ".join(" ".join(paragraphs[:-1]).split())
        if (ask.count("?") == 1 and len(SENTENCE_BOUNDARY.split(ask)) == 1
                and len(WORDS.findall(ask)) >= 4 and len(WORDS.findall(passage)) >= MIN_SHARED_PROSE_WORDS):
            return passage, ask
    parts = SENTENCE_BOUNDARY.split(question)
    if len(parts) < 2:
        return None
    passage = " ".join(" ".join(parts[:-1]).split())
    ask = parts[-1]
    if "?" in passage or len(WORDS.findall(passage)) < MIN_SHARED_PROSE_WORDS or len(WORDS.findall(ask)) < 4:
        return None
    return passage, ask


def _content_terms(text):
    return {word for word in WORDS.findall(text.casefold())
            if len(word) >= 2 and word not in QUESTION_FRAME_WORDS}


def _similar_passages(left, right):
    if compute_exact_jaccard(extract_shingles(left), extract_shingles(right)) < THRESHOLD:
        return False
    a, b = (tuple(word for word in WORDS.findall(text) if len(word) >= 2) for text in (left, right))
    sizes = sorted((block.size for block in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()),
                   reverse=True)
    if sizes[0] >= MIN_SHARED_PROSE_WORDS:
        anchored = True
    else:
        anchored = (len(sizes) >= 2 and sizes[1] >= MIN_SECONDARY_PROSE_RUN
                    and sizes[0] + sizes[1] >= MIN_SHARED_PROSE_WORDS)
    return anchored and sum(sizes) >= THRESHOLD * min(len(a), len(b))


def _ask_contains_choice(ask, choices):
    ask_tokens = " ".join(WORDS.findall(ask.casefold()))
    for choice in choices:
        if _content_terms(choice):
            choice_tokens = " ".join(WORDS.findall(choice.casefold()))
            if f" {choice_tokens} " in f" {ask_tokens} ":
                return True
    return False


def _passage_rejection(left, right):
    a, b = _passage_and_ask(left.question), _passage_and_ask(right.question)
    if a is None or b is None:
        return None
    score = compute_exact_jaccard(extract_shingles(a[1]), extract_shingles(b[1]))
    if score >= THRESHOLD:
        return None
    choices_a, choices_b = choice_values(left.choices), choice_values(right.choices)
    if not choices_a or not choices_b or not choices_a.isdisjoint(choices_b):
        return None
    # An explicit paragraph boundary can expose reciprocal questions on the same fact.
    if (("?" in a[0] or "?" in b[0]) and _ask_contains_choice(a[1], choices_b)
            and _ask_contains_choice(b[1], choices_a)):
        return None

    short, long = sorted((a[0], b[0]), key=len)
    if short == long or long.endswith(" " + short):
        return "shared_passage_different_question"

    # With non-identical passages, corroborating ask or choice terms keep a review visible.
    if len(_content_terms(a[1]) & _content_terms(b[1])) >= 3:
        return None
    terms_a, terms_b = (_content_terms(" ".join(values)) for values in (choices_a, choices_b))
    if not terms_a or not terms_b or not terms_a.isdisjoint(terms_b):
        return None
    if _similar_passages(a[0], b[0]):
        return "similar_passage_different_question"
    return None


def _literal_question_tokens(text):
    return tuple(LITERAL_QUESTION_TOKEN.findall(text.rstrip().removesuffix("?")))


def _has_unique_choice_extension(choices_a, choices_b):
    matches = 0
    for stems, phrases in ((choices_a, choices_b), (choices_b, choices_a)):
        for value in phrases:
            words = value.split()
            if (len(words) == 2 and words[0] in stems and len(words[0]) >= MIN_SHORT_CHOICE_STEM_LENGTH
                    and all(word.isalpha() for word in words)):
                matches += 1
    return matches == 1


def _short_repeat_evidence(left, right, shared):
    if (min(len(left.prose), len(right.prose)) < 4
            or max(len(left.prose), len(right.prose)) > MIN_SHARED_PROSE_WORDS
            or len(left.prose) + len(right.prose) - 2 * shared > 1
            or len((set(left.prose) & set(right.prose)) - QUESTION_FRAME_WORDS) < 2
            or left.math != right.math):
        return {}
    # Preserve case, single-letter variables, and punctuation in short questions.
    # At most one extra word is allowed; replacing a word is not corroboration.
    tokens_a = _literal_question_tokens(left.question)
    tokens_b = _literal_question_tokens(right.question)
    short, long = sorted((tokens_a, tokens_b), key=len)
    if short != long:
        if len(long) != len(short) + 1:
            return {}
        pos = next((i for i, token in enumerate(short) if token != long[i]), len(short))
        extra = long[pos]
        if (not extra.isalpha() or len(extra) < 2 or extra.casefold() in POLARITY_WORDS
                or short[pos:] != long[pos + 1:]):
            return {}
    choices_a, choices_b = choice_values(left.choices), choice_values(right.choices)
    if count := len(choices_a & choices_b):
        return {"review_basis": "short_question_shared_choice", "shared_choice_count": count}
    if (short == long and left.question.rstrip().endswith("?") and right.question.rstrip().endswith("?")
            and _has_unique_choice_extension(choices_a, choices_b)):
        return {"review_basis": "short_question_choice_extension"}
    return {}


def assess_declared_pair(left: DeclaredInput, right: DeclaredInput) -> tuple[str, dict]:
    if left.question == right.question and left.choices == right.choices:
        return "exact_input", {}
    matcher = SequenceMatcher(None, left.prose, right.prose, autojunk=False)
    shared = sum(block.size for block in matcher.get_matching_blocks())
    additional = {}
    if shared < MIN_SHARED_PROSE_WORDS:
        additional = _short_repeat_evidence(left, right, shared)
        if not additional:
            return "insufficient_context", {}
    elif rejection := _passage_rejection(left, right):
        return rejection, {}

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
                      "options_equal": options_equal, "math_difference": math_difference, **additional}
