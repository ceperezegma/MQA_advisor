## Context

See proposal.md for the motivation. Today `propose_keywords()` (`propose.py`) renders the keywords prompt with
`$language` (the working language's tag, or the sentinel `unknown`), the model returns `language`, and the stored
language is the title's tag or, for an untagged title, the model's code (flagged `lang_inferred`). `propose_step.py`
stores `result.lang` as the `lang` of each proposed keyword row. The working language still has one other job: it
picks the title and description sent to the model, for themes and keywords alike. Design section 3.1 of
`docs/design/theme-keyword-proposals.md` already describes the new rule.

## Goals / Non-Goals

**Goals:**
- Every stored proposed keyword has `lang = 'en'`, and the model is asked for English.
- Remove the language plumbing that is no longer needed (placeholder, sentinel, schema field, inferred flag and log).

**Non-Goals:**
- Changing how the title and description are chosen (`choose_language`), including the machine-translation case
  of dataset 55.
- Matching the keyword language to the original title; that is a later change.
- Mapping language tags (`eng` -> `en`) of existing data.

## Decisions

- **Edit `propose_keywords/v1` in place instead of adding v2.** Prompts are mutable during development (saved
  project feedback, 2026-11-17), so there is no v2 and no registry or schema-key change. ADR-0018 still says
  committed versions are immutable; this change follows the feedback and flags the disagreement. Alternative: a
  v2 with its own schema, which keeps v1 reproducible but adds a registry entry and a schema pair for no benefit
  while nothing depends on v1 output.
- **Drop `language` from the schema rather than keep it unused.** An unused required field costs output tokens and
  can only be wrong. Alternative: keep it and ignore it; rejected as dead code. The sentinel `UNKNOWN_LANGUAGE`
  goes with it.
- **The code sets `en`; the model is not trusted to report it.** The stored language is a constant of
  `propose.py` (`KEYWORD_LANGUAGE = "en"`), so it cannot drift from the prompt.
- **Remove `KeywordResult.lang_inferred`, keep `KeywordResult.lang`.** `propose_step.py` stores `result.lang`
  unchanged, so the step needs no change except its dry-run fake answer (no `language` key).
- **The working language is still computed.** `choose_language()` returns a `ModelText` whose `language` is now
  only used for the title/description choice; the keyword path stops reading it.
- **Regression examples**: the live check drops the language assertion. A language check on English output would
  need a detector (out of scope); the live run log shows the keywords of the non-English examples for a human to read.
  The fixture field `expected_language` is removed (it only existed for untagged titles).

- **A warning, not a rejection, for keywords outside the English alphabet** (added after review). Nothing else
  checks that the model obeyed the prompt, and the old model-reported language that made a mismatch visible is gone.
  The check is `isalpha() and not isascii()` per keyword: cheap, deterministic, no dependency. It warns (the
  report shows it) and keeps the keyword, because a proper name such as `Zürich` is a valid English keyword.
  Alternatives: drop such keywords (loses valid names), or a language detector (a new dependency, unreliable on
  short phrases; the same reason the earlier plan dropped lingua).
- **Existing keywords are not repeated as translations**: the existing-keywords line of the prompt says "in any
  language" and "not ... as a translation into English". Prompt wording only; the exact-text duplicate check is
  unchanged (a translation cannot be recognised in code without a model).

## Risks / Trade-offs

- [The model may ignore the English rule for a non-English title] -> the prompt says it in the system part; the
  alphabet warning flags Cyrillic and accented answers; the regression examples (Bulgarian, untagged Spanish) are run
  live before merging. A German or French answer in plain letters is not detected.
- [Proposals stored before this change keep their old language tags, and a resource whose new call fails keeps
  its old rows (a failed call never deletes earlier proposals)] -> the next successful `propose` run replaces them;
  checked on the local database, where only the `52north` rows from the new run exist.
- [Existing keywords in other languages are listed in the prompt and the model may avoid their English
  equivalents wrongly] -> accepted; the duplicate check stays exact (case-insensitive) as before.
- [Editing v1 in place makes older run logs refer to a prompt whose text changed] -> the sha256 recorded in each
  proposal row and log identifies the exact text that ran.
