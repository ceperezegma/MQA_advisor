## 1. Storage

- [x] 1.1 In `catalogue_db.py` add the usage-column constant, use it in the `CREATE TABLE`, the column list and the insert placeholders, and add the six fields (default `None`) to `ProposedValue`; verify with new-database and round-trip tests in `tests/test_catalogue_db.py` (update `_insert_raw`)
- [x] 1.2 Make `connect()` add the missing columns with `ALTER TABLE`; verify with old-table, partly-altered and second-connect tests
- [x] 1.3 Reject negative figures in `_check_proposals` and add the counting rule to the module docstring; verify with a parametrized rejection test and a docstring test

## 2. Propose step

- [x] 2.1 In `propose_step.py` count each proposal separately (`ProposalUsage`, with latency and calls) and pass it into each `ProposedValue`, keeping the per-resource totals as the sum; verify with `FakeBackend` tests for own figures, a retried proposal, kept earlier figures and unchanged summary totals

## 3. Docs and verification

- [x] 3.1 Update `docs/design/theme-keyword-proposals.md` section 5, `CONTEXT.md` (Proposal), ADR-0018 provenance and `CLAUDE.md`; verify by reading the diff
- [x] 3.2 Run `uv run ruff check src/ tests/`, `uv run ruff format src/ tests/` and `uv run pytest`; verify all pass
- [x] 3.3 Back up the database, run `uv run python -m mqa_advisor.pipeline 52north --steps propose --limit 2` and compare the stored figures with the run log; verify `--dry-run` still writes no row
