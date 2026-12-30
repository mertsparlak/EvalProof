# Configuration And Schema

## Question

How does MVP configuration work?

## Configuration File

The MVP configuration file is `evalproof.yaml` at the scan root unless the CLI specifies another path.

Configuration is optional. Defaults must allow `evalproof scan .` to run without setup.

## Supported Configuration

The MVP supports:

- include patterns
- exclude patterns
- artifact role overrides
- optional schema contracts for explicitly configured dataset artifacts
- optional provenance contracts for explicitly configured dataset artifacts
- disabled rules
- severity overrides
- minimum failing severity
- scan limits
- similarity settings for near-duplicate rules

No other configuration is required for MVP.

## Schema

```yaml
include:
  - "**/*"
exclude:
  - ".git/**"
  - "node_modules/**"
  - ".venv/**"

artifacts:
  - path: "data/train.jsonl"
    roles: ["training_dataset"]
    schema:
      required: ["messages"]
      fields:
        messages:
          type: array
          nullable: false
        sample_id:
          type: string
          nullable: true
  - path: "data/eval.jsonl"
    roles: ["evaluation_dataset"]

rules:
  disabled:
    - "contamination.rag_answer_leakage"
  severity:
    contamination.train_eval_overlap: critical

ci:
  fail_on: high

limits:
  max_file_mb: 100
  max_rows_per_artifact: 250000

similarity:
  enabled: true
  shingle_size: 3
  num_hashes: 64
  bands: 16
  threshold: 0.85
  focus_roles:
    - user
  focus_fields:
    - prompt
    - input
    - query
    - user
    - user_message
```

Top-level keys outside `include`, `exclude`, `artifacts`, `rules`, `ci`, `limits`, and `similarity` are invalid.

Schema field types:

- `include`: list of strings
- `exclude`: list of strings
- `artifacts`: list of objects with `path` string, `roles` list of artifact role strings, optional `schema` and `provenance` objects
- `rules.disabled`: list of rule id strings
- `rules.severity`: object mapping rule id strings to severity strings
- `ci.fail_on`: severity string
- `limits.max_file_mb`: positive integer
- `limits.max_rows_per_artifact`: positive integer
- `similarity.enabled`: boolean
- `similarity.shingle_size`: positive integer
- `similarity.num_hashes`: positive integer
- `similarity.bands`: positive integer
- `similarity.threshold`: number between `0.0` and `1.0`
- `similarity.focus_roles`: list of strings
- `similarity.focus_fields`: list of strings
- `similarity.template_aware`: boolean
- `similarity.declared_input_candidates`: boolean

Allowed severity strings are `critical`, `high`, `medium`, and `low`.

Invalid role strings, invalid severity strings, invalid rule ids for MVP rules, and wrong field types make the configuration invalid.

## Explicit Dataset Schema Contracts

`artifacts[].schema` declares the record structure the user expects for one exact dataset artifact. It is opt-in: EvalProof does not infer a schema and does not apply this contract to artifacts without `schema`.

A schema-bearing artifact must satisfy all of these conditions:

- `roles` is non-empty and contains only `training_dataset`, `evaluation_dataset`, or `benchmark_dataset`.
- `path` has a structured extension: `.json`, `.jsonl`, `.ndjson`, `.csv`, `.yaml`, `.yml`, or `.toml`.
- `.parquet` is also supported with the optional extra; missing dependencies are
  scan diagnostics rather than invalid configuration or schema violations.
- `path` resolves to a regular file inside the scan root.
- `path` is matched by `include` and is not matched by `exclude`.
- No other artifact entry has the same normalized path.

Schema-bearing path validation occurs after configuration loading and before artifact discovery. Any violation is invalid configuration and exits with code `3`; a declared contract must never be silently skipped.

The `schema` object accepts only:

- `fields`: required non-empty object mapping field names to field contracts.
- `required`: optional list of field names; default `[]`.

Each field name must be a non-empty top-level key. Dots, brackets, and nested field paths are invalid. Each field contract accepts only:

- `type`: required; one of `string`, `integer`, `number`, `boolean`, `object`, or `array`.
- `nullable`: optional boolean; default `false`.

Every name in `required` must be unique and must also exist in `fields`. Declared fields that are not required may be absent. Additional record fields are allowed. Values are never coerced: for example, the string `"42"` does not satisfy `integer`, and booleans do not satisfy `integer` or `number`. A `number` must be finite. For CSV artifacts, every declared field type must be `string` because the MVP CSV reader does not infer scalar types.

Contract enforcement and evidence behavior are defined in [`dataset.schema_contract_violation`](../03-rule-design/contamination-rules.md#datasetschema_contract_violation).

## Explicit Provenance Contracts

`artifacts[].provenance` is an optional object for explicitly configured dataset
roles only. All roles must be training/evaluation/benchmark roles. The target must
be a supported text artifact, an existing regular file inside scan root and
included by discovery, using the same fail-fast policy as schema-bearing targets.
Empty provenance `{}` is valid and imposes no required metadata. Null provenance,
unknown keys and wrong field types are config errors (`3`).

Allowed keys are `required`, `version`, `fingerprint`, `source`, `generator`, `license`, `card`.
`required` defaults to `[]` and is a unique list chosen from these leaf names:
`version`, `fingerprint`, `source.type`, `source.ref`, `source.revision`,
`generator.name`, `generator.version`, `license`. Parent names are not accepted.
Required leaves need not be present in the declaration; their absence is a rule
finding, not invalid config. Missing, null and trimmed-empty strings count as absent.

All metadata leaves accept strings or null, never numeric/boolean/container
coercion. Surrounding string whitespace is trimmed. `source` and `generator` may
be absent/null or objects, with only the listed leaves. A nonempty `source.type`
is `local` or `remote`; no type is inferred from the ref. A nonempty fingerprint
must be 64 hex digits with optional case-insensitive `sha256:` prefix, stored as
lowercase `sha256:<hex>`. It means the semantic artifact fingerprint defined by
Project Index, not a raw file checksum. `license` is opaque text.

For `source.type: local`, a nonempty ref is a single scan-root-relative file path.
Normalize backslashes and redundant `.` separators. Reject absolute paths, drive
paths, UNC, any `..` segment, colon, NUL or control characters. Resolve symlinks
and reject any root escape before target inspection. Errors must not echo the raw
ref. The source need not be a discovered artifact and may be excluded; only its
regular-file existence is checked, never its contents or relationship to the target.
Missing sources are findings, not configuration failures. Remote refs are opaque
strings and are never resolved or fetched. Missing local refs are handled only by
an explicit `required: [source.ref]` declaration.

The three finding contracts live in
[Contamination Rules](../03-rule-design/contamination-rules.md#provenance-rules).

### Explicit Local Dataset Card

`card` is optional; when supplied it must be a nonblank string naming a local
`.md` or `.markdown` file relative to scan root. Null, control characters, URLs,
absolute paths and root escapes are config errors. Apply the local source path
normalization and resolved containment policy above. A card may be excluded from
discovery; it is read only through this explicit binding. Missing, non-file or
unreadable cards are indexing diagnostics, not config errors or proven absence
of license metadata. No implicit README search, Hub download or new dependency.

The initial integration reads only the top-level `license` in card YAML front
matter. Explicit nonblank `provenance.license` takes precedence; otherwise card
facts can satisfy `required: [license]`. No other provenance field is inferred.
Cards are inspected when linked even if license is not required, making an
unreadable explicit dependency visible. Parsing and observation states belong to
[Dataset Card Facts](project-index.md#dataset-card-facts); finding behavior belongs
to the referenced rule contract. Profile gains no new measurement or raw metadata
output. Language/task distributions are deferred because they are card claims,
not measurements of observed dataset rows.

## Similarity Defaults

Default `similarity.enabled` is `true`.

Default `similarity.shingle_size` is `3`.

Default `similarity.num_hashes` is `64`.

Default `similarity.bands` is `16`.

Default `similarity.threshold` is `0.85`.

Default `similarity.focus_roles` is `["user"]`.

Default `similarity.focus_fields` is `["prompt", "input", "query", "user", "user_message"]`.

Default `similarity.template_aware` is `false`. Enable it only for a scan
where you can declare the complete per-example input separately from the
rendered prompt. The option affects only
[`contamination.train_eval_near_duplicate`](../03-rule-design/contamination-rules.md#contaminationtrain_eval_near_duplicate)
and does not change which text the similarity engine indexes or how it finds
candidates. For example, with a rendered `prompt` field and a separate string
`payload` field on both sides:

```yaml
similarity:
  template_aware: true
  focus_fields: [prompt]
artifacts:
  - path: train.jsonl
    roles: [training_dataset]
    split: train
    model_input:
      fields: [payload]
  - path: test.jsonl
    roles: [evaluation_dataset]
    split: test
    model_input:
      fields: [payload]
```

The first opt-in profile uses a single top-level string slot in
`model_input.fields` with no message selection. Do not map a short question
alone if variable context, options, or other fields also form the example
input. The scanner does not infer an input field or strip an inline prompt
based on formatting. Unverifiable inputs produce review findings; a passing
CI exit code does not imply that the template-aware coverage was complete.

Default `similarity.declared_input_candidates` is `false`. This separate
experimental profile uses declared question text for cross-split candidate
retrieval instead of rendered prompt text. It applies only to
`contamination.train_eval_near_duplicate`. Use either this profile or
`template_aware` in a scan, not both; enabling both is invalid configuration.
To compare both modes, run two scans.

```yaml
similarity:
  declared_input_candidates: true
artifacts:
  - path: train.jsonl
    roles: [training_dataset]
    split: train
    model_input:
      fields: [question, choices_text]
  - path: test.jsonl
    roles: [evaluation_dataset]
    split: test
    model_input:
      fields: [question, choices_text]
```

Declare one ordered scalar string field for question text, or two with
choices as the second string. For a multiple-choice dataset, provide the
choices as text in their input order; arrays are not implicitly converted.
Use one uniquely labeled choice per line, such as `A) choice text`, to make
the short-question and shared-passage checks eligible. Unstructured choice
text can still have a similarity score without those checks.
Do not omit per-example context that belongs in the question. Missing,
non-string, blank, or oversized values are not substituted with rendered
text. This profile fixes character trigrams, 64 hashes, 16 bands and a
0.65 question threshold; the ordinary rendered-text settings still apply
to the other near-duplicate rules.

The similarity configuration applies only to near-duplicate rules. Exact-overlap rules do not use MinHash or LSH.

## Defaults

Default includes:

- all supported files under the scan root

Default excludes:

- `.git/**`
- `node_modules/**`
- `.venv/**`
- `venv/**`
- `__pycache__/**`
- `dist/**`
- `build/**`
- `.next/**`
- `.cache/**`
- `target/**`
- `coverage/**`
- `evalproof_report.json`
- `evalproof_profile.json`
- `evalproof_comparison.json`

Default `ci.fail_on` is `high`.

## Pattern Semantics

Include and exclude patterns use repository-relative POSIX-style glob paths with `/` separators, regardless of operating system.

Exclude patterns take precedence over include patterns.

## Precedence

Configuration precedence:

1. CLI options.
2. Configuration file.
3. Built-in defaults.

Artifact role overrides from configuration replace heuristic roles for the specified path.

Artifact paths are normalized to repository-relative POSIX form by replacing `\` with `/` and removing one leading `./`. Artifact entries use exact paths, not glob patterns. Duplicate normalized artifact paths are invalid even when neither entry declares a schema.

## Invalid Configuration

Invalid configuration is a fatal scan error and must produce a nonzero exit code as defined in [CLI Contract And Exit Codes](../05-cli-and-reports/cli-contract-and-exit-codes.md).

## Profile Configuration Use

The post-MVP profile command uses the existing config structure and path checks;
it adds no configuration key in v1.25. Similarity and rule/CI settings do not
affect calculation execution, but their types remain validated. Dataset selection
uses the existing artifact roles and [default excludes](#defaults). The
profile command additionally excludes its resolved output path regardless of user exclude overrides, as
specified in [CLI Contract](../05-cli-and-reports/cli-contract-and-exit-codes.md#profile-command).

### Per-Artifact Profile Settings (v1.26)

An artifact may declare `profile`, an object with only `text_fields` and
`categorical_fields`. This is allowed only for dataset roles and structured
formats accepted by artifact schemas (including optional Parquet). An explicit
profile target must be an included, non-excluded regular file within the root,
under the same validation policy as schema/provenance targets. Scan validates
this configuration but does not produce measurements or apply these settings to
rules. No top-level profile key is added.

- `text_fields`: optional array of unique non-blank top-level field names. Dot/
  bracket paths are rejected; nested extraction is not supported. Names are
  case-sensitive and preserved exactly, then sorted for deterministic execution.
  Omission uses canonical input alias selection. An empty array disables length
  measurements for this artifact. A nonempty array replaces the default selector
  with one independent length measurement per named field; no concatenation.
- `categorical_fields`: optional array of objects with required `name` and optional
  boolean `expose_values` (default false); no other keys. Names follow text_fields
  validation, must be unique, and sort by name. Empty/omitted means no categorical
  measurements. A field may appear in both lists for independent measurements.

`profile: {}` keeps defaults. Null, unknown keys, duplicate fields, unsupported
roles/formats and invalid values are configuration errors (3), including in scan.
Raw category exposure is restricted to the named field; there is no global opt-in.
Measurement definitions belong to [Project Index](project-index.md#dataset-measurement-calculations).

## Explicit Dataset Inputs

A structured dataset artifact may set `split` to `train`, `validation`, or
`test`. Use the training role for train and an evaluation or benchmark role
for holdout splits. Shards share the same split value.

`model_input` requires an explicit split and declares the fields the comparison
will observe. It supports ordered, case-sensitive top-level string `fields`,
`messages` with a top-level `field` and case-sensitive selected `roles`, or
both. CSV supports scalar fields only. The comparison uses field position as
the logical slot, so files can use different physical names. All mappings in a
scan must agree on the number of scalar slots and the set of selected roles.
For chat records, message order and role are part of the input. Selected chat
content must be a string. Check that the projection matches training
preprocessing before interpreting its result as model-input overlap.

```yaml
artifacts:
  - path: train.jsonl
    roles: [training_dataset]
    split: train
    model_input:
      messages:
        field: messages
        roles: [system, user]
  - path: test.jsonl
    roles: [evaluation_dataset]
    split: test
    model_input:
      messages:
        field: messages
        roles: [system, user]
```

An explicit split can also declare `group_field`. A string selects a top-level
key. A list of strings traverses nested objects, such as
`[metadata, split_group_id]`. All split files should map the same kind of
provenance group. Choose the unit of independence for the evaluation.

For a single-label training task, use `training_target` with a `field` path
of the same form and a list of at least two distinct permitted string
`values`. This requires a train split and a model input. Training shards
share a label vocabulary. Values are case-sensitive and compared as stored.

## Design Decisions

- Configuration is optional to preserve zero-setup scanning.
- The MVP config is intentionally small.
- Role overrides are required because heuristic artifact detection cannot be perfect.
- Explicit schema contracts are attached to exact dataset artifacts so validation never depends on role or schema inference.
- A declared schema path that discovery would skip is invalid configuration rather than a silent partial scan.
- Severity overrides are supported because teams differ in risk tolerance.
- Suppressions are outside MVP.

## Open Questions

None.

## Dependencies

- [Scan Pipeline](scan-pipeline.md)
- [Artifact Model And Interface](../01-concepts/artifact-model-and-interface.md)
- [Rule Engine](rule-engine.md)
- [CLI Contract And Exit Codes](../05-cli-and-reports/cli-contract-and-exit-codes.md)

## Future Considerations

Future versions may add suppressions, baselines, profiles, and policy packs after MVP behavior is stable.

