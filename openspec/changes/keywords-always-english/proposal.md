## Why

Proposed keywords follow the working language of the resource's title. Dataset 55 of `52north` got Bulgarian
keywords stored as `bg-t-en-t0-mtec` (a machine translation was picked over the untagged English original) and
dataset 56 got Spanish ones. The keywords must be English for now; matching the original title's language is a
later change (GitHub issue #35).

## What Changes

- Every proposed keyword is written in English and stored with the language `en`, whatever the language of the
  title. The model translates when the title and description are not English.
- The working language (title and description choice) is unchanged. It still decides which text is sent, for
  themes and keywords. Existing keywords of any language still count toward the cap of 10.
- The keywords prompt no longer takes a language and no longer returns one. `propose_keywords/v1` is edited in
  place (prompts are mutable during development; ADR-0018 still says committed versions are immutable).
- The keywords output schema loses the `language` field. **BREAKING** for callers of the schema: an answer with a
  `language` key is rejected.
- The result of a keyword proposal no longer says whether the language was inferred, and the "language inferred by
  the model" INFO log is removed.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `keyword-proposal`: the language of the keywords is always `en`; the result has no "inferred" flag.
- `prompt-versioning`: the keywords schema has no `language`; the keywords prompt has no language placeholder or
  sentinel.
- `prompt-regression-examples`: the live checks expect English keywords, not keywords in the title's language.

## Impact

- Code: `src/mqa_advisor/propose.py` (`propose_keywords`, `KeywordResult`), `proposal_schemas.py`, `prompts.py`
  (the `unknown` sentinel), `propose_step.py` (dry-run answer), `prompts/propose_keywords/v1.md`.
- Tests: `tests/test_propose_keywords.py`, `tests/prompt_regression.py`, `tests/test_prompt_regression.py`,
  `tests/test_prompt*.py` for the schema and prompt wording, and the regression fixture
  `tests/fixtures/prompts/regression_examples.json` (`expected_language`).
- Docs: design section 3.1 (already updated), `CLAUDE.md`.
- No new dependency and no database schema change. Existing proposed keyword rows are replaced by the next
  `propose` run.
