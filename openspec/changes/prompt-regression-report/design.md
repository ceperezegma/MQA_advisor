## Context

`tests/prompt_regression.py` holds the examples and checks; the live module runs them once in a module fixture and
asserts one pytest test per case. `load_prompt` already loads any version and `PromptInfo` already records version
and sha256. See proposal.md for motivation.

## Goals / Non-Goals

**Goals:** test any prompt version without activating it; keep a record per case; check themes that must appear.

**Non-Goals:** temporal checks; comparing two reports; a version option on the `propose` step.

## Decisions

- **A `version` argument on `propose_themes` / `propose_keywords`**, `None` meaning active. Alternative: patch the
  `ACTIVE` registry in the test; rejected, it is hidden global state.
- **The report logic lives in `tests/prompt_regression.py`**: `evaluate_example()` runs one case, applies the
  checks and returns a frozen `CaseOutcome` (also for a raised error), and `write_report()` saves the workbook.
  Both are unit-tested offline; the live module only wires them. It is test tooling, so nothing goes in `src/`.
- **A `PromptError` is not a case failure.** A version that cannot be used is a setup error. `check_versions()`
  finds it before the first paid call: it renders both tested versions for every example with the `propose` step's
  `DryRunClient`, then checks the output schemas and the model prices. The error propagates, so every test errors
  with it and no report is written; `evaluate_example` re-raises one too. Every other exception is
  recorded as the case's result. A raised case has no themes, keywords, prompt data or calls in its row; the `Run`
  sheet's total calls comes from the run log, so it still counts them.
- **The `Run` sheet takes sha256 and model from the results.** If no case reached a prompt, they stay empty; the
  version is always the one asked for.
- **Workbook cells are cleaned** like the `propose` report: no illegal characters, and text is never a formula,
  because keywords and error messages come from the model.
- **The pytest options live in `tests/conftest.py`**; the live module resolves a missing one to the active version,
  so the file name and the report always name concrete versions.
- **Required themes** are judged from the case's text only. `TRAN` for the road traffic case, and `EDUC`
  ("Education, culture and sport") for the cultural heritage register. The other cases have no single theme that
  is unambiguous, or only one the resource already has (which would always pass).
- **The road traffic case** is a real record, `gb-road-traffic-counts` of `data-gov-uk`, with the start of its
  description about the data as plain text (the list of links left out). Its existing themes and keywords are left empty on purpose.

## Risks / Trade-offs

- [A required theme makes a live case stricter, so it can fail on a reasonable model answer] -> it is set only
  where the text leaves no doubt; a failure is reported, the expectation is not loosened to pass.
- [A raised case loses what the theme call returned] -> the full calls are in the run log under `logs/propose/`.
