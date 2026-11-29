"""Offline tests of the prompt regression examples and their checks (a fake backend, no network)."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import openpyxl
import pytest

from mqa_advisor import proposal_schemas
from mqa_advisor.llm import (
    BackendResponse,
    FakeBackend,
    LLMCallError,
    LLMClient,
    RunLog,
)
from mqa_advisor.prompts import ACTIVE, PromptError
from mqa_advisor.propose import KEYWORD_CAP, KEYWORDS_PROMPT, THEMES_PROMPT
from mqa_advisor.vocabulary import load_vocabulary
from tests import prompt_regression
from tests import test_prompt_regression_integration as live
from tests.prompt_regression import (
    CASE_HEADER,
    THEME_URI_PREFIX,
    CaseOutcome,
    check_example,
    check_versions,
    chosen_versions,
    evaluate_example,
    load_examples,
    report_path,
    run_example,
    write_report,
)


@pytest.fixture(scope="module")
def vocabulary():
    return load_vocabulary()


@pytest.fixture(scope="module")
def examples():
    return {e.name: e for e in load_examples()}


def reply(output) -> BackendResponse:
    return BackendResponse(
        output=output,
        raw_response="[]",
        input_tokens=10,
        cached_tokens=0,
        output_tokens=5,
    )


def run(example, vocabulary, themes, keywords):
    backend = FakeBackend([reply({"themes": themes}), reply({"keywords": keywords})])
    with RunLog("cat", enabled=False) as run_log:
        result = run_example(example, LLMClient(backend, run_log), vocabulary)
    return result, backend


def test_there_are_nine_examples_covering_the_required_cases(examples, vocabulary):
    assert len(examples) == 9
    items = list(examples.values())
    assert any(e.resource_type == "dataservice" for e in items)
    assert any(e.existing_themes for e in items)
    assert any(not e.description for e in items)
    assert any(e.title_language is None for e in items)
    assert any(e.title_language not in (None, "en", "eng") for e in items)
    for e in items:
        assert e.accepted_themes <= set(vocabulary.uris_by_code), e.name
        assert e.required_themes <= set(vocabulary.uris_by_code), e.name
        assert (
            e.existing_themes
            and set(e.existing_themes) <= set(vocabulary.uris_by_code)
            or not e.existing_themes
        )


def test_a_good_answer_passes_every_check(examples, vocabulary):
    example = examples["lt-dataset-mineral-resources-no-description"]
    code = sorted(example.accepted_themes)[0]
    (themes, keywords), _ = run(example, vocabulary, [code], ["minerals", "geology"])
    assert check_example(example, themes, keywords, vocabulary) == []


def test_no_accepted_theme_names_the_example_and_property(examples, vocabulary):
    example = examples["lt-dataset-mineral-resources-no-description"]
    other = next(
        c
        for c in vocabulary.uris_by_code
        if c not in example.accepted_themes
        and c not in example.existing_themes
        and not c.startswith("OP_")
    )
    (themes, keywords), _ = run(example, vocabulary, [other], ["minerals"])
    [failure] = check_example(example, themes, keywords, vocabulary)
    assert example.name in failure and "accepted themes" in failure


def test_unknown_codes_leave_no_theme_and_fail(examples, vocabulary):
    example = examples["lt-dataset-mineral-resources-no-description"]
    backend = FakeBackend(
        [reply({"themes": ["XXXX"]})] * 4 + [reply({"keywords": ["a"]})]
    )
    with RunLog("cat", enabled=False) as run_log:
        themes, keywords = run_example(example, LLMClient(backend, run_log), vocabulary)
    failures = check_example(example, themes, keywords, vocabulary)
    assert any("themes: status error" in f for f in failures)


@pytest.mark.parametrize(
    "name", ["lt-dataservice-bg-title", "es-dataset-untagged-title"]
)
def test_english_keywords_pass_for_a_non_english_title(examples, vocabulary, name):
    example = examples[name]
    code = sorted(example.accepted_themes)[0]
    (themes, keywords), _ = run(example, vocabulary, [code], ["open data", "parking"])
    assert keywords.lang == "en"
    assert check_example(example, themes, keywords, vocabulary) == []


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("lt-dataservice-bg-title", ["данни", "услуга"]),
        ("es-dataset-untagged-title", ["aparcamientos públicos"]),
    ],
)
def test_keywords_in_the_title_language_fail(examples, vocabulary, name, words):
    example = examples[name]
    code = sorted(example.accepted_themes)[0]
    (themes, keywords), _ = run(example, vocabulary, [code], words)
    [failure] = check_example(example, themes, keywords, vocabulary)
    assert example.name in failure and "English keywords" in failure


def test_a_keyword_language_other_than_en_fails(examples, vocabulary):
    example = examples["lt-dataset-mineral-resources-no-description"]
    code = sorted(example.accepted_themes)[0]
    (themes, keywords), _ = run(example, vocabulary, [code], ["minerals"])
    wrong = replace(keywords, lang="lt")
    [failure] = check_example(example, themes, wrong, vocabulary)
    assert example.name in failure and "keyword language" in failure


def test_count_above_the_cap_fails(examples, vocabulary):
    # An example with 5 existing keywords leaves room for 5: a fake answer cannot exceed it after validation,
    # so check the check directly with a result built by hand.
    example = examples["lt-dataset-medicinal-products"]
    code = sorted(example.accepted_themes)[0]
    (themes, keywords), _ = run(example, vocabulary, [code], ["a", "b"])
    too_many = replace(keywords, keywords=tuple("abcdefghijk"))
    [failure] = check_example(example, themes, too_many, vocabulary)
    assert (
        "number of new keywords" in failure
        and f"1..{KEYWORD_CAP - len(example.existing_keywords)}" in failure
    )


def test_every_example_has_a_latin_keyword_pattern(examples):
    # The pattern is the only text check on the English keywords (issue #35), so no example may lack it.
    assert all(e.keyword_pattern for e in examples.values())


def test_the_example_resource_builds_the_prompt_input(examples):
    resource = examples["lt-dataset-mineral-resources-no-description"].resource()
    assert resource.descriptions == ()
    assert resource.theme_uris == (THEME_URI_PREFIX + "REGI",)


def test_diacritics_fail_the_latin_check_of_the_keywords(examples, vocabulary):
    example = examples["lt-dataservice-meteorology"]
    code = sorted(example.accepted_themes)[0]
    (themes, keywords), _ = run(example, vocabulary, [code], ["žemės ūkis"])
    [failure] = check_example(example, themes, keywords, vocabulary)
    assert example.name in failure and "English keywords" in failure


# --- required themes ---------------------------------------------------------------------------


def test_the_road_traffic_case_requires_transport(examples):
    example = examples["gb-dataset-road-traffic-counts"]
    assert example.existing_themes == ()
    assert example.required_themes == {"TRAN"}


@pytest.mark.parametrize(
    "required",
    [
        {"ENVI"},  # proposed
        {"REGI"},  # existing
        {"ENVI", "REGI"},  # one of each
    ],
)
def test_a_required_theme_proposed_or_existing_passes(examples, vocabulary, required):
    example = replace(
        examples["lt-dataset-mineral-resources-no-description"],
        required_themes=frozenset(required),
    )
    (themes, keywords), _ = run(example, vocabulary, ["ENVI"], ["minerals"])
    assert check_example(example, themes, keywords, vocabulary) == []


def test_missing_required_themes_name_the_example_and_the_codes(examples, vocabulary):
    example = replace(
        examples["lt-dataset-mineral-resources-no-description"],
        required_themes=frozenset({"TRAN", "AGRI", "ENVI"}),
    )
    (themes, keywords), _ = run(example, vocabulary, ["ENVI"], ["minerals"])
    assert check_example(example, themes, keywords, vocabulary) == [
        f"{example.name}: required themes: missing ['AGRI', 'TRAN']"
    ]


# --- versions, outcomes and the report ---------------------------------------------------------


@pytest.mark.parametrize(
    ("themes_version", "keywords_version", "prompt"),
    [(99, None, THEMES_PROMPT), (None, 99, KEYWORDS_PROMPT)],
)
def test_a_version_reaches_its_prompt_and_its_error_is_not_a_case_failure(
    examples, vocabulary, themes_version, keywords_version, prompt
):
    backend = FakeBackend([reply({"themes": ["TRAN"]})])
    with RunLog("cat", enabled=False) as run_log:
        with pytest.raises(PromptError, match=f"'{prompt}' version 99"):
            evaluate_example(
                examples["gb-dataset-road-traffic-counts"],
                LLMClient(backend, run_log),
                vocabulary,
                themes_version,
                keywords_version,
            )


def test_the_report_name_has_the_utc_time_and_the_versions(tmp_path):
    moment = datetime(2026, 11, 29, 20, 5, 9, tzinfo=timezone(timedelta(hours=1)))
    assert report_path(moment, 2, 3, tmp_path) == (
        tmp_path / "20261129T190509Z_themes-v2_keywords-v3.xlsx"
    )


def test_the_report_has_a_row_per_case_and_the_run(examples, vocabulary, tmp_path):
    passing = examples["gb-dataset-road-traffic-counts"]
    failing = examples["lt-dataset-mineral-resources-no-description"]
    raising = examples["es-dataset-untagged-title"]
    backend = FakeBackend(
        [
            reply({"themes": ["TRAN"]}),
            reply({"keywords": ["traffic", "roads, counts"]}),
            reply({"themes": ["AGRI"]}),
            reply({"keywords": ["=1+1"]}),
            RuntimeError("boom \x00"),
        ]
    )
    path = tmp_path / "new folder" / "report.xlsx"
    with RunLog("cat", enabled=False) as run_log:
        client = LLMClient(backend, run_log)
        # Not in name order, to see the report sort them.
        outcomes = [
            evaluate_example(e, client, vocabulary) for e in (passing, failing, raising)
        ]
        write_report(outcomes, {THEMES_PROMPT: 1, KEYWORDS_PROMPT: 1}, run_log, path)

    workbook = openpyxl.load_workbook(path)
    assert workbook.sheetnames == ["Cases", "Run"]
    header, *rows = workbook["Cases"].iter_rows(values_only=True)
    assert header == CASE_HEADER
    cases = [dict(zip(header, row, strict=True)) for row in rows]
    assert [(c["name"], c["result"]) for c in cases] == [
        (raising.name, "FAIL"),
        (passing.name, "PASS"),
        (failing.name, "FAIL"),
    ]
    error, ok, failed = cases
    assert "RuntimeError" in error["failures"] and "boom" in error["failures"]
    assert [error[k] for k in CASE_HEADER[4:]] == [None] * 7
    assert ok["case"] == passing.case
    assert not ok["failures"]
    assert ok["proposed themes"] == "TRAN"
    assert ok["proposed keywords"] == "traffic\nroads, counts"
    keyword_column = CASE_HEADER.index("proposed keywords") + 1
    cell = workbook["Cases"].cell(row=4, column=keyword_column)
    assert (cell.value, cell.data_type) == ("=1+1", "s")  # not a formula
    assert (ok["themes prompt version"], ok["keywords prompt version"]) == (1, 1)
    assert ok["calls"] == 2
    assert "accepted themes" in failed["failures"]
    assert failed["proposed themes"] == "AGRI"

    run_rows = list(workbook["Run"].iter_rows(values_only=True))
    assert run_rows[0] == ("prompt", "version", "sha256", "model")
    themes_row, keywords_row = run_rows[1:3]
    assert themes_row == (
        THEMES_PROMPT,
        1,
        ok["themes prompt sha256"],
        "claude-haiku-5-5",
    )
    assert keywords_row == (
        KEYWORDS_PROMPT,
        1,
        ok["keywords prompt sha256"],
        "claude-haiku-5-5",
    )
    assert len(themes_row[2]) == 64 and themes_row[2] != keywords_row[2]
    totals = {row[0]: row[1] for row in run_rows[3:]}
    assert totals["total calls"] == run_log.calls == 5
    assert totals["estimated cost USD"] == round(run_log.total_cost_usd, 6) > 0
    assert totals["unpriced calls"] == 0


def test_illegal_characters_are_removed_from_the_report(tmp_path):
    outcome = CaseOutcome("a", "case", ("a: the run raised: bad \x00 text",))
    path = tmp_path / "report.xlsx"
    with RunLog("cat", enabled=False) as run_log:
        write_report([outcome], {THEMES_PROMPT: 2, KEYWORDS_PROMPT: 3}, run_log, path)
    workbook = openpyxl.load_workbook(path)
    assert workbook["Cases"]["D2"].value == "a: the run raised: bad  text"
    # No case reached a prompt: the versions asked for are still named.
    assert list(workbook["Run"].iter_rows(values_only=True))[1:3] == [
        (THEMES_PROMPT, 2, None, None),
        (KEYWORDS_PROMPT, 3, None, None),
    ]


def test_a_failed_call_is_a_failed_case_that_keeps_what_it_has(examples, vocabulary):
    backend = FakeBackend([reply({"themes": ["TRAN"]}), LLMCallError("API down")])
    with RunLog("cat", enabled=False) as run_log:
        outcome = evaluate_example(
            examples["gb-dataset-road-traffic-counts"],
            LLMClient(backend, run_log),
            vocabulary,
        )
    [failure] = outcome.failures
    assert "keywords: status error" in failure and "API down" in failure
    assert (outcome.themes, outcome.keywords, outcome.calls) == (("TRAN",), (), 2)
    assert outcome.keywords_prompt.name == KEYWORDS_PROMPT


def test_only_the_cultural_heritage_and_road_traffic_cases_require_themes(examples):
    assert {n: e.required_themes for n, e in examples.items() if e.required_themes} == {
        "lt-dataservice-cultural-heritage": {"EDUC"},
        "gb-dataset-road-traffic-counts": {"TRAN"},
    }


# --- the tested versions and the marker ---------------------------------------------------------


@pytest.mark.parametrize(
    ("asked", "expected"),
    [((None, None), (7, 8)), ((2, None), (2, 8)), ((None, 3), (7, 3))],
)
def test_an_option_not_given_is_the_active_version(monkeypatch, asked, expected):
    monkeypatch.setitem(ACTIVE, THEMES_PROMPT, 7)
    monkeypatch.setitem(ACTIVE, KEYWORDS_PROMPT, 8)
    assert chosen_versions(*asked) == dict(
        zip((THEMES_PROMPT, KEYWORDS_PROMPT), expected, strict=True)
    )


def test_usable_versions_pass_the_check(examples, vocabulary):
    check_versions(examples.values(), vocabulary, chosen_versions(1, 1))


@pytest.mark.parametrize("prompt", [THEMES_PROMPT, KEYWORDS_PROMPT])
def test_a_version_without_a_file_fails_the_check(examples, vocabulary, prompt):
    versions = chosen_versions(None, None) | {prompt: 99}
    with pytest.raises(PromptError, match=f"'{prompt}' version 99 not found"):
        check_versions(examples.values(), vocabulary, versions)


def test_a_version_without_an_output_schema_fails_the_check(
    examples, vocabulary, monkeypatch
):
    monkeypatch.delitem(proposal_schemas._BUILDERS, (KEYWORDS_PROMPT, 1))
    with pytest.raises(PromptError, match="version 1 has no output schema"):
        check_versions(examples.values(), vocabulary, chosen_versions(1, 1))


def test_an_unpriced_model_fails_the_check(examples, vocabulary, monkeypatch):
    monkeypatch.setattr(prompt_regression, "PRICES", {})
    with pytest.raises(PromptError, match="not in the price table"):
        check_versions(examples.values(), vocabulary, chosen_versions(1, 1))


def test_the_default_run_excludes_the_paid_tests(pytestconfig):
    # Without this a plain "pytest" would call the paid model whenever .env holds a key.
    assert "not integration and not llm" in pytestconfig.getini("addopts")
    assert "llm" in [m.name for m in live.pytestmark]
