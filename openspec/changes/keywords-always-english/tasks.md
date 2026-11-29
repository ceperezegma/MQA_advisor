## 1. Prompt and schema

- [x] 1.1 Edit `prompts/propose_keywords/v1.md`: ask for English keywords (translate when needed), remove the `language` rules and the `$language` line; verify with the prompt tests (`uv run pytest tests/test_prompts.py`)
- [x] 1.2 Remove `language` from the keywords schema in `proposal_schemas.py` and the `UNKNOWN_LANGUAGE` sentinel in `prompts.py`; verify `tests/test_proposal_schemas.py` expects the exact new shape and rejects a `language` key
- [x] 1.3 Update `tests/test_llm.py` and the other tests that build a keywords answer with `language`; verify `uv run pytest` has no failure from them

## 2. Keyword proposal

- [x] 2.1 In `propose_keywords()` render the prompt without `language`, store `lang = "en"` (a module constant) and remove `lang_inferred` and its INFO log; verify with updated `tests/test_propose_keywords.py` scenarios (eng tag, `deu` title, `bg-t-en-t0-mtec`, untagged: all `en`, no "inferred" log)
- [x] 2.2 Drop `language` from the dry-run answer in `propose_step.py`; verify the dry-run test in `tests/` passes and a stored keyword row has `lang = 'en'`

## 3. Regression examples

- [x] 3.1 Replace the language check in `tests/prompt_regression.py` with a check that the stored language is `en` and that every keyword matches the example's Latin `keyword_pattern` (set it on the Bulgarian and untagged Spanish examples too); remove `expected_language` from the loader and `tests/fixtures/prompts/regression_examples.json`; verify `uv run pytest tests/test_prompt_regression.py`
- [x] 3.2 Run the live examples (`uv run pytest -m integration tests/test_prompt_regression_integration.py`, needs `ANTHROPIC_API_KEY`) and read the keywords of the Bulgarian and untagged examples in the run log: they are English

## 4. Docs and verification

- [x] 4.1 Update `CLAUDE.md` (`propose.py` note: keywords are English, stored `en`) and note in ADR-0018's follow-up that prompt v1 was edited in place; verify by reading the diff
- [x] 4.2 Run `uv run ruff check src/ tests/`, `uv run ruff format src/ tests/` and `uv run pytest`; verify all pass
- [x] 4.3 Run `uv run python -m mqa_advisor.pipeline 52north --steps propose` and verify resources 55 and 56 have English keywords with `lang = 'en'` in `proposed_property_value`

## 5. Review follow-ups

- [x] 5.1 Warn (and keep) when a returned keyword has a letter outside the English alphabet; verify with the new alphabet tests in `tests/test_propose_keywords.py`
- [x] 5.2 Tell the model not to repeat existing keywords as English translations in `propose_keywords/v1.md`; verify with the rendered-prompt test
- [x] 5.3 Document the strict Latin pattern trade-off in `tests/prompt_regression.py` and fix ADR-0019's warning list; verify by reading the diff
- [x] 5.4 Sync the delta specs into `openspec/specs/` so the main specs describe the new behaviour; verify the main specs no longer mention the inferred language
