# prompt-regression-examples Specification

## Purpose
Lets a maintainer check a prompt version against hand-picked real resources on the live model, with loose
deterministic checks, before the version becomes the active one.

## Requirements

### Requirement: Regression examples are committed fixtures
The repository SHALL contain 9 regression examples under `tests/fixtures/prompts/`. Each SHALL record its source
(catalogue and resource id), the title with its language tag (or none), the description (possibly empty), the
existing themes (vocabulary codes), the existing keywords, and the set of accepted new theme codes. An example MAY
list required theme codes (none by default); they SHALL be set only where the example's text leaves no doubt.
Together the examples SHALL include a standalone Data Service, a resource with an existing theme, a resource with
no description, a resource whose title has no language tag, a resource whose title is not in English, and a road
traffic resource with no existing theme that requires `TRAN`.

#### Scenario: Required cases are present
- **WHEN** the examples are loaded
- **THEN** there are 9, each accepted and required theme is a code of the vocabulary, the five required cases are each
  covered by at least one example, and the road traffic example requires `TRAN`

### Requirement: Live regression tests apply loose checks
For each example, an `llm` test SHALL run the tested theme prompt version and then the tested keyword prompt version
(with the proposed themes as context) on the live model and SHALL check: every theme code returned is in the
vocabulary; the number of new themes is between 1 and the theme cap minus the existing themes; the number of new
keywords is between 1 and the keyword cap minus the existing keywords; the keywords are stored with the language
`en`; every keyword matches the example's Latin-alphabet pattern (a keyword in Cyrillic or with accents fails it,
whatever the title's language); at least one new theme is in the example's accepted set; and every required theme of
the example is among the proposed or the existing themes. The checks SHALL NOT require an exact match, and they
SHALL NOT try to detect the language of the keywords beyond that alphabet check. A failure SHALL name the example
and the property that failed.

#### Scenario: A good answer passes
- **WHEN** the answer has valid codes, counts within the caps, the language `en`, Latin-alphabet keywords, one
  accepted theme and every required theme
- **THEN** every check passes

#### Scenario: Keywords in the title's language fail
- **WHEN** the example's title is Bulgarian and the keywords come back in Cyrillic
- **THEN** the failure message contains the example name and `English keywords`

#### Scenario: A failing check names example and property
- **WHEN** no proposed theme is in the accepted set of example `X`
- **THEN** the failure message contains `X` and `accepted themes`

#### Scenario: Required theme proposed or existing
- **WHEN** a required theme is among the proposed themes, or among the existing ones
- **THEN** the required themes check passes

#### Scenario: Missing required theme
- **WHEN** a required theme of example `X` is neither proposed nor existing
- **THEN** the failure message contains `X`, `required themes` and the missing codes

### Requirement: Integration tests are opt-in and skip without a key
The live tests SHALL be marked `llm` and not `integration`. The default run SHALL exclude both `llm` and
`integration` tests, and running the `llm` tests SHALL run only the prompt regression. They SHALL be skipped with a
reason naming `ANTHROPIC_API_KEY` when it is not set. Their calls SHALL be logged like any run, with the cost per
call.

#### Scenario: Missing key
- **WHEN** `uv run pytest -m llm` runs without `ANTHROPIC_API_KEY`
- **THEN** the regression tests are reported as skipped with a reason mentioning `ANTHROPIC_API_KEY`

#### Scenario: Default run
- **WHEN** `uv run pytest` runs
- **THEN** no `llm` or `integration` test is selected and no regression test calls the model

### Requirement: The tested prompt versions can be chosen
The live run SHALL accept `--themes-version N` and `--keywords-version M`. A prompt without its option SHALL be
tested in its active version. Testing a version SHALL NOT activate it. A version that cannot be used (it has no
prompt file or no output schema, its model has no price, or it cannot be rendered for an example) SHALL make the
live tests error with a prompt error before any model call; it SHALL NOT be recorded as a failed case, and no report
is written.

#### Scenario: Version chosen
- **WHEN** the live run is given `--themes-version 1`
- **THEN** the themes are proposed with version 1, the keywords with the active version, and the active versions are
  unchanged

#### Scenario: Unknown version
- **WHEN** the live run is given `--themes-version 99`
- **THEN** the tests error with a prompt error naming version 99

#### Scenario: Version that cannot be used
- **WHEN** a tested version has a prompt file but no output schema, or a model without a price
- **THEN** the tests error with a prompt error and no model call is made

### Requirement: Each live run writes a per-case report
Each live run SHALL write `logs/prompt_regression/{UTC timestamp}_themes-v{N}_keywords-v{M}.xlsx`, naming the tested
versions, also when cases fail or raise, and SHALL print its path. The sheet `Cases` SHALL have one row per case,
sorted by name: the name, the case, PASS or FAIL, the failed checks or the raised error, the proposed theme codes,
the proposed keywords, each prompt's version and sha256, and the number of calls. The values a case did not produce
(a raised case, a prompt not called) SHALL be empty. The sheet `Run` SHALL give each prompt's name, tested version,
sha256 and model, the total number of calls, the estimated cost in USD and the number of calls that could not be
priced. A text from the model or an error SHALL never be saved as a formula.

#### Scenario: Passing, failing and raised cases
- **WHEN** a run has a passing case, a case that fails a check and a case that raises
- **THEN** the report has three rows sorted by name with their PASS or FAIL, the failing one with its failed checks
  and the raised one with the error, and the `Run` sheet names both prompts, their versions, sha256, model, total
  calls and cost
