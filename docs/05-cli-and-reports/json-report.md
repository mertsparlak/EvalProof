# JSON Report

## Question

What machine-readable report must the MVP produce?

## Purpose

The JSON report is the MVP machine-readable contract for CI and future integrations.

Terminal output is for humans. JSON output is for tools.

## Top-Level Schema

```json
{
  "schema_version": "1.0",
  "tool": {
    "name": "evalproof",
    "version": "1.1.0"
  },
  "scan": {
    "root": ".",
    "started_at": "2026-01-01T00:00:00Z",
    "completed_at": "2026-01-01T00:00:01Z",
    "config_path": "evalproof.yaml",
    "rules": {
      "mode": "selected",
      "ids": ["contamination.train_eval_overlap"]
    },
    "artifacts": [
      {
        "path": "data/eval.jsonl",
        "format": "jsonl",
        "roles": ["evaluation_dataset"],
        "role_source": "config",
        "index_status": "indexed",
        "index_reasons": ["complete"],
        "rows_indexed": 100,
        "rows_rejected": 0,
        "truncated": false,
        "fingerprint": "sha256:...",
        "diagnostic_codes": [],
        "role_matched_rule_ids": ["contamination.train_eval_overlap"]
      }
    ]
  },
  "summary": {
    "artifacts_scanned": 0,
    "findings_total": 0,
    "findings_by_severity": {
      "critical": 0,
      "high": 0,
      "medium": 0,
      "low": 0
    }
  },
  "findings": [],
  "diagnostics": []
}
```

Timestamps are optional report metadata. They may differ between runs and must not be used in finding fingerprints.

The `scan.rules` metadata records the actual rule scope of the scan:

- `mode` is `all` when no CLI allowlist was provided, or `selected` when `--rules` was used.
- `ids` is the deterministic, sorted list of rules that actually executed after configuration-disabled rules were removed.

The rule scope is additive report metadata. Existing top-level fields, finding objects, diagnostics, exit codes, and `schema_version` remain unchanged.

The `scan.artifacts` list is additive report metadata. It is sorted by relative POSIX path and records artifact coverage, role provenance, indexing status, and active role-matched rules. `role_matched_rule_ids` describes role applicability only; it does not claim that the rule emitted or would emit a finding.

Coverage values are defined by [Project Index](../02-architecture/project-index.md). The scanner must not report an artifact as fully indexed when file-size, parse, or row-limit behavior prevents complete indexing.

## Finding Objects

Each finding object must match [Finding Model And Schema](../01-concepts/finding-model-and-schema.md).

Rule-specific evidence may aggregate many underlying matches to keep reports usable. Such evidence must preserve complete match counts, use deterministic bounded samples, and set `evidence_truncated: true` when related evidence is omitted. This is an additive rule-evidence convention and does not change the top-level JSON schema or finding object shape.

Minimum JSON shape:

```json
{
  "rule_id": "contamination.train_eval_overlap",
  "severity": "critical",
  "confidence": "confirmed",
  "title": "Train/eval overlap detected",
  "message": "A normalized record appears in both training and evaluation artifacts.",
  "impact": "Evaluation results may be inflated because the model may have seen evaluation samples during training.",
  "recommendation": "Remove overlapping records from one split and regenerate dataset fingerprints.",
  "locations": [
    {
      "role": "source",
      "path": "data/train.jsonl",
      "row": 12
    },
    {
      "role": "target",
      "path": "data/eval.jsonl",
      "row": 4
    }
  ],
  "evidence": {
    "normalized_record_hash": "sha256:..."
  },
  "fingerprint": "sha256:..."
}
```

## Diagnostics

Diagnostics describe scan-level issues that are not rule findings, such as skipped files or parse failures.

Diagnostics must not be counted as findings unless emitted by a rule as a finding.

Diagnostic severities:

- `info`
- `warning`
- `error`

Minimum diagnostic object shape:

```json
{
  "severity": "warning",
  "code": "artifact.parse_failed",
  "message": "Artifact could not be parsed as JSONL.",
  "path": "data/eval.jsonl",
  "details": {
    "format": "jsonl"
  }
}
```

Required diagnostic fields:

- `severity`
- `code`
- `message`

Optional diagnostic fields:

- `path`
- `line`
- `row`
- `details`

Parser diagnostics must not copy parser exception messages or source-line excerpts
into message/details. They retain the artifact path, available row location and
format/code; JSONL details.error is the exception class name only. This protects
both scan and profile reports from parser errors that quote sensitive source data.

MVP diagnostic codes:

- `artifact.parse_failed`
- `artifact.invalid_text_encoding`
- `artifact.provenance_source_unreadable`
- `artifact.dataset_card_unavailable`: explicitly linked card cannot supply a
  supported license observation; warning details follow
  [Dataset Card Facts](../02-architecture/project-index.md#dataset-card-facts).
- `artifact.optional_dependency_missing`
- `artifact.unsupported_parquet_schema`

- `artifact.row_parse_failed`
- `artifact.row_limit_reached`
- `artifact.file_size_limit_exceeded`
- `artifact.unsupported_extension`
- `config.invalid`
- `rule.recoverable_error`
- `artifact.role_conflict`

The optional Parquet diagnostics are warnings and indicate scanner limitations,
not corrupt records. Coverage is `skipped` with `optional_dependency_missing` or
`unsupported_parquet_schema` in `index_reasons`; no complete fingerprint is
invented. [Project Index](../02-architecture/project-index.md#optional-parquet-records)
owns reader behavior. These codes do not change the report schema version.

## Determinism

For unchanged inputs and configuration:

- finding order must be stable
- finding fingerprints must be stable
- summary counts must be stable
- diagnostic ordering must be stable when diagnostics are based on scanned files
- active rule mode and active rule IDs must be stable

Report metadata timestamps may differ between runs. The deterministic JSON contract applies to findings, diagnostics, summary counts, ordering, and schema shape, excluding optional scan timing metadata.

## Paths

Paths in JSON reports must be relative to the scan root.

Absolute paths must not appear in findings, diagnostics, or fingerprints.

## Profile Report

The separate profile envelope has exactly these top-level fields:

- `schema_version`: "1.0", independently versioned from scan.
- `report_type`: "profile", required to distinguish this report family.
- `tool`: name "evalproof" and runtime package version.
- `profile`: object with root ".", started_at, completed_at (UTC ISO-8601),
  config_path (relative or null), and artifacts (dataset-only index coverage).
- `summary`: artifacts_profiled and measurements_total, both nonnegative integers.
- `measurements`: Measurement objects defined in
  [Measurement Contract](../01-concepts/finding-model-and-schema.md#measurement-contract).
- `diagnostics`: existing Diagnostic objects, never findings or measurements.

The `profile.artifacts` entries use the scan coverage shape except that
`role_matched_rule_ids` is omitted because rules do not run. Order is path ascending.
Measurements sort by artifact_path, measurement_id, canonical scope JSON and
fingerprint. Diagnostics use the existing deterministic diagnostic ordering.
No severity summary, findings array, rule scope or CI status appears in profile.
Root-relative paths and evidence privacy requirements apply equally to profiles.

v1.25 established this envelope without calculators. From v1.26, measurements
contain the approved calculations owned by
[Project Index](../02-architecture/project-index.md#dataset-measurement-calculations).
An empty measurements list must never be described as passing quality checks.
Excluding profile started_at/completed_at, identical inputs/configuration and
calculation methods must produce identical reports. The scan envelope remains
unchanged, without report_type or measurements additions.

## Comparison Report

Comparisons have their own envelope:

- `schema_version: "1.0"`, `report_type: "comparison"` and runtime `tool`.
- `comparison.input_type` is `"profile"` or `"scan"`. Each of `comparison.baseline` and
  `comparison.candidate` carries `schema_version` and `tool_version`.

### Profile Differences

- `summary.artifact` and `summary.measurement` count emitted rows by
  status. Only observed statuses appear. `summary.unsupported_measurements`
  counts skipped measurement instances separately for each side.
- `changes` contains `artifact` and `measurement` rows. Both have
  `artifact_path`, `status` and two observations under `baseline` and
  `candidate`, null if absent. Artifact observations contain
  `index_status`; statuses are `matched`, `baseline_only`, and
  `candidate_only`, not assertions about renames or deletions.
- A measurement row adds `measurement_id`, `scope`, `component` (a
  canonical field, length statistic, or null), `unit`, `delta`, and
  sorted `reasons`. Each present observation carries `value`,
  `population_count`, measurement `coverage` status, and artifact
  `index_status`. If units differ the row's unit is null, and each
  observation carries its own unit.

Artifact paths match literally and case-sensitively. For shared paths,
measurements match by ID and scope. Supported families are rows, rejected
and exact duplicate rate, sample ID and canonical field coverage, input
character lengths, and artifact fingerprint. Categorical distributions
and unknown families contribute only to unsupported counts.

For `comparable` rows, `delta` is candidate minus baseline in the
measurement unit; fractions are not scaled to percent in JSON. Values
must be non-null, both artifacts indexed, and both measurements complete.
Role sets, method versions, expected units, and canonical parameters must
match. Fingerprints additionally require an identical fingerprint basis;
they emit `same` or `different`, not a numeric delta. Unknown or incompatible
components do not imply zero. Measurements present on one side are
`baseline_only` or `candidate_only`; a pair failing comparability is
`not_comparable` with one or more of `role_mismatch`, `method_mismatch`,
`unit_mismatch`, `parameters_mismatch`, `fingerprint_basis_mismatch`,
`incomplete_coverage` and `missing_value`.

Artifact rows sort by path, then measurement rows by path, ID, scope and
component. The result contains no timestamps, source report paths, raw
category values, evidence or diagnostic messages from the input reports.
Report contents are not used to open dataset paths. This contract does not
change either input schema.

### Scan Differences

- `summary.rule_observation` counts `observed_only` rows. Their
  `baseline` and `candidate` are counts of reported findings by
  `rule_id`; null means inactive, zero means active with no reported findings.
  These rows have no delta, as counts alone do not establish a change in issues.
- `summary.split_pair` counts present pair statuses. If either report ran
  `contamination.split_input_overlap`, `changes` includes its three
  directional `split_pair` rows. Each carries `rule_id`, `splits`,
  `status` (`comparable` or `not_comparable`), sorted `reasons`,
  `baseline`, `candidate`, `delta`, and `groups`. Rules sort by ID;
  split directions follow in lexicographic order.
- Pair observations carry reported `status`, `source` and `target`
  populations, `affected_target_rows` and `affected_target_ratio`.
  A population carries `artifacts`, `observed_rows`, `total_rows`,
  `comparable_rows` and `has_exclusions`. Missing populations or
  unusable pair observations are null. A direction not applied may
  carry a `reason` (`missing_split` or `no_comparable_rows`);
  unavailable impact is null, never inferred to be zero.
- A pair is comparable only when both reports used the same tool version,
  ran the rule and applied that direction with complete, nonempty
  populations and matching artifact sets and model-input selections.
  Unique group keys and valid evidence must account for the entire
  reported affected-row count. The reasons are
  `tool_version_mismatch`, `artifact_scope_mismatch`, or
  `model_input_mismatch`, or carry a `baseline_`/`candidate_` prefix:
  `rule_inactive`, `missing_pair_coverage`, `invalid_pair_coverage`,
  `coverage_not_applied`, `incomplete_population`, `missing_model_input`,
  `invalid_group_evidence`, `group_count_mismatch`. Without comparability,
  both `delta` and `groups` are null.
- For a comparable direction, `delta` is candidate minus baseline for
  the affected rows and the unchanged-unit ratio. `groups.counts`
  has `added`, `no_longer_observed`, and `retained`. The key is the
  directional input hash, not the finding fingerprint; hashes used as
  keys are not emitted. `groups.retained_impact_changed` counts retained
  groups whose affected target rows changed. `groups.representatives`
  has at most 10 matches per state in input-hash order; each side is
  null or contains only `finding_fingerprint` and `affected_target_rows`.
  Truncation in the input finding's row examples does not limit group counts.

These comparisons describe only the observed projections. A target row
can contribute to multiple directions; directional counts must not be
summed as a count of distinct rows. Other rules, including near-duplicate
rules, do not produce semantic comparison groups.

## Rule Execution Coverage

`scan.rule_coverage` is an object keyed by rule ID. An empty object means no
rule reported additional execution coverage. Existing `scan.artifacts` describes
index coverage and role matching. Role matching alone cannot show applicability.
A recoverable rule exception records `error`. Selected similarity rules record
`not_applicable` with reason `similarity_disabled` when configured off.

For explicit split input overlap, each directional pair shows both populations
and the status `applied`, `partial`, or `not_applicable`. A missing split has a
null population. Each observed population provides the artifact paths,
`observed_rows`, `total_rows`, `comparable_rows`, and an `excluded` count by
reason. Observed rows include rejected rows. The total is null for unindexed
or truncated artifacts. The exact overlap ratio divides unique affected target
rows by comparable target rows. It is null when the pair cannot be evaluated.
`affected_target_rows` at the rule level counts each target row once across
pairs. `model_inputs` lists the applied selection per artifact path. Findings
contain no raw input values.

Declared group overlap uses the same pair and population keys and lists the
configured group paths under `group_fields`. Training label inconsistency
uses one `training` population with the same population keys and an
`affected_training_rows` count.

Near-duplicate coverage records the role-scoped `source_artifacts` and
`target_artifacts`, row counts admitted to the similarity index by path, the
similarity `threshold` and `method`. `candidate_pairs` counts distinct
role-eligible pairs found in admitted buckets before filtering. The
`skipped_buckets` histogram counts eligible skipped buckets by membership
size. An over-limit bucket can share candidate pairs with other buckets, so
these counts cannot be converted into a number of missed pairs.
`incomplete_artifacts` names files with partial or skipped indexing or rows
missing from the similarity index. Either kind of omission marks a rule
`partial`. Even with status `applied`, MinHash candidate retrieval is
approximate. Exact Jaccard is computed for candidate pairs that enter scoring.

For the template-aware cross-split rule, coverage adds `template_aware` with
`method_version`, `observed_pairs`, `unobserved_pairs` and
`observation_budget_exhausted`. These pair counts describe only the matches
eligible to be reported; `observed_pairs` includes short but located inputs.
A missing or unverifiable input on either side is counted as unobserved and
changes `applied` to `partial`. If the scan-wide input observation budget
is exhausted, no partial subset of the observations is used.

The opt-in rule adds `near_duplicate_kind`, `kind_counts`,
`kind_representatives`, `highest_similarity_match` and `method_version`
under finding evidence. Counts include all eligible pairs before applying
the related-record evidence cap. Each observed category has a representative
with its training path and row, Jaccard score, `template_ratio` (the smaller
verified envelope fraction across both rows; zero if the envelopes differ),
`residual_score` (ordered token Dice), `residual_words` (train then holdout),
and a reason code. Unmeasured values are null. The primary score is for the
primary evidence row; `highest_similarity_match` separately binds the overall
highest Jaccard to its own row. Report evidence never includes prompt or
payload text. When opt-in is disabled these fields are absent.

For the separate declared-question profile, `method` is
`declared_question_v4`. Ordinary coverage keys describe the question
index, not rendered prompts. `reported_pairs` counts review candidates
before evidence truncation; `rejected_pairs` counts exact declared inputs
(`exact_input`), insufficient context (`insufficient_context`), and
identical or sufficiently similar passages with different final questions
(`shared_passage_different_question` or `similar_passage_different_question`)
separately. If the observation budget
is exhausted, coverage is `partial` with reason
`input_observation_budget_exhausted`; no partial subset is scored.

Its findings add `candidate_source: declared_question`,
`near_duplicate_kind: needs_review` and `method_version`.
`similarity_score` gives the primary training row's question Jaccard,
which can be 1.0 when the question is unchanged but the choices differ.
Each bounded training match supplies its own question score,
`matched_prose_words`, `options_score`, `options_equal`, and
`math_difference` (`no_tokens`, `unchanged`, `value_change`, or
`operator_change`). Choice fields are null when not declared. The math
indicator describes lexical token differences, not solved equations.
Matches accepted via the short-question path carry either
`review_basis: short_question_shared_choice` with `shared_choice_count`,
or `review_basis: short_question_choice_extension` with no shared-choice
count.
Questions, choices and mathematical tokens are not emitted.

## Design Decisions

- JSON is the required MVP machine-readable report format.
- Findings use the same schema across reports.
- High-volume rule evidence is aggregated and bounded without hiding complete match counts.
- Diagnostics are separate from findings.
- Timestamps are allowed only as report metadata.
- Relative paths are required.
- Deterministic JSON excludes optional scan timing metadata.
- Active rule scope is recorded so an empty selected scan cannot be mistaken for a full clean scan.
- Artifact coverage is recorded so a clean result can be distinguished from an incomplete or ambiguously classified scan.

## Open Questions

None.

## Dependencies

- [Finding Model And Schema](../01-concepts/finding-model-and-schema.md)
- [CLI Contract And Exit Codes](cli-contract-and-exit-codes.md)
- [Scan Pipeline](../02-architecture/scan-pipeline.md)

## Future Considerations

Future report formats must not redefine the finding schema. SARIF can be added as a rendering of the same findings.
