## ADDED Requirements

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
