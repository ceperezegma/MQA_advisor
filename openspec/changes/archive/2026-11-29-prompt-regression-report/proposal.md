## Why

The live prompt regression (#24) can only test the active prompt version, shares the `integration` marker with
the PPE and network tests, leaves no per-case record, and only checks that at least one theme is acceptable.
A new prompt version should be testable before it is activated, with a record to compare (issue #38).

## What Changes

- The live prompt regression gets its own `llm` pytest marker; the default run excludes `integration` and `llm`.
- The theme and keyword proposals accept an optional prompt version; without it they use the active one.
- The test run takes `--themes-version N` and `--keywords-version M`; testing a version does not activate it.
- Each live run writes an `.xlsx` report under `logs/prompt_regression/` with one row per case and a run sheet.
- A case may list required themes. A road traffic case requiring `TRAN` is added (9 cases).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `prompt-regression-examples`: 9 cases, `llm` marker, selectable versions, required themes, per-case report.
- `theme-proposal`: the caller may choose the prompt version.
- `keyword-proposal`: the caller may choose the prompt version.

## Impact

`pyproject.toml`, `src/mqa_advisor/propose.py`, the tests and the regression fixture, `CLAUDE.md`, `README.md`
and ADR-0018 (marker name). The `propose` step and the active versions do not change. No new dependency.
Temporal checks are out of scope: there is no temporal proposal.
