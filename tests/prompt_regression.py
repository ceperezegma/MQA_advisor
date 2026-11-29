"""The prompt regression examples and their loose checks (issue #24, ADR-0018).

``load_examples()`` reads ``tests/fixtures/prompts/regression_examples.json``. ``run_example()`` runs the
theme and keyword prompts (the active versions unless others are asked for) on one example through any
``LLMClient`` and ``check_example()`` returns the failures, each naming the example and the property. The checks
never ask for an exact match: they only say whether an answer is usable. ``evaluate_example()`` turns one
example into a ``CaseOutcome`` and ``write_report()`` saves the outcomes of a run as a workbook (issue #38).
"""

import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.worksheet.worksheet import Worksheet

from mqa_advisor.llm import PRICES, LLMClient, RunLog
from mqa_advisor.prompts import PromptError, active_version
from mqa_advisor.proposal_schemas import schema_keys
from mqa_advisor.propose import (
    KEYWORD_CAP,
    KEYWORD_LANGUAGE,
    KEYWORDS_PROMPT,
    THEME_CAP,
    THEMES_PROMPT,
    KeywordResult,
    PromptInfo,
    ResourceText,
    ThemeResult,
    propose_keywords,
    propose_themes,
)
from mqa_advisor.propose_step import DryRunClient
from mqa_advisor.vocabulary import Vocabulary

logger = logging.getLogger(__name__)

EXAMPLES_PATH = (
    Path(__file__).parent / "fixtures" / "prompts" / "regression_examples.json"
)
THEME_URI_PREFIX = "http://publications.europa.eu/resource/authority/data-theme/"
REPORT_DIR = Path("logs") / "prompt_regression"
CASE_HEADER = (
    "name",
    "case",
    "result",
    "failures",
    "proposed themes",
    "proposed keywords",
    "themes prompt version",
    "themes prompt sha256",
    "keywords prompt version",
    "keywords prompt sha256",
    "calls",
)


@dataclass(frozen=True)
class Example:
    name: str
    case: str
    resource_type: str
    title: str
    title_language: str | None  # the title's tag; None = untagged
    description: str  # "" = no description
    existing_themes: tuple[str, ...]  # vocabulary codes
    existing_keywords: tuple[str, ...]
    accepted_themes: frozenset[str]  # vocabulary codes, at least one must be proposed
    # Optional regex every new keyword must fully match (the script or alphabet of the language).
    keyword_pattern: str | None
    # Vocabulary codes that must each be among the proposed or existing themes.
    required_themes: frozenset[str] = frozenset()

    def resource(self) -> ResourceText:
        """The example as the resource the proposal functions read from the database."""
        tag = self.title_language
        return ResourceText(
            resource_pk=0,
            resource_id=self.name,
            resource_type=self.resource_type,
            entity_id=self.name,
            problem=None,
            titles=((tag, self.title),),
            descriptions=((tag, self.description),) if self.description else (),
            theme_uris=tuple(THEME_URI_PREFIX + c for c in self.existing_themes),
            keywords=tuple((None, k) for k in self.existing_keywords),
        )


def load_examples(path: Path = EXAMPLES_PATH) -> list[Example]:
    examples = [
        Example(
            name=o["name"],
            case=o["case"],
            resource_type=o["resource_type"],
            title=o["title"],
            title_language=o["title_language"],
            description=o["description"],
            existing_themes=tuple(o["existing_themes"]),
            existing_keywords=tuple(o["existing_keywords"]),
            accepted_themes=frozenset(o["accepted_themes"]),
            keyword_pattern=o.get("keyword_pattern"),
            required_themes=frozenset(o.get("required_themes", ())),
        )
        for o in json.loads(path.read_text(encoding="utf-8"))
    ]
    names = [e.name for e in examples]
    if len(set(names)) != len(names):
        raise ValueError(f"duplicate example names in {path}")
    return examples


def run_example(
    example: Example,
    client: LLMClient,
    vocabulary: Vocabulary,
    themes_version: int | None = None,
    keywords_version: int | None = None,
) -> tuple[ThemeResult, KeywordResult]:
    """Run the theme prompt, then the keyword prompt with the proposed themes as context.

    A version of None is the active one.
    """
    resource = example.resource()
    themes = propose_themes(resource, client, vocabulary, themes_version)
    keywords = propose_keywords(resource, client, themes, vocabulary, keywords_version)
    return themes, keywords


def _codes(uris: Iterable[str]) -> list[str]:
    return [uri.removeprefix(THEME_URI_PREFIX) for uri in uris]


def check_example(
    example: Example,
    themes: ThemeResult,
    keywords: KeywordResult,
    vocabulary: Vocabulary,
) -> list[str]:
    """The failed checks, each ``"{example}: {property}: {detail}"``; empty when all pass."""
    failures: list[str] = []

    def fail(prop: str, detail: str) -> None:
        failures.append(f"{example.name}: {prop}: {detail}")

    if themes.status != "ok":
        fail("themes", f"status {themes.status}: {[i.message for i in themes.issues]}")
    else:
        known = set(vocabulary.uris_by_code.values())
        if unknown := [t for t in themes.themes if t not in known]:
            fail("theme codes in the vocabulary", f"not in it: {unknown}")
        limit = THEME_CAP - len(themes.existing_themes)
        if not 1 <= len(themes.themes) <= limit:
            fail("number of new themes", f"{len(themes.themes)}, expected 1..{limit}")
        accepted = {THEME_URI_PREFIX + c for c in example.accepted_themes}
        if not accepted & set(themes.themes):
            fail(
                "accepted themes",
                f"none of {sorted(example.accepted_themes)} in {_codes(themes.themes)}",
            )
        present = set(_codes(themes.themes + themes.existing_themes))
        if missing := sorted(example.required_themes - present):
            fail("required themes", f"missing {missing}")

    if keywords.status != "ok":
        fail(
            "keywords",
            f"status {keywords.status}: {[i.message for i in keywords.issues]}",
        )
        return failures
    limit = KEYWORD_CAP - keywords.existing_count
    if not 1 <= len(keywords.keywords) <= limit:
        fail("number of new keywords", f"{len(keywords.keywords)}, expected 1..{limit}")
    if keywords.lang != KEYWORD_LANGUAGE:
        fail("keyword language", f"{keywords.lang!r}, expected {KEYWORD_LANGUAGE!r}")
    # The keywords are English whatever the title's language. The pattern (the plain English alphabet) is the
    # only check on the text itself: it catches Cyrillic or accented words, not an English-looking wrong
    # language. It is strict on purpose: it must reject accented Spanish words. A proper name with an accent
    # (Zürich) in an English keyword would fail it, so an example with one needs its own wider pattern.
    if example.keyword_pattern and (
        bad := [
            k for k in keywords.keywords if not re.fullmatch(example.keyword_pattern, k)
        ]
    ):
        fail("English keywords", f"no {example.keyword_pattern}: {bad}")
    return failures


# --- the tested versions -----------------------------------------------------------------------


def chosen_versions(
    themes_version: int | None, keywords_version: int | None
) -> dict[str, int]:
    """The version of each prompt a run tests; None means the active one."""
    asked = {THEMES_PROMPT: themes_version, KEYWORDS_PROMPT: keywords_version}
    return {
        name: active_version(name) if version is None else version
        for name, version in asked.items()
    }


def check_versions(
    examples: Iterable[Example], vocabulary: Vocabulary, versions: Mapping[str, int]
) -> None:
    """Raise ``PromptError`` before any paid call when a tested version cannot be used on every example.

    Left to the live run, a bad keywords version would show only after a paid theme call, and a version without
    an output schema or a price would look like failed cases.
    """
    models: set[str] = set()
    stand_in = DryRunClient(
        vocabulary
    )  # loads and renders every prompt, calls no model
    for example in examples:
        results = run_example(
            example,
            stand_in,
            vocabulary,
            versions[THEMES_PROMPT],
            versions[KEYWORDS_PROMPT],
        )
        models.update(r.prompt.model for r in results if r.prompt)
    for name, version in versions.items():
        if (name, version) not in schema_keys():
            raise PromptError(f"prompt {name!r} version {version} has no output schema")
    if unpriced := sorted(models - set(PRICES)):
        raise PromptError(f"model(s) {unpriced} are not in the price table")


# --- the outcomes and the report ---------------------------------------------------------------


@dataclass(frozen=True)
class CaseOutcome:
    """What one example gave in a run. A raised case has only its name, case and failure."""

    name: str
    case: str
    failures: tuple[str, ...]  # failed checks, or the raised error; empty = PASS
    themes: tuple[str, ...] = ()  # proposed theme codes
    keywords: tuple[str, ...] = ()  # proposed keywords
    themes_prompt: PromptInfo | None = None  # None: no theme call was made
    keywords_prompt: PromptInfo | None = None
    calls: int | None = None  # None: the case raised, so its calls are unknown

    @property
    def passed(self) -> bool:
        return not self.failures


def evaluate_example(
    example: Example,
    client: LLMClient,
    vocabulary: Vocabulary,
    themes_version: int | None = None,
    keywords_version: int | None = None,
) -> CaseOutcome:
    """Run and check one example. An error becomes its failure, so it cannot hide the other examples.

    ``PromptError`` is raised, not recorded: a prompt that cannot be loaded breaks the whole run.
    """
    try:
        themes, keywords = run_example(
            example, client, vocabulary, themes_version, keywords_version
        )
        failures = check_example(example, themes, keywords, vocabulary)
    except PromptError:
        raise
    except Exception as error:
        logger.exception("example %s: the run raised", example.name)
        return CaseOutcome(
            example.name, example.case, (f"{example.name}: the run raised {error!r}",)
        )
    return CaseOutcome(
        name=example.name,
        case=example.case,
        failures=tuple(failures),
        themes=tuple(_codes(themes.themes)),
        keywords=keywords.keywords,
        themes_prompt=themes.prompt,
        keywords_prompt=keywords.prompt,
        calls=themes.calls + keywords.calls,
    )


def report_path(
    moment: datetime,
    themes_version: int,
    keywords_version: int,
    report_dir: Path = REPORT_DIR,
) -> Path:
    """``{report_dir}/{UTC timestamp}_themes-v{N}_keywords-v{M}.xlsx``."""
    stamp = f"{moment.astimezone(UTC):%Y%m%dT%H%M%SZ}"
    return report_dir / (
        f"{stamp}_themes-v{themes_version}_keywords-v{keywords_version}.xlsx"
    )


def write_report(
    outcomes: Iterable[CaseOutcome],
    versions: Mapping[str, int],
    run_log: RunLog,
    path: Path,
) -> None:
    """Save the ``Cases`` and ``Run`` sheets. ``versions`` maps each prompt name to the version tested."""
    outcomes = sorted(outcomes, key=lambda o: o.name)
    workbook = openpyxl.Workbook()
    cases = workbook.active
    cases.title = "Cases"
    _append(cases, CASE_HEADER)
    for o in outcomes:
        _append(
            cases,
            (
                o.name,
                o.case,
                "PASS" if o.passed else "FAIL",
                "\n".join(o.failures),
                ", ".join(o.themes),
                # One per line: a keyword may itself contain a comma.
                "\n".join(o.keywords),
                *_version_and_hash(o.themes_prompt),
                *_version_and_hash(o.keywords_prompt),
                o.calls,
            ),
        )

    run = workbook.create_sheet("Run")
    _append(run, ("prompt", "version", "sha256", "model"))
    used = {
        info.name: info
        for o in outcomes
        for info in (o.themes_prompt, o.keywords_prompt)
        if info
    }
    for name in (THEMES_PROMPT, KEYWORDS_PROMPT):
        info = used.get(name)  # None when no case reports a call of this prompt
        _append(
            run,
            (
                name,
                versions[name],
                info.sha256 if info else None,
                info.model if info else None,
            ),
        )
    _append(run, ("total calls", run_log.calls))
    _append(run, ("estimated cost USD", round(run_log.total_cost_usd, 6)))
    # The cost leaves these out, so it is a lower bound when there are any.
    _append(run, ("unpriced calls", run_log.unpriced_calls))

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


def _version_and_hash(info: PromptInfo | None) -> tuple[int | None, str | None]:
    return (info.version, info.sha256) if info else (None, None)


def _append(sheet: Worksheet, values: Iterable[object]) -> None:
    """Append a row; model and error text is cleaned and never becomes a formula (as in ``propose_step``)."""
    sheet.append(
        [ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in values]
    )
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"
