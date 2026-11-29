# propose-step Specification

## Purpose
The opt-in `propose` step of the pipeline: it proposes themes and keywords for every Dataset and standalone Data
Service of a catalogue already in the database, saves the valid proposals, and reports every problem in an Excel file
(ADR-0016, ADR-0017, ADR-0019).

## Requirements

### Requirement: The propose step is opt-in
The pipeline SHALL accept `propose` as a step, run after `db` when selected. The default step list SHALL remain
`manifest,fetch,db`, so `propose` runs only when asked for. `--steps propose` and `--steps db,propose` SHALL work;
`propose` alone SHALL read the catalogue already in the database without running another step.

#### Scenario: Default steps
- **WHEN** the pipeline is run without `--steps`
- **THEN** the `propose` step does not run and no model is called

#### Scenario: Propose alone
- **WHEN** `--steps propose` is given and the catalogue is in the database
- **THEN** only the propose step runs, on the existing rows

#### Scenario: After the load
- **WHEN** `--steps db,propose` is given
- **THEN** the proposals are made after the database load, on the freshly loaded resources

### Requirement: Inputs are checked before any call
Before any step runs, the pipeline SHALL check, when `propose` is selected, that `ANTHROPIC_API_KEY` is set, that the
data-theme vocabulary can be loaded and that the active prompt files exist, and, when the `db` step is not selected,
that the catalogue has resources in the database for the selected environment. A failed check SHALL raise
`PipelineInputError`; no call, no row written and no log file SHALL result from it, and the check SHALL NOT create or
modify the database file. When `db` is selected the catalogue is checked again right after the load. A dry run needs no
key, since it calls no model.

#### Scenario: Missing key
- **WHEN** the step runs without `ANTHROPIC_API_KEY`, not as a dry run
- **THEN** a `PipelineInputError` is raised before any call and the exit code is 1

#### Scenario: Unknown catalogue
- **WHEN** the catalogue has no resources in the database
- **THEN** a `PipelineInputError` names the catalogue and the step does not start

#### Scenario: Checks come before the other steps
- **WHEN** `--steps db,propose` is given without a key
- **THEN** the input error is raised before the `db` step loads anything

#### Scenario: Unusable vocabulary
- **WHEN** the data-theme vocabulary file is missing or malformed
- **THEN** a `PipelineInputError` is raised before any step runs

### Requirement: Per-resource flow and write order
For each resource the step SHALL make the themes call and then the keywords call (the keyword call receives the
effective themes). Calls MAY run concurrently across resources, but the results SHALL be written to the database only
by the main thread, one resource at a time in resource-id order, each replacing that resource's earlier proposals.
The stored proposals SHALL NOT depend on the number of workers.

#### Scenario: Results identical for any number of workers
- **WHEN** the same catalogue is processed with 1 worker and with 4 workers using the same model answers
- **THEN** the stored proposals are identical

#### Scenario: Re-run replaces
- **WHEN** the step runs twice on the same catalogue
- **THEN** each resource has only the proposals of the second run

#### Scenario: Reload removes
- **WHEN** the `db` step reloads the catalogue after a propose run
- **THEN** the proposals are gone and the pipeline logs how many the reload removed

#### Scenario: A broken prompt stops the run
- **WHEN** an active prompt file cannot be loaded or rendered while processing a resource
- **THEN** the run stops with that error (a setup problem of the whole run, not of one resource), no further call is
  started, and the exit code is 1

### Requirement: Limit
`--limit N` SHALL restrict the step to the first N resources ordered by resource id. `N` and `--workers` SHALL be
positive integers.

#### Scenario: Limit
- **WHEN** `--limit 3` is given for a catalogue with 10 resources
- **THEN** only the 3 resources with the lowest ids are processed

### Requirement: Dry run
`--dry-run` SHALL build every prompt the run would send, call no model, write no proposal row, create no log file
and not touch the report. It SHALL print the number of calls and a token and cost estimate computed locally from text
length, labelled as rough. A resource whose prompt cannot be built SHALL be reported as an error, so a dry run that
could not estimate every resource fails with exit code 1 instead of printing an underestimate. A model missing from the
price table SHALL NOT make a resource fail; its cost is counted as zero with a warning.

#### Scenario: Nothing is written
- **WHEN** the step runs with `--dry-run`
- **THEN** the proposals table is unchanged, no file is created under `logs/propose/`, and the output shows the number
  of calls and a rough estimate labelled as such

#### Scenario: Dry run that cannot estimate
- **WHEN** a dry run meets a resource for which the step raises an unexpected error
- **THEN** the error is reported and the exit code is 1, and still nothing is written

### Requirement: Step options belong to the propose step
`--limit`, `--dry-run` and `--workers` SHALL be rejected as a usage error when `propose` is not among the selected
steps. `--workers` SHALL default to 4.

#### Scenario: Option without the step
- **WHEN** `--dry-run` is given with the default steps
- **THEN** the command fails with a usage error and nothing runs

### Requirement: Every resource is attempted and valid proposals are saved
A failure of one resource SHALL NOT stop the others, whatever its cause: a failed call, an unreadable resource, a
proposal that cannot be stored, an unexpected exception. Each becomes an `error` of that resource. Every valid proposal
SHALL be saved, also in a run that ends with errors. A resource skipped for having no title is a warning and SHALL NOT
fail the run. When one of a resource's two calls failed, the earlier proposals of that call's property (themes or
keywords) SHALL be kept and those of the other property replaced; when both failed, all earlier proposals are kept. A
successful call that cannot be stored (for example no own entity) SHALL be an `error`, never a silent drop.

#### Scenario: One resource fails
- **WHEN** the model call fails for one of three resources
- **THEN** the other two have their proposals saved, the report has an `error` row for the failed one, and the exit
  code is 1

#### Scenario: Skipped resource
- **WHEN** a resource has no title
- **THEN** the report has a `warning` row for it, nothing is stored for it, and the exit code is 0

#### Scenario: Only one call fails
- **WHEN** a resource has stored themes and keywords, and on a re-run the themes call fails but the keywords call
  succeeds
- **THEN** the stored themes are kept, the keywords are replaced, and the report has an `error` row for the themes call

#### Scenario: A resource cannot be stored
- **WHEN** storing the proposals of one resource raises an error
- **THEN** that resource has an `error` row, the other resources are stored, the report is written, and the exit code
  is 1

### Requirement: The report is always written
The step SHALL write `propose_report.xlsx` in the catalogue folder on every non-dry run, even with zero errors. Sheet
*Errors* SHALL have one row per problem (resource type and id, which call, severity `error` or `warning`, message,
prompt name and version, model, UTC time). Sheet *Summary* SHALL give the counts of resources per outcome and of
problems per severity, the call and token totals and the estimated total cost in USD. If any `error` exists the step
SHALL exit 1, after saving the proposals and writing the report, and a resource whose call failed SHALL always have an
`error` row. The report SHALL be written atomically (a failed write leaves no truncated or stale file as the report),
characters a workbook cannot hold SHALL be removed from text cells, and text cells SHALL never be interpreted as
formulas. If the report cannot be written, for whatever reason, the failures SHALL still be raised, naming the report
problem as well; the exit code is 1 and the proposals saved so far stay saved. Token figures cover the answered calls;
the cost is the run log total, which also includes failed calls that were billed.

#### Scenario: No problems
- **WHEN** every resource succeeds
- **THEN** the report exists with an empty Errors sheet and a Summary with the totals, and the exit code is 0

#### Scenario: Report cannot be written
- **WHEN** an error exists and the report file cannot be written (for example it is open in Excel)
- **THEN** the step still fails with the resource failures, and the message also says the report was not written

### Requirement: Logging
The step SHALL log at INFO one line per resource (calls made, items stored, estimated cost) and, at the end, a run
summary with the totals and the estimated cost. Warnings and errors SHALL be logged at WARNING and ERROR. The per-call
log of the LLM client is written for each non-dry run.

#### Scenario: Run summary
- **WHEN** a non-dry run ends
- **THEN** a summary line with the resource, call and item totals and the estimated cost is logged

#### Scenario: Progress on the console
- **WHEN** the pipeline runs
- **THEN** the application's own INFO lines are shown, and the INFO lines of third-party libraries (for example one
  line per HTTP request) are not

#### Scenario: Failure still shows the totals
- **WHEN** the step ends with errors
- **THEN** the proposals summary (counts, calls, estimated cost, warnings) is printed together with the one-line
  error message

### Requirement: Each stored proposal records its own usage
The *theme proposal* of a resource is all its proposed themes of one run, and its *keyword proposal* all its proposed
keywords. In this requirement *proposal* means one of these two. Every row stored for a proposal SHALL
carry that proposal's input tokens, cached input tokens, output tokens, estimated cost, latency and number of calls,
each summed over all the calls of that proposal, retries included. The two proposals of a resource SHALL be counted
separately. The figures are repeated on every row of the proposal, so a total counts each
`(resource_pk, property_uri)` once. Rows kept from an earlier run because the new call of their property failed
SHALL keep their original figures. The dry run, the run summary, the log lines and the report SHALL NOT change.

#### Scenario: Themes and keywords have their own figures
- **WHEN** the theme call and the keyword call of a resource report different tokens, cost and latency
- **THEN** every theme row carries the theme call's figures and every keyword row the keyword call's, with `calls` 1

#### Scenario: Retried proposal
- **WHEN** a proposal needs a second call because the first answer held nothing valid
- **THEN** its rows carry the sums of both calls and `calls` 2

#### Scenario: Failed call keeps the earlier figures
- **WHEN** a re-run's keyword call fails and its theme call succeeds
- **THEN** the earlier keyword rows keep their original figures and the theme rows carry the new run's figures

#### Scenario: Totals are unchanged
- **WHEN** a run ends
- **THEN** the summary's call, token and cost totals still cover both proposals of every resource
