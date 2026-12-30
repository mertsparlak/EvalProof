# CLI Contract And Exit Codes

## Question

How must the MVP CLI behave, including exit codes?

## MVP Command

The MVP command is:

```text
evalproof scan [path]
```

If `path` is omitted, the scanner uses the current working directory.

The rule discovery command is:

```text
evalproof rules
```

`evalproof rules` lists all built-in rules in deterministic rule ID order. It does not read configuration, discover files, build a project index, execute a scan, or write a report. It has no JSON output mode.

## Rule Selection

The `scan` command accepts an optional comma-separated rule allowlist:

```text
evalproof scan [path] --rules <rule-id>,<rule-id>
```

When `--rules` is absent, all registered rules run except rules disabled by configuration. When it is present, only the selected rule IDs are candidates, and `rules.disabled` still takes precedence.

Rule IDs are case-sensitive. Whitespace around comma-separated IDs is ignored and duplicate IDs are removed. Empty IDs, unknown IDs, and selections that resolve to no enabled rules are invalid CLI usage and return exit code `2` before discovery starts. Rule execution and report order remain deterministic regardless of the order supplied on the command line.

## Supported Options

```text
--config <path>       Use an explicit configuration file.
--json               Write JSON report to stdout.
--output <path>      Write JSON report to a file. Requires --json.
--fail-on <severity> Override configured failing severity.
--no-color           Disable terminal colors.
--rules <ids>        Run only selected comma-separated rule IDs.
```

Tag, wildcard, prefix, and regular-expression rule selection are not supported.

## Literal File Selection

Repeat `--file` on `scan` to select files by literal name. Relative paths
are relative to the scan root. Absolute paths and symlinks must resolve to
regular files inside the root. The selected files replace discovery globs
and are sorted and deduplicated. Artifact configuration is applied to the
selected files. For supported formats and role assignment, see the
[artifact contract](../01-concepts/artifact-model-and-interface.md).

An unsupported selection or an out-of-root path exits with code `2`.
An absent selected file exits with code `4`. Use `--file=NAME` for relative
names starting with a hyphen.

## Desktop Command

`evalproof gui` opens the local Tk desktop app. Folder selection uses the
normal discovery path. File selection uses literal file mode. The app runs
the CLI scanner in a background process and renders its JSON report.
Results from exit codes `0` and `1` are available for export. Cancelled or
failed attempts have no exportable result. Export requires an explicit
destination. The project files are left in place.

The desktop **Compare** view runs the [Compare Command](#compare-command)
in a background process with the selected baseline and candidate reports.
It does not open the original datasets. The table shows up to 100 rows
per page. Profile results can be filtered to changes and coverage limits;
that view shows changed values and coverage limits before denominator-only
changes. Use **All** for the original profile comparison order.
Scan results put exact split-input directions before observed rule counts.
Only a successful comparison can be exported. Export writes the complete
comparison JSON, regardless of the displayed page or filter, and cannot
replace either input report. Scan results and comparison results are separate.
The default export filename `evalproof_comparison.json` is excluded by
default discovery. Keep reports with custom names outside dataset roots.

## Default Behavior

Without `--json`, the CLI prints a human-readable terminal summary.

The scanner writes a JSON report to `evalproof_report.json` in the scanned folder when no explicit output path is provided.

With `--json`, the CLI prints the JSON report defined in [JSON Report](json-report.md) and still writes the default report file unless `--output` is provided.

`--output` is valid only with `--json`. When `--output` is used with `--json`, JSON is written to the output path and terminal output remains concise. Using `--output` without `--json` is invalid CLI usage.

## Profile Command

`evalproof profile [path]` is a separate post-MVP command. Path defaults to the
working directory. Accepted options are --config, --json, --output and --no-color,
with the same path/output semantics as scan. --rules, --fail-on and unknown
options are invalid usage (2), before root/config/discovery access. --output
without --json is also invalid usage. Help returns 0 without reading files.

Profiling writes `evalproof_profile.json` under its root by default. With --json
and no --output it also prints JSON to stdout; with both it prints only a short
completion line. A relative --output resolves against the working directory.
Exclude that resolved output from profile indexing even if config overrides
default exclusion patterns. No source artifacts are modified by calculation.

Root/discovery failures return 4; config validation failures return 3; index,
measurement or serialization internal errors return 6; file writing failures
return 5. CLI usage validation precedes root access, root validation precedes
config validation, then discovery/indexing/measurement/reporting follow. Unreadable
individual artifacts produce their existing diagnostics and do not crash profiling.

A completed profile returns 0, including empty or partial profiles with warnings.
This means processing completed, not that the dataset is trustworthy or good.
It never returns 1 or applies rules.disabled, rules.severity or ci.fail_on.
The terminal summary shows root, dataset artifact count, measurement count,
complete/partial/skipped coverage counts, diagnostic count and report path.
It has no CI pass/fail verdict or quality score. --no-color remains a no-op for
the uncolored renderer. [JSON Report](json-report.md#profile-report) owns JSON.

## Compare Command

`evalproof compare BASELINE_REPORT CANDIDATE_REPORT [--json] [--output PATH]`
accepts two local EvalProof reports of the same type (profile or scan),
of at most 64 MiB each. It does
not read the dataset, discover artifacts, execute rules or read configuration.
Help returns 0 without reading inputs. To compare exact split leakage,
scan both versions with `--rules contamination.split_input_overlap`
and the same explicit split paths and model-input projections.

The default output is a terminal summary with no report written to disk. It
shows artifact and measurement counts, limitations and up to 20 changed or
limited rows for profiles. Scan summaries list exact split directions first,
then up to 20 nonzero or changed observed rule counts. Fraction differences
in profiles appear as percentage points.
`--json` emits only JSON unless `--output` is supplied; then an atomic
write is followed by a short confirmation. No input report may be the output
target, including path aliases. [JSON Report](json-report.md#comparison-report)
defines the output and when deltas are valid.

Completed comparisons return 0, including incomplete coverage and
measurement changes. Invalid usage, including `--output` without `--json`
or attempting to overwrite an input, returns 2. Invalid/oversized reports or
unsupported types or schema versions return 3. Missing/unreadable inputs
return 4, output-write failures return 5, and unexpected errors return 6.
Compare has no finding severity threshold and never returns 1.

## Exit Codes

Exit codes:

- `0`: scan completed and no finding met or exceeded the failing severity, or rule listing/help completed successfully.
- `1`: scan completed and at least one finding met or exceeded the failing severity.
- `2`: invalid CLI usage.
- `3`: invalid configuration.
- `4`: scan root is unreadable or not found.
- `5`: output path cannot be written.
- `6`: unexpected internal error.

The default failing severity value is defined in [Configuration And Schema](../02-architecture/configuration-and-schema.md). This document defines how the CLI applies that value to process exit behavior.

Invalid `--fail-on` values are invalid CLI usage and must return exit code `2`.

`evalproof --help`, `evalproof scan --help`, and `evalproof rules --help` print help
without scanning or writing reports. Missing commands remain invalid usage (`2`).

## Terminal Summary

The terminal summary must include:

- scan root
- number of artifacts scanned
- active rule mode and active rule count
- number of findings by severity
- highest-severity findings with rule id, path, and message
- path to JSON report if written

The terminal summary must not be the machine-readable contract.

`evalproof rules` renders one deterministic block per registered rule, sorted by
rule ID. Each block contains the ordinal, ID, title, severity, confidence, default
CI behavior, tags and a wrapped description. Metadata is kept on separate lines;
the renderer uses a fixed 96-column wrapping width so captured output does not
change with the caller's terminal size. This formatting is informational only and
does not change rule selection, execution order or JSON contracts.

## CI Behavior

CI systems should use exit codes and JSON output.

The CLI must not require interactive input.

The CLI must not require network access.

## Design Decisions

- `scan` remains the scanning command; `rules` is the read-only rule discovery command.
- JSON output is the machine-readable contract.
- Every completed scan writes a JSON report file.
- Exit code `1` means trust findings crossed the configured threshold, not that the scanner crashed.
- Invalid configuration and internal errors use distinct exit codes.

## Open Questions

None.

## Dependencies

- [MVP Scope](../00-product/mvp-scope.md)
- [Configuration And Schema](../02-architecture/configuration-and-schema.md)
- [JSON Report](json-report.md)

## Future Considerations

Future commands may add config initialization, SARIF output, baselines, or suppressions after the MVP is stable.
