"""Tests for the keyword proposal of one resource: reading, validation, theme context, language, retries.

No network: the model is a ``FakeBackend`` and the run log is disabled. The database test loads a small record
written here with the real loader, so the stored shape is the real one.
"""

import json
import logging
import re

import pytest

from mqa_advisor.catalogue_db import connect, load_catalogue
from mqa_advisor.llm import (
    BackendResponse,
    FakeBackend,
    LLMCallError,
    LLMClient,
    RunLog,
)
from mqa_advisor.prompts import ACTIVE, PromptError, active_version
from mqa_advisor.propose import (
    KEYWORDS_PROMPT,
    OWN_DATASET_PREFIX,
    Issue,
    ResourceText,
    ThemeResult,
    propose_keywords,
    read_resource,
    validate_keywords,
)
from mqa_advisor.vocabulary import load_vocabulary

THEME = "http://publications.europa.eu/resource/authority/data-theme/"
OWN = OWN_DATASET_PREFIX + "dataset/d1"
CONTEXT = {
    "dct": "http://purl.org/dc/terms/",
    "dcat": "http://www.w3.org/ns/dcat#",
}


def uri(code: str) -> str:
    return THEME + code


@pytest.fixture(scope="module")
def vocabulary():
    return load_vocabulary()


def resource(
    *,
    titles=(("eng", "Air quality"),),
    descriptions=(("eng", "Hourly NO2 values"),),
    keywords=(),
    entity_id=OWN,
    problem=None,
) -> ResourceText:
    return ResourceText(
        1,
        "d1",
        "dataset",
        entity_id,
        problem,
        tuple(titles),
        tuple(descriptions),
        (),
        tuple(keywords),
    )


def kw(*values: str, lang="eng"):
    return tuple((lang, v) for v in values)


def themes(existing=(), proposed=(), status="ok") -> ThemeResult:
    return ThemeResult(
        "d1",
        status,
        tuple(uri(c) for c in proposed),
        tuple(uri(c) for c in existing),
        None,
        1,
        (),
    )


def answer(*keywords: str) -> BackendResponse:
    return BackendResponse(
        output={"keywords": list(keywords)},
        raw_response="[]",
        input_tokens=100,
        cached_tokens=0,
        output_tokens=10,
    )


def run(item, vocabulary, *script, theme_result=None):
    backend = FakeBackend(list(script))
    with RunLog("cat", enabled=False) as run_log:
        result = propose_keywords(
            item, LLMClient(backend, run_log), theme_result, vocabulary
        )
    return result, backend


def asked_for(backend, call=0) -> int:
    return int(re.search(r"up to (\d+)", backend.requests[call].user).group(1))


# --- reading -----------------------------------------------------------------------------------


@pytest.fixture
def loaded(tmp_path):
    """A database with one Dataset record: its own entity and a related dataset, each with keywords."""
    related = "https://example.org/other.html"
    folder = tmp_path / "data" / "PROD" / "cat"
    folder.mkdir(parents=True)
    graph = [
        {
            "@id": OWN,
            "@type": "dcat:Dataset",
            "dct:title": {"@value": "Air quality", "@language": "eng"},
            "dcat:keyword": [
                {"@value": "air", "@language": "eng"},
                {"@value": "luft", "@language": "deu"},
            ],
        },
        {
            "@id": related,
            "@type": "dcat:Dataset",
            "dct:title": {"@value": "Other", "@language": "eng"},
            "dcat:keyword": {"@value": "other keyword", "@language": "eng"},
        },
    ]
    (folder / "dataset_d1.jsonld").write_text(
        json.dumps({"@context": CONTEXT, "@graph": graph}), encoding="utf-8"
    )
    conn = connect(tmp_path / "mqa.sqlite")
    load_catalogue("PROD", "cat", conn=conn, data_dir=folder.parents[1])
    yield conn, conn.execute("SELECT resource_pk FROM resource").fetchone()[0]
    conn.close()


def test_read_keywords_of_the_own_entity_in_any_language(loaded):
    conn, pk = loaded
    assert sorted(read_resource(conn, pk).keywords) == [
        ("deu", "luft"),
        ("eng", "air"),
    ]


def test_non_literal_keyword_is_ignored_with_a_warning(loaded, caplog):
    conn, pk = loaded
    conn.execute("UPDATE property_value SET value_kind = 'uri' WHERE value = 'luft'")
    with caplog.at_level(logging.WARNING):
        text = read_resource(conn, pk)
    assert text.keywords == (("eng", "air"),)
    assert "kind uri ignored" in caplog.text


def test_proposing_writes_nothing_to_the_database(loaded):
    conn, pk = loaded
    text = read_resource(conn, pk)
    changes = conn.total_changes
    rows = conn.execute("SELECT COUNT(*) FROM property_value").fetchone()
    result, _ = run(text, load_vocabulary(), answer("Noise"))
    assert result.status == "ok"
    assert conn.total_changes == changes
    assert conn.execute("SELECT COUNT(*) FROM property_value").fetchone() == rows


# --- validation --------------------------------------------------------------------------------


def test_validate_valid_keywords_keep_their_case():
    assert validate_keywords(["Air quality", "NO2"], [], 10) == (
        ("Air quality", "NO2"),
        (),
    )


def test_validate_trims_and_drops_empty_and_duplicates():
    kept, warnings = validate_keywords(
        [" air QUALITY ", "", "  ", "Noise", "noise", "NOISE "], ["Air quality"], 10
    )
    assert (kept, warnings) == (("Noise",), ())


def test_validate_cuts_at_the_remaining_count():
    kept, warnings = validate_keywords(["a", "b", "c"], [], 2)
    assert kept == ("a", "b")
    assert len(warnings) == 1 and "1 dropped" in warnings[0]


# --- the call ----------------------------------------------------------------------------------


def test_valid_answer_and_prompt_content(vocabulary):
    item = resource(keywords=kw("Air quality", "Pollution"))
    result, backend = run(item, vocabulary, answer("Noise", "NO2"))
    assert result.status == "ok"
    assert result.keywords == ("Noise", "NO2")
    assert (result.calls, result.issues, result.existing_count) == (1, (), 2)
    assert result.prompt.name == "propose_keywords"
    request = backend.requests[0]
    assert "Air quality" in request.user and "Hourly NO2 values" in request.user
    assert "Language to write" not in request.user
    assert asked_for(backend) == 8
    assert "Pollution" in request.user  # existing keywords are listed


def test_duplicates_blanks_and_whitespace_are_dropped(vocabulary):
    item = resource(keywords=kw("Air quality"))
    result, _ = run(
        item, vocabulary, answer(" air quality ", "", "Noise", " NOISE", "  ")
    )
    assert result.keywords == ("Noise",)


def test_over_the_cap_is_cut_with_a_warning(vocabulary, caplog):
    item = resource(keywords=kw(*[f"k{i}" for i in range(8)]))
    with caplog.at_level(logging.WARNING):
        result, backend = run(item, vocabulary, answer("a", "b", "c"))
    assert asked_for(backend) == 2
    assert result.keywords == ("a", "b")
    assert [i.severity for i in result.issues] == ["warning"]
    assert "cut" in caplog.text


def test_all_duplicates_are_retried_then_succeed(vocabulary):
    item = resource(keywords=kw("Air quality"))
    result, backend = run(item, vocabulary, answer("air quality"), answer("Noise"))
    assert (result.status, result.calls, result.keywords) == ("ok", 2, ("Noise",))
    assert len(backend.requests) == 2


def test_retries_exhausted_is_an_error(vocabulary, caplog):
    item = resource(keywords=kw("Air quality"))
    with caplog.at_level(logging.ERROR):
        result, backend = run(item, vocabulary, *[answer("AIR quality")] * 4)
    assert (result.status, result.calls, result.keywords) == ("error", 4, ())
    assert len(backend.requests) == 4
    assert result.issues[-1] == Issue("error", "d1", result.issues[-1].message)
    assert "d1" in caplog.text


def test_call_failure_is_an_error_without_retry(vocabulary):
    result, backend = run(resource(), vocabulary, LLMCallError("boom"))
    assert (result.status, result.calls, result.keywords) == ("error", 1, ())
    assert result.issues[-1].severity == "error"
    assert len(backend.requests) == 1


# --- the cap and the skips ---------------------------------------------------------------------


def test_ten_keywords_make_no_call(vocabulary):
    item = resource(keywords=kw(*[f"k{i}" for i in range(10)]))
    result, backend = run(item, vocabulary)
    assert (result.status, result.calls, result.issues) == ("skipped", 0, ())
    assert backend.requests == []


def test_keywords_in_another_language_count_toward_the_cap(vocabulary):
    item = resource(
        keywords=kw(*[f"k{i}" for i in range(6)]) + kw("a", "b", "c", "d", lang="fra")
    )
    result, backend = run(item, vocabulary)
    assert result.status == "skipped" and backend.requests == []


def test_no_title_is_skipped_with_a_warning(vocabulary):
    result, backend = run(resource(titles=()), vocabulary)
    assert result.status == "skipped" and backend.requests == []
    assert [i.severity for i in result.issues] == ["warning"]


def test_no_own_entity_is_skipped_with_a_warning(vocabulary):
    item = resource(entity_id=None, problem="no dataset entity")
    result, backend = run(item, vocabulary)
    assert result.status == "skipped" and backend.requests == []
    assert "no dataset entity" in result.issues[0].message


# --- theme context -----------------------------------------------------------------------------


def test_effective_themes_are_in_the_prompt(vocabulary):
    context = themes(existing=["ENVI"], proposed=["AGRI"])
    _, backend = run(resource(), vocabulary, answer("Noise"), theme_result=context)
    labels = {e.code: e.label for e in vocabulary.entries}
    line = re.search(r"Themes: (.*)", backend.requests[0].user).group(1)
    assert line == f"{labels['ENVI']}, {labels['AGRI']}"


@pytest.mark.parametrize(
    "theme_result",
    [None, themes(status="error"), themes(status="skipped")],
    ids=["no-result", "theme-call-failed", "no-themes"],
)
def test_no_theme_context(vocabulary, theme_result):
    result, backend = run(
        resource(), vocabulary, answer("Noise"), theme_result=theme_result
    )
    assert result.status == "ok"
    assert "Themes: none" in backend.requests[0].user


def test_failed_theme_call_gives_no_theme_context_even_with_existing_themes(
    vocabulary,
):
    context = themes(existing=["ENVI"], status="error")
    _, backend = run(resource(), vocabulary, answer("Noise"), theme_result=context)
    assert "Themes: none" in backend.requests[0].user


def test_theme_uri_outside_the_vocabulary_is_skipped(vocabulary):
    context = ThemeResult("d1", "ok", ("http://example.org/x",), (), None, 1, ())
    result, backend = run(resource(), vocabulary, answer("Noise"), theme_result=context)
    assert result.status == "ok"
    assert "Themes: none" in backend.requests[0].user


# --- language ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "titles",
    [
        (("eng", "Air quality"),),
        (("deu", "Luftqualität"),),
        (("bg-t-en-t0-mtec", "Качество на въздуха"),),
        ((None, "Calidad del aire"),),
    ],
    ids=["english tag", "other language", "machine-translated tag", "untagged"],
)
def test_the_language_is_always_english(vocabulary, titles, caplog):
    with caplog.at_level(logging.INFO):
        result, backend = run(resource(titles=titles), vocabulary, answer("Noise"))
    assert result.status == "ok" and result.lang == "en"
    assert "Language to write" not in backend.requests[0].user
    assert "inferred" not in caplog.text


@pytest.mark.parametrize("words", [("данни", "Noise"), ("Qualité", "Noise")])
def test_keywords_outside_the_english_alphabet_warn_but_are_kept(vocabulary, words):
    result, _ = run(resource(), vocabulary, answer(*words))
    assert (result.status, result.keywords, result.lang) == ("ok", words, "en")
    [issue] = result.issues
    assert issue.severity == "warning" and words[0] in issue.message
    assert "Noise" not in issue.message  # only the suspect keyword is named


def test_plain_english_keywords_raise_no_alphabet_warning(vocabulary):
    result, _ = run(resource(), vocabulary, answer("Air quality", "NO2 - hourly (EU)"))
    assert result.issues == ()


def test_the_prompt_says_existing_keywords_in_any_language_are_not_repeated(vocabulary):
    _, backend = run(
        resource(keywords=kw("Wasserqualität")), vocabulary, answer("Noise")
    )
    user = " ".join(backend.requests[0].user.split())  # the sentence wraps in the file
    assert "Wasserqualität" in user and "as a translation into English" in user


def test_a_result_without_keywords_has_no_language(vocabulary):
    skipped, _ = run(resource(keywords=kw(*[f"k{i}" for i in range(10)])), vocabulary)
    failed, _ = run(resource(), vocabulary, LLMCallError("boom"))
    exhausted, _ = run(
        resource(keywords=kw("Noise")), vocabulary, *[answer("noise")] * 4
    )
    assert [(r.status, r.lang) for r in (skipped, failed, exhausted)] == [
        ("skipped", None),
        ("error", None),
        ("error", None),
    ]


def test_prompt_cap_mismatch_raises_before_any_call(vocabulary, monkeypatch):
    from mqa_advisor import propose

    monkeypatch.setattr(propose, "KEYWORD_CAP", 7)
    backend = FakeBackend([])
    with RunLog("cat", enabled=False) as run_log:
        with pytest.raises(PromptError):
            propose_keywords(resource(), LLMClient(backend, run_log), None, vocabulary)
    assert backend.requests == []


# --- review additions --------------------------------------------------------------------------


def test_blank_existing_keywords_do_not_count_and_are_reported(vocabulary):
    item = resource(keywords=kw(*[f"k{i}" for i in range(9)], "  ", ""))
    result, backend = run(item, vocabulary, answer("Noise"))
    assert result.status == "ok" and result.existing_count == 9
    assert asked_for(backend) == 1
    assert [i.severity for i in result.issues] == ["warning"]


def test_ten_real_keywords_and_blanks_make_no_call(vocabulary):
    item = resource(keywords=kw(*[f"k{i}" for i in range(10)], " "))
    result, backend = run(item, vocabulary)
    assert result.status == "skipped" and backend.requests == []


def test_non_english_title_is_the_working_language(vocabulary):
    item = resource(
        titles=(("fra", "Qualité de l'air"), ("deu", "Luftqualität")),
        descriptions=(("fra", "Valeurs horaires"),),
    )
    result, backend = run(item, vocabulary, answer("bruit"))
    user = backend.requests[0].user
    assert "Luftqualität" in user and "Qualité" not in user  # alphabetically first tag
    assert result.lang == "en"  # the keywords are English whatever the title's language


def test_success_on_the_fourth_call(vocabulary):
    item = resource(keywords=kw("Air quality"))
    script = [answer("air quality")] * 3 + [answer("Noise")]
    result, backend = run(item, vocabulary, *script)
    assert (result.status, result.calls) == ("ok", 4)
    assert len(backend.requests) == 4


def test_prompt_provenance_is_present_only_when_a_call_was_made(vocabulary):
    skipped, _ = run(resource(titles=()), vocabulary)
    assert skipped.prompt is None
    ok, _ = run(resource(), vocabulary, answer("Noise"))
    failed, _ = run(resource(), vocabulary, LLMCallError("boom"))
    exhausted, _ = run(
        resource(keywords=kw("Noise")), vocabulary, *[answer("noise")] * 4
    )
    for result in (ok, failed, exhausted):
        assert result.prompt.version >= 1 and result.prompt.sha256
        assert result.prompt.model


def test_exhausted_retries_log_at_error_level(vocabulary, caplog):
    with caplog.at_level(logging.DEBUG):
        run(resource(keywords=kw("Noise")), vocabulary, *[answer("noise")] * 4)
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "d1" in errors[0].getMessage()


def test_ten_keywords_log_no_warning(vocabulary, caplog):
    with caplog.at_level(logging.WARNING):
        run(resource(keywords=kw(*[f"k{i}" for i in range(10)])), vocabulary)
    assert caplog.records == []


# --- the prompt version ------------------------------------------------------------------------


def run_version(version, backend, vocabulary):
    with RunLog("cat", enabled=False) as run_log:
        return propose_keywords(
            resource(), LLMClient(backend, run_log), None, vocabulary, version
        )


def test_without_a_version_the_active_one_is_called(vocabulary):
    result, _ = run(resource(), vocabulary, answer("Noise"))
    assert result.prompt.version == active_version(KEYWORDS_PROMPT)


def test_an_explicit_version_is_called_without_activating_it(vocabulary, monkeypatch):
    # The active version has no file: only the version asked for can load.
    monkeypatch.setitem(ACTIVE, KEYWORDS_PROMPT, 99)
    result = run_version(1, FakeBackend([answer("Noise")]), vocabulary)
    assert (result.status, result.prompt.version) == ("ok", 1)
    assert result.prompt.sha256
    assert ACTIVE[KEYWORDS_PROMPT] == 99
    with pytest.raises(PromptError, match="version 99"):
        run(resource(), vocabulary)


@pytest.mark.parametrize("version", [99, 0])  # 0 must not fall back to the active one
def test_an_unknown_version_raises_before_any_call(vocabulary, version):
    backend = FakeBackend([answer("Noise")])
    with pytest.raises(PromptError, match=f"version {version}"):
        run_version(version, backend, vocabulary)
    assert backend.requests == []
