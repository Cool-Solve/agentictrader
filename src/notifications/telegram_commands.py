from __future__ import annotations

from contextlib import closing
from typing import Any

from src.config import settings
from src.dashboard.queries import (
    connect,
    load_health_text,
    load_last_debate_text,
    load_monitors_text,
    load_positions_markdown,
    load_status_text,
)
from src.journal.sqlite_store import insert_system_event, upsert_service_heartbeat


class TelegramCommandService:
    def __init__(self, *, orchestrator: Any | None = None, connection_factory: Any = connect) -> None:
        self.orchestrator = orchestrator
        self.connection_factory = connection_factory

    def authorized(self, chat_id: str | int | None) -> bool:
        if chat_id in {None, ""}:
            return False
        return str(chat_id) == settings.telegram_owner_chat_id

    def _heartbeat(self, *, status: str, payload: dict[str, Any] | None = None) -> None:
        heartbeat_payload = {"fresh_for_seconds": 180, "owner_chat_configured": bool(settings.telegram_owner_chat_id)}
        if payload:
            heartbeat_payload.update(payload)
        upsert_service_heartbeat(
            {
                "service": "telegram_bot",
                "status": status,
                "payload": heartbeat_payload,
            }
        )

    async def dispatch(self, *, chat_id: str | int | None, text: str) -> str | None:
        parts = (text or "").strip().split()
        if not parts:
            return None
        command = parts[0].lower()
        args = parts[1:]
        if not self.authorized(chat_id):
            insert_system_event(
                {
                    "source": "telegram",
                    "event_type": "alert",
                    "level": "warning",
                    "payload": {"action": "unauthorized_command", "command": command, "chat_id": str(chat_id or "")},
                }
            )
            self._heartbeat(status="degraded", payload={"last_command": command, "authorized": False})
            return None

        self._heartbeat(status="ok", payload={"last_command": command, "authorized": True})
        with closing(self.connection_factory()) as connection:
            if command == "/status":
                return load_status_text(connection)
            if command == "/positions":
                return load_positions_markdown(connection)
            if command == "/health":
                return load_health_text(connection)
            if command == "/last_debate":
                return load_last_debate_text(connection)
            if command == "/monitors":
                return load_monitors_text(connection)

        if self.orchestrator is None:
            return "Orchestrator control is not available in this process."

        if command == "/pause":
            snapshot = await self.orchestrator.pause(source="telegram")
            return f"Paused new debates. Open positions remain at {snapshot.open_positions_count()}."
        if command == "/resume":
            snapshot = await self.orchestrator.resume(source="telegram")
            if snapshot.halt_new_entries:
                return f"Resume left the halt in place ({snapshot.halted_reason})."
            return "Resumed debate-driven entries."
        if command == "/kill":
            fills = await self.orchestrator.kill(source="telegram")
            return f"Kill switch flattened {len(fills)} positions and halted new entries."
        if command == "/monitor_extend":
            if len(args) != 2:
                return "Usage: /monitor_extend SYMBOL MINUTES"
            row = self.orchestrator.extend_monitor(args[0], minutes=int(args[1]), source="telegram")
            return f"Extended monitor for {row.symbol} to {row.expires_at.isoformat()}."
        if command == "/monitor_cadence":
            if len(args) != 2:
                return "Usage: /monitor_cadence SYMBOL SECONDS"
            row = self.orchestrator.set_monitor_cadence(args[0], cadence_seconds=int(args[1]), source="telegram")
            return f"Updated monitor cadence for {row.symbol} to {row.base_cadence_seconds}s."
        if command == "/monitor_pause":
            if len(args) != 1:
                return "Usage: /monitor_pause SYMBOL"
            row = self.orchestrator.pause_monitor(args[0], source="telegram")
            return f"Paused monitor for {row.symbol}."
        if command == "/monitor_resume":
            if len(args) != 1:
                return "Usage: /monitor_resume SYMBOL"
            row = self.orchestrator.resume_monitor_plan(args[0], source="telegram")
            return f"Resumed monitor for {row.symbol}."
        if command == "/monitor_cancel":
            if len(args) != 1:
                return "Usage: /monitor_cancel SYMBOL"
            row = self.orchestrator.cancel_monitor(args[0], source="telegram")
            return f"Cancelled monitor for {row.symbol}."

        return "Unsupported command."

    async def handle_update(self, update: Any, context: Any) -> None:
        message = getattr(update, "effective_message", None)
        if message is None:
            return
        chat = getattr(message, "chat", None)
        response = await self.dispatch(chat_id=getattr(chat, "id", None), text=getattr(message, "text", "") or "")
        if response is None:
            return
        await message.reply_text(response)
