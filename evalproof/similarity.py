"""Reusable deterministic Similarity Engine (MinHash + LSH) for EvalProof."""

from dataclasses import dataclass, field
from collections import Counter
from functools import lru_cache
import hashlib
from itertools import chain
import random
import re
import struct
from typing import Dict, List, Optional, Set, Tuple, Any


MERSENNE_PRIME = 2147483647  # 2^31 - 1


def extract_target_similarity_text(row_data: Any, similarity_config: Optional[Any] = None) -> str:
    """Extract targeted text from structured row data for similarity checks.

    Filters out static system instruction prompts by focusing on user messages
    or specific prompt/input fields.
    """
    if isinstance(row_data, str):
        return row_data

    focus_roles = set(getattr(similarity_config, "focus_roles", ["user"]) or ["user"])
    focus_fields = set(getattr(similarity_config, "focus_fields", ["prompt", "input", "query", "user", "user_message"]) or [])

    extracted_parts: List[str] = []

    if isinstance(row_data, dict):
        # 1. OpenAI / Anthropic format: {"messages": [{"role": "user", "content": "..."}, ...]}
        messages = row_data.get("messages")
        if isinstance(messages, list):
            for msg in messages:
                if isinstance(msg, dict):
                    role = str(msg.get("role", "")).lower()
                    if role in focus_roles:
                        content = msg.get("content")
                        if isinstance(content, str) and content.strip():
                            extracted_parts.append(content)
                        elif isinstance(content, list):
                            for part in content:
                                if isinstance(part, dict) and part.get("type") == "text":
                                    txt = part.get("text")
                                    if isinstance(txt, str) and txt.strip():
                                        extracted_parts.append(txt)

        # 2. Key focus check (e.g. 'prompt', 'input', 'query', 'user')
        if not extracted_parts:
            for k, v in row_data.items():
                if str(k).lower() in focus_fields:
                    if isinstance(v, str) and v.strip():
                        extracted_parts.append(v)

    if extracted_parts:
        return "\n".join(extracted_parts)

    # 3. Fallback: JSON string representation
    if isinstance(row_data, (dict, list)):
        import json
        return json.dumps(row_data, sort_keys=True, ensure_ascii=False)
    return str(row_data)


def normalize_similarity_text(text: str) -> str:
    """Normalize text for shingling (lowercase, strip non-alphanumeric, collapse spaces)."""
    if not text:
        return ""
    lowercased = text.lower()
    # Keep alphanumeric characters and whitespace
    cleaned = re.sub(r"[^\w\s]", " ", lowercased, flags=re.UNICODE)
    collapsed = re.sub(r"\s+", " ", cleaned).strip()
    return collapsed


def extract_shingles(text: str, shingle_size: int = 3) -> Set[str]:
    """Extract character n-grams of specified shingle size."""
    return _shingles(normalize_similarity_text(text), shingle_size)


def _shingles(normalized: str, shingle_size: int) -> Set[str]:
    if not normalized:
        return set()
    if len(normalized) <= shingle_size:
        return {normalized}
    shingles = set()
    for i in range(len(normalized) - shingle_size + 1):
        shingles.add(normalized[i : i + shingle_size])
    return shingles


def _generate_hash_parameters(num_hashes: int, seed: int = 42) -> List[Tuple[int, int]]:
    """Generate fixed deterministic linear hash parameters (a, b) for MinHash."""
    rng = random.Random(seed)
    params = []
    for _ in range(num_hashes):
        a = rng.randint(1, MERSENNE_PRIME - 1)
        b = rng.randint(0, MERSENNE_PRIME - 1)
        params.append((a, b))
    return params


@lru_cache(maxsize=32768)
def _stable_shingle_hash(shingle: str) -> int:
    return int.from_bytes(hashlib.sha256(shingle.encode("utf-8")).digest()[:4], "big") & 0x7FFFFFFF


def compute_minhash_signature(
    shingles: Set[str],
    num_hashes: int = 64,
    seed: int = 42,
    hash_params: Optional[List[Tuple[int, int]]] = None,
    projections=None,
) -> List[int]:
    """Compute MinHash signature vector for a set of shingles."""
    if not shingles:
        return [0] * num_hashes

    if hash_params is None:
        hash_params = _generate_hash_parameters(num_hashes, seed)

    # A shared stable hash ranking preserves the sample across processes and sets.
    shingle_hashes = sorted(_stable_shingle_hash(shingle) for shingle in shingles)[:50]
    prime = MERSENNE_PRIME
    if projections is not None:
        return list(map(min, zip(*(projections(value) for value in shingle_hashes))))

    return [
        min((a * h + b) % prime for h in shingle_hashes)
        for a, b in hash_params
    ]


def compute_exact_jaccard(shingles_a: Set[str], shingles_b: Set[str]) -> float:
    """Compute exact Jaccard similarity between two shingle sets."""
    if not shingles_a and not shingles_b:
        return 1.0
    if not shingles_a or not shingles_b:
        return 0.0
    intersection_len = len(shingles_a.intersection(shingles_b))
    union_len = len(shingles_a) + len(shingles_b) - intersection_len
    return intersection_len / union_len if union_len > 0 else 0.0


@dataclass
class SimilarityCandidate:
    """Candidate match pair identified by Similarity Engine."""

    source_id: str
    target_id: str
    source_text: str
    target_text: str
    jaccard_similarity: float
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "target_id": self.target_id,
            "source_text": self.source_text,
            "target_text": self.target_text,
            "jaccard_similarity": self.jaccard_similarity,
            "metadata": self.metadata,
        }


@dataclass
class PairCoverage:
    max_bucket_size: int = 100
    candidate_pairs: int = 0
    skipped_bucket_sizes: Counter = field(default_factory=Counter)


class SimilarityIndex:
    """Reusable MinHash + LSH Similarity Index."""

    def __init__(
        self,
        shingle_size: int = 3,
        num_hashes: int = 64,
        bands: int = 16,
        threshold: float = 0.85,
        seed: int = 42,
        store_text: bool = True,
    ):
        self.shingle_size = shingle_size
        self.num_hashes = num_hashes
        self.bands = bands
        self.rows_per_band = max(1, num_hashes // bands)
        self.threshold = threshold
        self.seed = seed
        self.store_text = store_text

        self.hash_params = _generate_hash_parameters(num_hashes, seed)

        # Storage
        self.items: Dict[str, Dict[str, Any]] = {}
        self._item_ids: List[str] = []
        self._buckets: list[dict[bytes, int | list[int]]] = [
            {} for _ in range(min(bands, (num_hashes + self.rows_per_band - 1) // self.rows_per_band))
        ]
        self._cached_shingles = lru_cache(maxsize=1024)(lambda text: _shingles(text, self.shingle_size))
        self._cached_signature = lru_cache(maxsize=1024)(self._make_signature)
        self._projections = lru_cache(maxsize=max(1, min(8192, 524288 // num_hashes)))(
            lambda value: tuple((a * value + b) % MERSENNE_PRIME for a, b in self.hash_params)
        )

    def _make_signature(self, normalized: str) -> tuple[bytes, int]:
        shingles = self._item_shingles(normalized)
        values = compute_minhash_signature(
            shingles, self.num_hashes, self.seed, self.hash_params,
            self._projections,
        )
        return struct.pack(f"<{len(values)}I", *values), len(shingles)

    def _item_shingles(self, normalized: str) -> Set[str]:
        if len(normalized) <= 4096:
            return self._cached_shingles(normalized)
        return _shingles(normalized, self.shingle_size)

    def _band_keys(self, signature):
        width = self.rows_per_band * 4
        for band, buckets in enumerate(self._buckets):
            start = band * width
            yield buckets, signature[start:start + width]

    def add_item(self, item_id: str, text: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Index an item into MinHash LSH structure."""
        if not text:
            return

        normalized = normalize_similarity_text(text)
        packed = self._cached_signature(normalized) if len(normalized) <= 4096 else self._make_signature(normalized)
        sig, shingle_count = packed

        previous = self.items.get(item_id)
        if previous is None:
            number = len(self._item_ids)
            self._item_ids.append(item_id)
        else:
            number = previous["number"]
            for buckets, key in self._band_keys(previous["signature"]):
                members = buckets[key]
                if isinstance(members, int):
                    del buckets[key]
                else:
                    members.remove(number)
                    if len(members) == 1:
                        buckets[key] = members[0]
        self.items[item_id] = {
            "number": number,
            "text": text if self.store_text else "",
            "normalized": normalized,
            "signature": sig,
            "shingle_count": shingle_count,
            "metadata": metadata or {},
        }

        for buckets, key in self._band_keys(sig):
            members = buckets.get(key)
            if members is None:
                buckets[key] = number
            elif isinstance(members, int):
                buckets[key] = [members, number]
            else:
                members.append(number)

    def query_item(self, text: str, threshold: Optional[float] = None) -> List[SimilarityCandidate]:
        """Query text against index to find similar items matching or exceeding threshold."""
        t_val = threshold if threshold is not None else self.threshold
        normalized = normalize_similarity_text(text)
        query_shingles = self._item_shingles(normalized)
        if not query_shingles:
            return []

        query_sig, _ = self._make_signature(normalized)

        # Gather candidate IDs from LSH buckets
        candidate_numbers: Set[int] = set()
        for buckets, key in self._band_keys(query_sig):
            members = buckets.get(key)
            if isinstance(members, int):
                candidate_numbers.add(members)
            elif members is not None:
                candidate_numbers.update(members)

        # Compute exact Jaccard similarity for candidates
        results: List[SimilarityCandidate] = []
        for number in candidate_numbers:
            candidate_id = self._item_ids[number]
            item = self.items[candidate_id]
            jaccard = compute_exact_jaccard(query_shingles, self._item_shingles(item["normalized"]))
            if jaccard >= t_val:
                results.append(
                    SimilarityCandidate(
                        source_id="query",
                        target_id=candidate_id,
                        source_text=text,
                        target_text=item["text"],
                        jaccard_similarity=jaccard,
                        metadata=item["metadata"],
                    )
                )

        results.sort(key=lambda c: (-c.jaccard_similarity, c.target_id))
        return results

    def find_all_pairs(self, threshold: Optional[float] = None, max_bucket_size: int = 100) -> List[SimilarityCandidate]:
        """Find all near-duplicate item pairs in the index matching or exceeding threshold."""
        results = list(self.iter_pairs(threshold, PairCoverage(max_bucket_size)))
        results.sort(key=lambda c: (-c.jaccard_similarity, c.source_id, c.target_id))
        return results

    def iter_pairs(self, threshold=None, coverage=None, source_roles=None, target_roles=None, exclude_exact=False):
        """Visit each eligible candidate once, buffering only neighbors of the current row."""
        t_val = self.threshold if threshold is None else threshold
        coverage = PairCoverage() if coverage is None else coverage
        if source_roles is None:
            role_bits = [3] * len(self._item_ids)
        else:
            role_bits = []
            for item_id in self._item_ids:
                roles = self.items[item_id]["metadata"].get("roles", ())
                role_bits.append(int(not source_roles.isdisjoint(roles)) | (2 * int(not target_roles.isdisjoint(roles))))

        for members in chain.from_iterable(buckets.values() for buckets in self._buckets):
            if isinstance(members, int) or len(members) <= coverage.max_bucket_size:
                continue
            # An eligible pair needs two distinct members with complementary roles.
            seen = 0
            for number in members:
                bits = role_bits[number]
                if (bits & 1 and seen & 2) or (bits & 2 and seen & 1):
                    coverage.skipped_bucket_sizes[len(members)] += 1
                    break
                seen |= bits

        for number, item_id in enumerate(self._item_ids):
            bits = role_bits[number]
            if not bits:
                continue
            opposite = ((bits & 1) << 1) | ((bits & 2) >> 1)
            item = self.items[item_id]
            neighbors = set()
            for buckets, key in self._band_keys(item["signature"]):
                members = buckets[key]
                if isinstance(members, list) and len(members) <= coverage.max_bucket_size:
                    neighbors.update(other for other in members if other > number and role_bits[other] & opposite)
            if not neighbors:
                continue
            shingles = None
            for other in sorted(neighbors):
                coverage.candidate_pairs += 1
                other_id = self._item_ids[other]
                other_item = self.items[other_id]
                exact_hash = item["metadata"].get("exact_hash")
                if exclude_exact and (
                    item["normalized"] == other_item["normalized"]
                    or exact_hash and exact_hash == other_item["metadata"].get("exact_hash")
                ):
                    continue
                count_a, count_b = item["shingle_count"], other_item["shingle_count"]
                largest = max(count_a, count_b)
                # The largest possible intersection is the smaller set.
                if largest and min(count_a, count_b) / largest < t_val:
                    continue
                if shingles is None:
                    shingles = self._item_shingles(item["normalized"])
                score = compute_exact_jaccard(shingles, self._item_shingles(other_item["normalized"]))
                if score < t_val:
                    continue
                if item_id < other_id:
                    left_id, left, right_id, right = item_id, item, other_id, other_item
                else:
                    left_id, left, right_id, right = other_id, other_item, item_id, item
                yield SimilarityCandidate(
                    left_id, right_id, left["text"], right["text"], score,
                    {"source_metadata": left["metadata"], "target_metadata": right["metadata"]},
                )

    def find_cross_role_pairs(
        self, source_role: str, target_role: str, threshold: Optional[float] = None
    ) -> List[SimilarityCandidate]:
        """Find near-duplicate pairs where source item has source_role and target item has target_role."""
        all_pairs = self.find_all_pairs(threshold)
        cross_pairs: List[SimilarityCandidate] = []

        for cand in all_pairs:
            src_item = self.items.get(cand.source_id, {})
            tgt_item = self.items.get(cand.target_id, {})

            src_roles = set(src_item.get("metadata", {}).get("roles", []))
            tgt_roles = set(tgt_item.get("metadata", {}).get("roles", []))

            if source_role in src_roles and target_role in tgt_roles:
                cross_pairs.append(cand)
            elif target_role in src_roles and source_role in tgt_roles:
                # Flip direction so source is source_role and target is target_role
                cross_pairs.append(
                    SimilarityCandidate(
                        source_id=cand.target_id,
                        target_id=cand.source_id,
                        source_text=cand.target_text,
                        target_text=cand.source_text,
                        jaccard_similarity=cand.jaccard_similarity,
                        metadata={"source_metadata": tgt_item.get("metadata", {}), "target_metadata": src_item.get("metadata", {})},
                    )
                )

        cross_pairs.sort(key=lambda c: (-c.jaccard_similarity, c.source_id, c.target_id))
        return cross_pairs
