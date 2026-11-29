## 1. Marker and version

- [ ] 1.1 Add the `llm` marker, exclude it by default and mark the live module with it; verify the default run collects no `llm` test and `-m llm` collects only the prompt regression
- [ ] 1.2 Add `version` to `propose_themes` and `propose_keywords`; verify with tests for the default, an explicit and an unknown version

## 2. Required themes

- [ ] 2.1 Add `required_themes` to the examples and its check; verify with tests for proposed, existing and missing
- [ ] 2.2 Add the road traffic case and `EDUC` for the cultural heritage register; verify the fixture test (9 cases)

## 3. Report and live wiring

- [ ] 3.1 Add `CaseOutcome`, `evaluate_example` and `write_report`; verify with a test of a passing, a failing and a raised case
- [ ] 3.2 Add the two pytest options and make the live module write the report and print its path; verify offline collection and a live run

## 4. Documentation and verification

- [ ] 4.1 Update `CLAUDE.md`, `README.md` and the marker name in ADR-0018; verify no text still runs the regression with `-m integration`
- [ ] 4.2 Run ruff, the unit suite, the propose dry run and the live runs (default, `--themes-version 1`, `--themes-version 99`) and read the report
