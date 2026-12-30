"""Private helpers for bounded, deterministic rule evidence."""

from bisect import insort
from typing import Any, List, Tuple


MAX_RELATED_EVIDENCE = 20


def cap_evidence_items(items: List[Any]) -> Tuple[List[Any], bool]:
    """Return a deterministic prefix and whether evidence was omitted."""
    return items[:MAX_RELATED_EVIDENCE], len(items) > MAX_RELATED_EVIDENCE


def add_bounded_sample(items, value, key):
    if len(items) < MAX_RELATED_EVIDENCE or key(value) < key(items[-1]):
        insort(items, value, key=key)
        if len(items) > MAX_RELATED_EVIDENCE:
            items.pop()
