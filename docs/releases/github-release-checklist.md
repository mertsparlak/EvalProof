# GitHub Release Checklist

Target: `v1.1.0`, **EvalProof 1.1.0**, first GitHub source release for
`mertsparlak/EvalProof`. Use [the release notes](1.1.0.md). Prepare and
verify locally; do not push, tag, create a remote draft, or publish
without the repository owner's approval.

## Local Gate

- Identify the exact candidate commit on `feat/dataset-trust-next`
  and verify the worktree is clean. Check the candidate against the
  actual remote `main` and check that `v1.1.0` is unused.
- Build the sdist and wheel from a clean snapshot of that commit.
  Verify Apache-2.0 license inclusion, CLI entry point, runtime version,
  and report version. Ensure no real dataset, report, credentials, or
  temporary output is in the snapshot or release artifacts.
- Run pytest with `EVALPROOF_RELEASE_SMOKE=1`, including the 100k-row
  smoke. Install the built wheel independently in base and Parquet
  environments. Run `tests/installed_package_smoke.py --gui` outside
  the checkout in the base environment, and with `--parquet --gui` in
  the optional environment. The GUI gate must open real Tk, exercise
  profile and scan comparisons, and match CLI JSON exports. A pytest
  GUI skip is not proof that this gate passed.
- Confirm the scan, profile, compare, and CLI exit-code contracts,
  including generated-report discovery exclusions. Both experimental
  similarity modes must default to false. Check the README logo's
  relative path and the tagged source installation instructions.

## After Push Approval

1. Push only `feat/dataset-trust-next`; open a PR targeting `main`.
   Confirm that the reviewed changes and candidate SHA appear in the PR.
2. Require green Python 3.11-3.14, release scale, Parquet, package, and
   Windows Tk checks for the PR. Merge only after approval; do not force
   push or rewrite an existing branch or tag.
3. Record the actual resulting commit on `main`. Require green checks
   on that exact commit as well. If its tree differs from the locally
   verified candidate, repeat the local build and checks for that tree.
   Stop on a failed or missing gate, conflicting tag, or unexpected
   commit. Do not treat an older green run as evidence.

## After Tag And Publish Approval

1. Create an annotated `v1.1.0` tag pointing at the recorded, verified
   `main` commit. Push only that tag. Independently confirm where the
   remote tag points before creating the release.
2. Create a **draft** release from the existing tag. Use title
   **EvalProof 1.1.0** and paste the prepared notes. With `gh`, the
   [`--verify-tag` option](https://cli.github.com/manual/gh_release_create)
   prevents the command from silently creating a new tag. GitHub
   provides source ZIP and tarball downloads. No additional artifacts
   or PyPI upload are part of this release.
3. Check the tag, commit, source links, install warning, and rendered
   README/logo in the draft's tagged source. Publish as a stable release
   only after the owner approves publication. Verify the public page
   links to the same target and downloads.

The first public install path is the tagged GitHub source in a fresh
virtual environment. Do not instruct users to run `pip install evalproof`:
that PyPI distribution belongs to a different project.
