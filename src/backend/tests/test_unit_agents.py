"""Every test file and app module belongs to exactly one unit-testing agent."""

from __future__ import annotations

import re
from collections import Counter

import pytest

from tests.unit.agents import AGENTS, BACKEND_DIR, BROWSER_TESTS


def test_every_test_file_has_one_agent() -> None:
    owned = Counter(name for agent in AGENTS for name in agent.tests) + Counter(BROWSER_TESTS)
    assert owned == Counter(path.name for path in (BACKEND_DIR / "tests").glob("test_*.py"))


def test_every_module_has_one_agent() -> None:
    owned = Counter(name for agent in AGENTS for name in agent.module_files())
    modules = {
        path.relative_to(BACKEND_DIR).as_posix()
        for path in (BACKEND_DIR / "app").rglob("*.py")
        if path.name != "__init__.py"
    }
    assert modules - owned.keys() == set()
    assert [name for name, count in owned.items() if count > 1] == []


@pytest.mark.parametrize("agent", AGENTS, ids=lambda agent: agent.name)
def test_agent_names_existing_files_and_examples(agent) -> None:
    for pattern in agent.modules:
        assert list((BACKEND_DIR / "app").glob(pattern)), pattern
    sources = [(BACKEND_DIR / "tests" / name).read_text(encoding="utf-8") for name in agent.tests]
    defined = set(re.findall(r"^(?:async )?def (test_\w+)", "\n".join(sources), re.MULTILINE))
    assert set(agent.examples().values()) <= defined
