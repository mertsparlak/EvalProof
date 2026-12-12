"""Compare reported profile observations without reopening dataset artifacts."""

from collections import Counter
from dataclasses import dataclass
import json
import math
import re
import unicodedata

from evalproof import __version__
from evalproof.finding import canonical_json_dumps


class InvalidProfile(ValueError):
    """A report cannot be compared under the profile contract."""


ROW_COUNT = "dataset.row_count"
FIELD_COVERAGE = "dataset.canonical_field_coverage"
LENGTHS = "dataset.input_character_lengths"
FINGERPRINT = "dataset.artifact_fingerprint"
FRACTIONS = {
    "dataset.rejected_record_rate", "dataset.exact_duplicate_rate", "dataset.sample_id_coverage",
}
SUPPORTED = FRACTIONS | {ROW_COUNT, FIELD_COVERAGE, LENGTHS, FINGERPRINT}
UNITS = {mid: "fraction" for mid in FRACTIONS | {FIELD_COVERAGE}}
UNITS.update({ROW_COUNT: "rows", LENGTHS: "characters", FINGERPRINT: "sha256"})
STATS = ("max", "min", "p50", "p95")
ID = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+")
METHOD = re.compile(r"[a-z][a-z0-9_]*/v[1-9][0-9]*")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.!+_-]{0,127}")
HASH = re.compile(r"sha256:[0-9a-f]{64}")
SHA_BASIS = {"accepted_rows", "parsed_object", "normalized_text"}


@dataclass(frozen=True)
class Profile:
    version: str
    artifacts: dict
    measurements: dict
    unsupported_count: int


def _require(condition, message="Invalid profile report fields."):
    if not condition:
        raise InvalidProfile(message)


def _safe_text(value):
    return isinstance(value, str) and bool(value) and not any(
        unicodedata.category(char) in {"Cc", "Cf", "Cs"} for char in value
    )


def _path(value):
    _require(_safe_text(value) and "\\" not in value and ":" not in value
             and all(part not in {"", ".", ".."} for part in value.split("/")),
             "Invalid artifact path in profile report.")
    return value


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _count(value):
    return type(value) is int and value >= 0


def _fraction(value):
    return value is None or (type(value) in {int, float} and 0 <= value <= 1)


def _object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "Duplicate key in profile JSON.")
        result[key] = value
    return result


def _finite(token):
    number = float(token)
    _require(math.isfinite(number), "Nonfinite number in profile JSON.")
    return number


def _measurement_values(mid, value, parameters):
    if mid == FIELD_COVERAGE:
        fields = parameters.get("fields")
        _require(isinstance(fields, list) and all(_safe_text(field) for field in fields)
                 and len(set(fields)) == len(fields))
        if value is None:
            return {field: None for field in fields}
        _require(isinstance(value, dict) and value.keys() == set(fields)
                 and all(_fraction(v) for v in value.values()))
        return value
    if mid == LENGTHS:
        _require(value is None or (isinstance(value, dict) and all(
            key in value and _count(value[key]) for key in STATS
        )))
        return {key: value[key] if value is not None else None for key in STATS}
    if mid == ROW_COUNT:
        _require(value is None or _count(value))
    elif mid in FRACTIONS:
        _require(_fraction(value))
    elif mid == FINGERPRINT:
        _require(value is None or _matches(HASH, value))
    return {None: value}


def decode_profile(payload: bytes) -> Profile:
    try:
        envelope = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=_object,
                              parse_float=_finite, parse_constant=_finite)
    except InvalidProfile:
        raise
    except (UnicodeError, ValueError, RecursionError) as error:
        raise InvalidProfile("Invalid UTF-8 JSON profile report.") from error
    _require(isinstance(envelope, dict))
    _require(envelope.get("report_type") == "profile" and "scan" not in envelope,
             "Compare supports only EvalProof profile reports.")
    _require(envelope.get("schema_version") == "1.0", "Unsupported profile report schema version.")
    tool, profile, rows = (envelope.get(key) for key in ("tool", "profile", "measurements"))
    _require(isinstance(tool, dict) and tool.get("name") == "evalproof" and _matches(VERSION, tool.get("version")))
    _require(isinstance(profile, dict) and profile.get("root") == "." and isinstance(rows, list))
    _require(isinstance(profile.get("artifacts"), list))

    artifacts = {}
    for artifact in profile["artifacts"]:
        _require(isinstance(artifact, dict))
        path = _path(artifact.get("path"))
        _require(path not in artifacts, "Duplicate artifact path in profile report.")
        roles, status = artifact.get("roles"), artifact.get("index_status")
        _require(isinstance(roles, list) and all(_safe_text(role) for role in roles)
                 and status in ("indexed", "partial", "skipped"))
        artifacts[path] = (frozenset(roles), status)

    seen = set()
    measurements = {}
    unsupported = 0
    for row in rows:
        _require(isinstance(row, dict))
        path = _path(row.get("artifact_path"))
        mid, scope = row.get("measurement_id"), row.get("scope")
        _require(path in artifacts and _matches(ID, mid) and isinstance(scope, dict))
        scope_type = scope.get("type")
        field = scope.get("field")
        _require((scope_type == "artifact" and "field" not in scope) or
                 (scope_type == "field" and _safe_text(field)))
        key = (path, mid, field)
        _require(key not in seen, "Duplicate measurement key in profile report.")
        seen.add(key)
        if mid not in SUPPORTED:
            unsupported += 1
            continue

        method, unit, parameters = (row.get(key) for key in ("method", "unit", "parameters"))
        coverage = row.get("coverage")
        _require(_matches(METHOD, method) and _safe_text(unit) and isinstance(parameters, dict) and
                 isinstance(coverage, dict) and coverage.get("status") in ("complete", "partial", "unavailable") and
                 _count(row.get("population_count")) and "value" in row)
        basis = None
        if mid == FINGERPRINT:
            evidence = row.get("evidence")
            _require(isinstance(evidence, dict) and isinstance(evidence.get("fingerprint_basis"), str)
                     and evidence["fingerprint_basis"] in SHA_BASIS)
            basis = evidence["fingerprint_basis"]
        values = _measurement_values(mid, row["value"], parameters)
        measurements[key] = {
            "values": values, "method": method, "unit": unit, "basis": basis,
            "parameters": canonical_json_dumps(parameters), "population_count": row["population_count"],
            "coverage": coverage["status"],
        }
    return Profile(tool["version"], artifacts, measurements, unsupported)


def _observation(row, part, artifact):
    if row is None:
        return None
    return {"value": row["values"].get(part), "population_count": row["population_count"],
            "coverage": row["coverage"], "index_status": artifact[1]}


def _measurement_change(key, part, before, after, left_artifact, right_artifact):
    path, mid, field = key
    left = _observation(before, part, left_artifact)
    right = _observation(after, part, right_artifact)
    reasons = []
    delta = None
    if before is None or after is None:
        status = "candidate_only" if before is None else "baseline_only"
    else:
        if left_artifact[0] != right_artifact[0]:
            reasons.append("role_mismatch")
        for name, reason in (("method", "method_mismatch"), ("parameters", "parameters_mismatch"),
                             ("basis", "fingerprint_basis_mismatch")):
            if before[name] != after[name]:
                reasons.append(reason)
        if before["unit"] != UNITS[mid] or after["unit"] != UNITS[mid]:
            reasons.append("unit_mismatch")
        if any(item["index_status"] != "indexed" or item["coverage"] != "complete" for item in (left, right)):
            reasons.append("incomplete_coverage")
        if left["value"] is None or right["value"] is None:
            reasons.append("missing_value")
        if reasons:
            status = "not_comparable"
        elif mid == FINGERPRINT:
            status = "same" if left["value"] == right["value"] else "different"
        else:
            status = "comparable"
            delta = right["value"] - left["value"]
    unit = (before or after)["unit"]
    if before and after and before["unit"] != after["unit"]:
        unit = None
        left["unit"], right["unit"] = before["unit"], after["unit"]
    return {
        "type": "measurement", "artifact_path": path, "measurement_id": mid,
        "scope": {"type": "artifact"} if field is None else {"type": "field", "field": field},
        "component": part, "unit": unit, "baseline": left, "candidate": right,
        "delta": delta, "status": status, "reasons": sorted(reasons),
    }


def compare_profiles(baseline: Profile, candidate: Profile) -> dict:
    changes = []
    for path in sorted(baseline.artifacts.keys() | candidate.artifacts.keys()):
        before, after = (profile.artifacts.get(path) for profile in (baseline, candidate))
        status = "matched" if before and after else "baseline_only" if before else "candidate_only"
        changes.append({
            "type": "artifact", "artifact_path": path, "status": status,
            "baseline": {"index_status": before[1]} if before else None,
            "candidate": {"index_status": after[1]} if after else None,
        })
    shared_paths = baseline.artifacts.keys() & candidate.artifacts.keys()
    keys = baseline.measurements.keys() | candidate.measurements.keys()
    for key in sorted(keys, key=lambda item: (item[0], item[1], item[2] is not None, item[2] or "")):
        path = key[0]
        if path not in shared_paths:
            continue
        before, after = (profile.measurements.get(key) for profile in (baseline, candidate))
        parts = set((before or {}).get("values", {})) | set((after or {}).get("values", {}))
        for part in sorted(parts):
            changes.append(_measurement_change(key, part, before, after, baseline.artifacts[path],
                                               candidate.artifacts[path]))
    summary = {kind: dict(sorted(Counter(c["status"] for c in changes if c["type"] == kind).items()))
               for kind in ("artifact", "measurement")}
    summary["unsupported_measurements"] = {
        "baseline": baseline.unsupported_count, "candidate": candidate.unsupported_count,
    }
    return {
        "schema_version": "1.0", "report_type": "comparison",
        "tool": {"name": "evalproof", "version": __version__},
        "comparison": {
            "input_type": "profile",
            **{side: {"schema_version": "1.0", "tool_version": profile.version}
               for side, profile in (("baseline", baseline), ("candidate", candidate))},
        },
        "summary": summary, "changes": changes,
    }
