## Why

Each stored proposal records which prompt version made it, but not what it cost. Tokens, estimated cost and
latency exist only in the run log (`logs/propose/`) and as per-catalogue totals in `propose_report.xlsx`, so
they cannot be queried per resource (GitHub issue #37). The prompt provenance (`prompt_name`,
`prompt_version`, `prompt_sha256`, `model`) is already stored and does not change.

## What Changes

- `proposed_property_value` gets six nullable columns: `input_tokens`, `cached_tokens`, `output_tokens`,
  `cost_usd` (estimate), `latency_s` and `calls`.
- The figures belong to one **proposal** (the theme or the keyword proposal of one resource), summed over its
  calls, retries included. They are repeated on every row of that proposal, so a total counts each
  `(resource_pk, property_uri)` once.
- `connect()` adds any missing usage column to an existing database; earlier rows are kept with NULL figures.
- Negative figures are rejected before anything is written.
- A kept earlier proposal (its new call failed) keeps its original figures.
- The dry run, the run summary, the log lines and `propose_report.xlsx` do not change.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `catalogue-database`: the proposal table gets the usage columns, `connect()` adds them to an existing table,
  the storage functions write, check and read them, and the module documentation states the counting rule.
- `propose-step`: each stored row records the usage of its own proposal.

## Impact

- Code: `src/mqa_advisor/catalogue_db.py`, `src/mqa_advisor/propose_step.py`.
- Data: an existing database is altered in place (columns added only; no row is changed or removed).
- Docs: `docs/design/theme-keyword-proposals.md` section 5, `CONTEXT.md`, ADR-0018, `CLAUDE.md`, and the
  `--dry-run` wording of `README.md` (it may add missing columns).
- No new dependency, no CLI change.
