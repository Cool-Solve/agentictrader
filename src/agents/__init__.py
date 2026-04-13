from .state import (
    AnalystCase,
    DebateInput,
    DebateState,
    DebateTurn,
    FiiDiiSnapshot,
    GlobalCue,
    GlobalCues,
    ResearchSummary,
    RiskVerdict,
    TradeDecision,
)


def build_graph(*args, **kwargs):
    from .graph import build_graph as _build_graph

    return _build_graph(*args, **kwargs)


def build_live_input(*args, **kwargs):
    from .graph import build_live_input as _build_live_input

    return _build_live_input(*args, **kwargs)


def run_debate(*args, **kwargs):
    from .graph import run_debate as _run_debate

    return _run_debate(*args, **kwargs)

__all__ = [
    "AnalystCase",
    "DebateInput",
    "DebateState",
    "DebateTurn",
    "FiiDiiSnapshot",
    "GlobalCue",
    "GlobalCues",
    "ResearchSummary",
    "RiskVerdict",
    "TradeDecision",
    "build_graph",
    "build_live_input",
    "run_debate",
]
