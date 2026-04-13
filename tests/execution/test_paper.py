from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.agents.state import TradeDecision
from src.config import settings
from src.execution.paper import PaperBroker
from src.journal.sqlite_store import count_rows

FIXTURES = Path(__file__).with_name("fixtures")


def _load_buy_decision() -> TradeDecision:
    return TradeDecision.model_validate(json.loads((FIXTURES / "trade_decision_buy.json").read_text()))


def test_paper_round_trip_reproduces_expected_cash_and_pnl(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    broker = PaperBroker(start_cash=100_000.0)

    buy = _load_buy_decision()
    buy_fill = broker.place(buy)
    broker.mark_to_market("RELIANCE", 2855.0)
    sell = buy.model_copy(update={"action": "SELL", "entry_price": 2862.0, "debate_id": "debate-sell-1"})
    sell_fill = broker.place(sell)

    snapshot = broker.snapshot()
    buy_cost = (buy_fill.quantity * buy_fill.price) + buy_fill.brokerage + buy_fill.fees
    sell_credit = (sell_fill.quantity * sell_fill.price) - sell_fill.brokerage - sell_fill.fees
    expected_cash = round(100_000.0 - buy_cost + sell_credit, 6)

    assert count_rows("trades") == 2
    assert snapshot.cash == expected_cash
    assert snapshot.current_equity == expected_cash
    assert snapshot.open_positions_count() == 0
    assert snapshot.realized_pnl_day == round(expected_cash - snapshot.start_of_day_equity, 6)
    assert buy_fill.price > buy.entry_price
    assert sell_fill.price < sell.entry_price


def test_paper_tracks_concurrent_positions_and_recovers_from_sqlite(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    broker = PaperBroker(start_cash=150_000.0)

    buy = _load_buy_decision()
    broker.place(buy)
    second = buy.model_copy(
        update={
            "symbol": "INFY",
            "entry_price": 1450.0,
            "stop_loss": 1430.0,
            "target": 1485.0,
            "debate_id": "debate-infy-1",
        }
    )
    broker.place(second)

    snapshot_before = broker.snapshot()
    recovered = PaperBroker(start_cash=1.0)
    snapshot_after = recovered.snapshot()

    assert snapshot_before.cash == snapshot_after.cash
    assert snapshot_after.open_positions_count() == 2
    assert {position.symbol for position in snapshot_after.positions} == {"RELIANCE", "INFY"}
