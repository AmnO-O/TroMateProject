"""Pytest plugin that records coverage separately for each unit-testing agent."""

from __future__ import annotations

import pytest
from coverage import Coverage

from tests.unit.agents import AGENTS

AGENT_OF = {name: agent.name for agent in AGENTS for name in agent.tests}
_current = ""


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """Label the lines that run from here on; lines run on import carry no label."""

    global _current
    agent = AGENT_OF[item.path.name]
    if agent != _current:
        Coverage.current().switch_context(agent)
        _current = agent
