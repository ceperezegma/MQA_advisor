## Context

See proposal.md - Why. `propose_step` already sums tokens and cost per resource (`_CountingClient`), and
`LLMResult` carries the latency of each call. `replace_proposals()` deletes and re-inserts all rows of a
resource, including the earlier rows it keeps after a failed call. `connect()` creates tables with
`CREATE TABLE IF NOT EXISTS`, which does not change an existing table.

## Goals / Non-Goals

**Goals:** queryable per-proposal usage with the smallest schema change; existing proposals survive.

**Non-Goals:** no figures for failed or skipped proposals (they store no row); no backfill from the run log;
no change to the report, the summary or the log; no general migration framework.

## Decisions

- **Columns on `proposed_property_value`, repeated per row**, over a separate per-proposal table: the user's
  decision. One table keeps the cascade, replace and kept-rows behaviour unchanged. The price is that a plain
  `SUM` over all rows over-counts, which the docs state.
- **One constant of `(name, type)` pairs** feeds the `CREATE TABLE` and the migration. The column list used
  to insert and read comes from the fields of `ProposedValue`, because rows are written and read by position:
  a separate list could put a figure in the wrong column while a round trip still looked right. The insert
  placeholders are derived from that list.
- **Migration with `ALTER TABLE ... ADD COLUMN`** for each column missing from `PRAGMA table_info`, run by
  `connect()` after the schema script. It is idempotent, and a partly altered table is completed by the next
  call. Alternative (delete and rebuild the database) would throw away paid proposals.
- **`cached_tokens` and `calls` are stored too**: the cost depends on the cached tokens, and `calls` explains
  figures that are several calls' worth. `calls` counts model calls (empty answers are retried), not the SDK's
  HTTP retries; `latency_s` includes the time of those HTTP retries.
- **One counting wrapper per proposal** instead of one per resource; the per-resource totals are the sum of
  the two, so summary, log and report stay as they are.
- **The figures are exact for stored rows**: only an `ok` proposal is stored, and an `ok` proposal never had a
  failed call, so every billed call of it was counted.
- **ADR:** the provenance paragraph of ADR-0018 is extended; this does not warrant a new ADR.

## Risks / Trade-offs

- [`SUM` over all rows over-counts] → the counting rule is in the design doc, `CONTEXT.md` and the module
  docstring.
- [A dry run calls `connect()`, so it also adds the columns to an old database] → schema only, no row is
  written or changed; `connect()` already creates missing tables there.
- [Rolling back the code after the migration] → the earlier code names its columns when reading and writing,
  and the new ones are nullable, so it keeps working. But when it re-stores the rows it keeps after a failed
  call, it writes only the old columns, so their figures become NULL without a message. The same applies to an
  older checkout that runs `propose` on the same database.

## Migration Plan

Automatic on the first `connect()`. Nothing to do by hand.
