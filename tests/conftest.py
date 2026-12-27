"""Shared pytest fixtures.

Replaces production Gemini LLMClient in app.agent.orchestrator with the test-only
FakeLLMClient by default so unit/API tests run deterministically offline. Tests
marked `@pytest.mark.real_llm_class` exercise the real Gemini LLMClient class.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from tests.fake_llm import FakeLLMClient


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "real_llm_class: bypass FakeLLMClient patch to test real app.agent.llm.LLMClient"
    )


@pytest.fixture(autouse=True)
def _patch_orchestrator_llm(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("real_llm_class"):
        return
    import app.agent.orchestrator as orch_mod

    monkeypatch.setattr(orch_mod, "LLMClient", FakeLLMClient)
