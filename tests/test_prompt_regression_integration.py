"""Live prompt regression on the hand-picked examples (issues #24 and #38, ADR-0018).

Run with ``uv run pytest -m llm`` (needs ``ANTHROPIC_API_KEY`` in the environment or ``.env``).
``--themes-version N`` and ``--keywords-version M`` test a version without activating it. It calls the model, so
it costs a little; the calls are logged to ``logs/propose/`` like any run, and each run writes a per-case report
to ``logs/prompt_regression/``. Run it before a new prompt version becomes the active one.
"""

import os
from datetime import UTC, datetime

import pytest
from dotenv import load_dotenv

from mqa_advisor.llm import AnthropicBackend, LLMClient, RunLog, load_api_key
from mqa_advisor.propose import KEYWORDS_PROMPT, THEMES_PROMPT
from mqa_advisor.vocabulary import load_vocabulary
from tests.prompt_regression import (
    check_versions,
    chosen_versions,
    evaluate_example,
    load_examples,
    report_path,
    write_report,
)

load_dotenv()
EXAMPLES = load_examples()

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(
        not os.environ.get("ANTHROPIC_API_KEY", "").strip(),
        reason="ANTHROPIC_API_KEY is not set (put it in .env to run the live prompt regression)",
    ),
]


def _show(request: pytest.FixtureRequest, line: str) -> None:
    # pytest captures a fixture's output: print with the capture off, so the line shows when every case passes.
    capture = request.config.pluginmanager.getplugin("capturemanager")
    with capture.global_and_fixture_disabled():
        print(f"\n{line}")


@pytest.fixture(scope="module")
def outcomes(request):
    """Every example run once on the live model, then the report of the run."""
    versions = chosen_versions(
        request.config.getoption("--themes-version"),
        request.config.getoption("--keywords-version"),
    )
    vocabulary = load_vocabulary()
    check_versions(EXAMPLES, vocabulary, versions)
    with AnthropicBackend(load_api_key()) as backend:
        with RunLog("prompt-regression") as run_log:
            client = LLMClient(backend, run_log)
            results = {
                e.name: evaluate_example(
                    e,
                    client,
                    vocabulary,
                    versions[THEMES_PROMPT],
                    versions[KEYWORDS_PROMPT],
                )
                for e in EXAMPLES
            }
            path = report_path(
                datetime.now(UTC), versions[THEMES_PROMPT], versions[KEYWORDS_PROMPT]
            )
            write_report(results.values(), versions, run_log, path)
            # Shown at once: closing the run log raises if the log could not be written.
            _show(request, f"prompt regression report: {path.resolve()}")
    _show(
        request,
        f"prompt regression log: {run_log.path}\n"
        f"prompt regression: {run_log.calls} calls, estimated cost USD {run_log.total_cost_usd:.6f}",
    )
    return results


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda e: e.name)
def test_example(example, outcomes):
    outcome = outcomes[example.name]
    assert outcome.passed, "\n".join(outcome.failures)
