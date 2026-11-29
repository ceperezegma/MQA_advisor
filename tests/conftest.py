"""Options of the live prompt regression (``uv run pytest -m llm``)."""

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    for name in ("themes", "keywords"):
        parser.addoption(
            f"--{name}-version",
            type=int,
            default=None,
            help=f"propose_{name} version the llm tests run (default: the active one)",
        )
