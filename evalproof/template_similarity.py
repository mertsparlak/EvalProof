"""Verify rendered similarity using an explicitly declared input span."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re

from evalproof.dataset_input import hash_value

VERSION = "explicit_input_v1"
CONTENT = "content_overlap_candidate"
TEMPLATE = "shared_template"
REVIEW = "needs_review"
PRIORITY = (CONTENT, REVIEW, TEMPLATE)
TOKEN = re.compile(r"\w+|[^\w\s]")
PROTECTED = re.compile(r"[=<>!&|+*/%^~{}`]|\d")
MAX_STORED_UNITS = 16_000_000


@dataclass(frozen=True, slots=True)
class InputObservation:
    payload: str
    tokens: tuple[str, ...]
    words: int
    envelope_hash: str
    envelope_tokens: int


def unique_span(text: str, part: str) -> int | None:
    start = text.find(part)
    end = start + len(part)
    if start < 0 or text.find(part, start + 1) != -1:
        return None
    if (start > 0 and re.match(r"\w\w", text[start - 1:start + 1])
            or end < len(text) and re.match(r"\w\w", text[end - 1:end + 1])):
        return None
    return start


def observe_input(rendered: str, payload: object) -> InputObservation | None:
    if not isinstance(payload, str) or not payload.strip() or len(payload) > 4096 or len(rendered) > 16384:
        return None
    start = unique_span(rendered, payload)
    if start is None:
        return None
    tokens = tuple(TOKEN.findall(payload))
    if not tokens or len(tokens) > 512:
        return None
    prefix, suffix = rendered[:start], rendered[start + len(payload):]
    try:
        envelope_hash = hash_value([prefix, suffix])
    except UnicodeEncodeError:
        return None
    return InputObservation(payload, tokens, sum(bool(re.match(r"\w", token)) for token in tokens),
                            envelope_hash, len(TOKEN.findall(prefix)) + len(TOKEN.findall(suffix)))


def classify(left: InputObservation | None, right: InputObservation | None) -> tuple[str, str, dict]:
    evidence = {"template_ratio": None, "residual_score": None, "residual_words": None}
    if left is None or right is None:
        return REVIEW, "unavailable_explicit_input_span", evidence
    coverage = 0.0
    if left.envelope_hash == right.envelope_hash:
        coverage = left.envelope_tokens / (left.envelope_tokens + max(len(left.tokens), len(right.tokens)))
    evidence.update(template_ratio=round(coverage, 4), residual_words=[left.words, right.words])
    if min(left.words, right.words) < 12:
        return REVIEW, "insufficient_explicit_input", evidence
    if left.payload == right.payload:
        evidence["residual_score"] = 1.0
        return CONTENT, "identical_declared_inputs", evidence
    score = SequenceMatcher(None, left.tokens, right.tokens, autojunk=False).ratio()
    evidence["residual_score"] = round(score, 4)
    if coverage >= .5 and left.envelope_tokens >= 16 and score <= .5:
        return TEMPLATE, "same_verified_envelope_different_inputs", evidence
    if score >= .9:
        short, long = sorted((left.payload, right.payload), key=len)
        start = unique_span(long, short)
        if start is not None and not PROTECTED.search(long[:start] + long[start + len(short):]):
            return CONTENT, "contained_declared_input", evidence
    return REVIEW, "inconclusive_declared_input_overlap", evidence
