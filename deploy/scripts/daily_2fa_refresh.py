#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json

from src.data.upstox_auth import build_authorize_url, exchange_code_for_access_token, write_access_token
from src.notifications import TelegramNotifier


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate the daily Upstox 2FA refresh URL and optionally write a token.")
    parser.add_argument("--state", default="agentic-trader-phase-08", help="Optional OAuth state parameter.")
    parser.add_argument("--skip-telegram", action="store_true", help="Do not send the refresh URL to Telegram.")
    parser.add_argument("--exchange-code", default="", help="Exchange an Upstox authorization code for an access token.")
    parser.add_argument("--token-file", default="", help="Optional token file override. Defaults to ~/.upstox-token.")
    return parser.parse_args()


async def _send_refresh_link(url: str) -> bool:
    notifier = TelegramNotifier()
    if not notifier.configured():
        return False
    return await notifier.send_message(f"Tap here to refresh Upstox token\n{url}")


def _main() -> None:
    args = _parse_args()
    authorize_url = build_authorize_url(state=args.state)
    payload: dict[str, object] = {
        "authorize_url": authorize_url,
        "telegram_sent": False,
        "token_written": False,
    }

    if not args.skip_telegram:
        payload["telegram_sent"] = asyncio.run(_send_refresh_link(authorize_url))

    if args.exchange_code:
        token = exchange_code_for_access_token(args.exchange_code)
        path = write_access_token(token, path=args.token_file or None)
        payload["token_written"] = True
        payload["token_path"] = str(path)

    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    _main()
