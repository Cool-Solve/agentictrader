from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.agents.state import TradeDecision
from src.config import settings
from src.journal.sqlite_store import insert_system_event, upsert_service_heartbeat

if TYPE_CHECKING:
    from src.execution import Fill


class TelegramNotifier:
    def __init__(self, *, token: str | None = None, chat_id: str | None = None, bot: Any = None) -> None:
        self.token = token if token is not None else settings.TELEGRAM_BOT_TOKEN
        self.chat_id = chat_id if chat_id is not None else settings.TELEGRAM_CHAT_ID
        self._bot = bot

    def configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def _bot_instance(self):
        if self._bot is not None:
            return self._bot
        if not self.configured():
            return None
        from telegram import Bot

        self._bot = Bot(token=self.token)
        return self._bot

    async def send_message(self, text: str) -> bool:
        bot = self._bot_instance()
        if bot is None:
            upsert_service_heartbeat(
                {
                    "service": "telegram_bot",
                    "status": "stopped",
                    "payload": {
                        "fresh_for_seconds": 180,
                        "configured": False,
                    },
                }
            )
            return False
        try:
            await bot.send_message(chat_id=self.chat_id, text=text)
        except Exception as error:
            insert_system_event(
                {
                    "source": "telegram",
                    "event_type": "error",
                    "level": "error",
                    "payload": {"message": str(error), "configured": True},
                }
            )
            upsert_service_heartbeat(
                {
                    "service": "telegram_bot",
                    "status": "degraded",
                    "payload": {
                        "fresh_for_seconds": 180,
                        "configured": True,
                        "error": str(error),
                    },
                }
            )
            return False
        upsert_service_heartbeat(
            {
                "service": "telegram_bot",
                "status": "ok",
                "payload": {
                    "fresh_for_seconds": 180,
                    "configured": True,
                    "last_message_length": len(text),
                },
            }
        )
        return True

    def format_fill(self, fill: "Fill", decision: TradeDecision) -> str:
        icon = {
            "BUY": "[BUY]",
            "SELL": "[SELL]",
            "SHORT": "[SHORT]",
            "COVER": "[COVER]",
        }[fill.side]
        return (
            f"{icon} {fill.symbol} {fill.quantity} @ Rs {fill.price:.2f}\n"
            f"Mode: {fill.mode}\n"
            f"Stop: Rs {decision.stop_loss:.2f} | Target: Rs {decision.target:.2f}\n"
            f"Confidence: {decision.confidence:.2f}\n"
            f"Debate: {decision.debate_id}"
        )

    async def post_fill(self, fill: "Fill", decision: TradeDecision) -> bool:
        return await self.send_message(self.format_fill(fill, decision))

    async def post_alert(self, text: str) -> bool:
        return await self.send_message(f"ALERT\n{text}")
