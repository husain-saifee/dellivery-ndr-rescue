"""G1 evaluation harness package for Dellivery NDR Rescue."""

from __future__ import annotations

from typing import Any

__all__ = [
    "EvalCaseResult",
    "EvalSummary",
    "InMemoryEvalTMS",
    "format_markdown_report",
    "run_evaluation",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from eval import run_eval

        return getattr(run_eval, name)
    raise AttributeError(f"module 'eval' has no attribute {name!r}")
