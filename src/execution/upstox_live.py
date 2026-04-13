from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from src.agents.state import TradeDecision
from src.config import settings
from src.data.upstox_auth import resolve_live_access_token
from src.data.upstox_client import Position, UpstoxAuthError, UpstoxClient, UpstoxError

from . import ExecutionPosition, Fill, PortfolioSnapshot

LIVE_ORDER_BASE_URL = "https://api-hft.upstox.com"
SANDBOX_ORDER_BASE_URL = "https://api-sandbox.upstox.com"


class UpstoxBroker:
    def __init__(
        self,
        *,
        sandbox: bool = False,
        http_client: httpx.Client | None = None,
        time_provider: Any = None,
    ) -> None:
        self.sandbox = sandbox
        self._time_provider = time_provider or (lambda: datetime.now(UTC))
        self._owns_http_client = http_client is None
        self._http_client = http_client or httpx.Client(timeout=20.0)
        self._positions: dict[str, ExecutionPosition] = {}
        self._start_of_day_equity = 0.0
        self._cash = 0.0
        self._halt_new_entries = False
        self._halted_reason: str | None = None
        self._last_snapshot: PortfolioSnapshot | None = None

        if not sandbox and (not settings.LIVE or not settings.CANARY):
            raise RuntimeError("LIVE disabled. Set LIVE=true and CANARY=true before creating the live broker.")

    @property
    def mode(self) -> str:
        return "sandbox" if self.sandbox else "live"

    def close(self) -> None:
        if self._owns_http_client:
            self._http_client.close()

    def set_halt_new_entries(self, halted: bool, reason: str | None = None) -> None:
        self._halt_new_entries = halted
        self._halted_reason = reason

    def _access_token(self) -> str:
        token = settings.UPSTOX_SANDBOX_ACCESS_TOKEN if self.sandbox else resolve_live_access_token()
        if not token:
            variable = "UPSTOX_SANDBOX_ACCESS_TOKEN" if self.sandbox else "UPSTOX_ACCESS_TOKEN"
            raise UpstoxAuthError(f"{variable} is not configured.")
        return token

    def _base_url(self) -> str:
        return SANDBOX_ORDER_BASE_URL if self.sandbox else LIVE_ORDER_BASE_URL

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Api-Version": "2.0",
            "Authorization": f"Bearer {self._access_token()}",
        }

    def _instrument_token(self, symbol: str) -> str:
        client = UpstoxClient(access_token=None if not self.sandbox else "")
        try:
            return client.resolve_instrument_token(symbol)
        finally:
            client.close()

    def _payload(self, decision: TradeDecision) -> dict[str, Any]:
        return {
            "quantity": int(decision.quantity),
            "product": "D",
            "validity": "DAY",
            "price": float(decision.entry_price if decision.action in {"BUY", "SELL"} else 0.0),
            "instrument_token": self._instrument_token(decision.symbol),
            "order_type": "LIMIT" if decision.action in {"BUY", "SELL"} else "MARKET",
            "transaction_type": "BUY" if decision.action in {"BUY", "COVER"} else "SELL",
            "disclosed_quantity": 0,
            "trigger_price": 0.0,
            "is_amo": False,
        }

    def _raise_for_error(self, response: httpx.Response) -> None:
        if response.status_code in {401, 403}:
            raise UpstoxAuthError(response.text)
        response.raise_for_status()
        payload = response.json()
        if payload.get("status") == "error":
            errors = payload.get("errors", [])
            message = errors[0].get("message") if errors else payload.get("message", response.text)
            raise UpstoxError(str(message))

    def place(self, decision: TradeDecision) -> Fill:
        if decision.action == "HOLD" or decision.quantity <= 0:
            raise RuntimeError("UpstoxBroker.place only accepts executable TradeDecision values.")

        auth_reloaded = False
        while True:
            try:
                response = self._http_client.post(
                    f"{self._base_url()}/v2/order/place",
                    headers=self._headers(),
                    json=self._payload(decision),
                )
                self._raise_for_error(response)
                payload = response.json()
                break
            except UpstoxAuthError:
                if self.sandbox or auth_reloaded:
                    raise
                auth_reloaded = True
        data = payload.get("data", {}) if isinstance(payload, dict) else {}

        fill = Fill(
            symbol=decision.symbol.upper(),
            side=decision.action,
            quantity=decision.quantity,
            price=decision.entry_price,
            brokerage=20.0,
            fees=0.0,
            timestamp=self._time_provider(),
            mode="sandbox" if self.sandbox else "live",
            debate_id=decision.debate_id,
            order_id=str(data.get("order_id") or data.get("orderId") or ""),
            status="accepted",
            payload={"response": payload},
        )

        if self.sandbox:
            side = "LONG" if decision.action in {"BUY", "SELL"} else "SHORT"
            self._positions[decision.symbol.upper()] = ExecutionPosition(
                symbol=decision.symbol.upper(),
                side=side,
                quantity=decision.quantity,
                average_price=decision.entry_price,
                last_price=decision.entry_price,
                stop_loss=decision.stop_loss,
                target=decision.target,
                debate_id=decision.debate_id,
            )
        return fill

    def _convert_position(self, position: Position) -> ExecutionPosition:
        quantity = abs(int(position.quantity))
        side = "LONG" if position.quantity >= 0 else "SHORT"
        reference_price = position.last_price or position.average_price or 0.0
        return ExecutionPosition(
            symbol=position.symbol.upper(),
            side=side,
            quantity=max(1, quantity),
            average_price=float(position.average_price or reference_price or 0.0),
            last_price=float(reference_price or 0.0),
            realized_pnl=float(position.pnl or 0.0),
            unrealized_pnl=float(position.pnl or 0.0),
        )

    def snapshot(self) -> PortfolioSnapshot:
        if self.sandbox:
            positions = list(self._positions.values())
            current_equity = round(self._cash + sum(position.market_value() for position in positions), 6)
            snapshot = PortfolioSnapshot(
                cash=self._cash,
                positions=positions,
                current_equity=current_equity,
                start_of_day_equity=self._start_of_day_equity,
                halt_new_entries=self._halt_new_entries,
                halted_reason=self._halted_reason,
            )
            self._last_snapshot = snapshot
            return snapshot

        client = UpstoxClient()
        try:
            funds = client.get_funds()
            positions = [self._convert_position(position) for position in client.get_positions()]
        finally:
            client.close()

        current_equity = round(
            funds.available_cash + sum(position.market_value() for position in positions),
            6,
        )
        start_equity = float(funds.opening_balance if funds.opening_balance is not None else current_equity)
        snapshot = PortfolioSnapshot(
            cash=round(funds.available_cash, 6),
            positions=positions,
            current_equity=current_equity,
            start_of_day_equity=round(start_equity, 6),
            halt_new_entries=self._halt_new_entries,
            halted_reason=self._halted_reason,
        )
        self._start_of_day_equity = snapshot.start_of_day_equity
        self._cash = snapshot.cash
        self._last_snapshot = snapshot
        return snapshot

    def mark_to_market(self, symbol: str, last_price: float) -> PortfolioSnapshot:
        symbol_key = symbol.upper()
        if symbol_key in self._positions:
            position = self._positions[symbol_key]
            position.last_price = float(last_price)
            position.updated_at = self._time_provider()
        return self.snapshot()

    def flatten_all(self, reason: str = "flatten_all") -> list[Fill]:
        fills: list[Fill] = []
        for position in list(self.snapshot().positions):
            decision = TradeDecision(
                action="SELL" if position.side == "LONG" else "COVER",
                symbol=position.symbol,
                quantity=position.quantity,
                entry_price=position.last_price or position.average_price,
                stop_loss=position.stop_loss or 0.0,
                target=position.target or 0.0,
                confidence=1.0,
                reasoning=reason,
                dissenting_view="system flatten",
                debate_id=position.debate_id or "system",
            )
            fills.append(self.place(decision))
        return fills
