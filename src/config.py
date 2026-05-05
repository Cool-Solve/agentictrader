from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    LLM_PROVIDER: str = "anthropic"
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-sonnet-4-6"
    FIREWORKS_API_KEY: str = ""
    FIREWORKS_BASE_URL: str = "https://api.fireworks.ai/inference"
    FIREWORKS_MODEL: str = "accounts/fireworks/routers/kimi-k2p5-turbo"

    GOOGLE_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.1-pro-preview"
    GEMINI_EMBED_MODEL: str = "gemini-embedding-2-preview"
    GEMINI_VISION_MODEL: str = "gemini-3.1-pro-preview"

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    GROQ_GATE_MODEL: str = "qwen/qwen3-32b"
    GROQ_GATE_ENABLED: bool = True

    UPSTOX_API_KEY: str = ""
    UPSTOX_API_SECRET: str = ""
    UPSTOX_REDIRECT_URI: str = ""
    UPSTOX_ACCESS_TOKEN: str = ""
    UPSTOX_ACCESS_TOKEN_FILE: str = "~/.upstox-token"
    UPSTOX_SANDBOX_ACCESS_TOKEN: str = ""
    UPSTOX_SYMBOL_MAP: str = "{}"

    MARKETAUX_API_KEY: str = ""
    FINNHUB_API_KEY: str = ""

    QDRANT_URL: str = ""
    QDRANT_API_KEY: str = ""
    QDRANT_COLLECTION_NEWS: str = "news"
    QDRANT_COLLECTION_DEBATES: str = "debates"

    GOOGLE_AI_SCRAPER_BRIDGE_COMMAND: str = ""
    GOOGLE_AI_SCRAPER_URL: str = "http://127.0.0.1:15551"

    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_CHAT_ID: str = ""
    TELEGRAM_OWNER_CHAT_ID: str = ""

    REDDIT_CLIENT_ID: str = ""
    REDDIT_CLIENT_SECRET: str = ""
    REDDIT_USER_AGENT: str = "agentic-trader/0.1"

    DATA_DIR: str = "data"
    CACHE_DIR: str = "data/cache"
    WATCHLIST: str = (
        "RELIANCE,HDFCBANK,INFY,ICICIBANK,TCS,SBIN,ADANIENT,ADANIPORTS,APOLLOHOSP,"
        "ASIANPAINT,AXISBANK,BAJAJ-AUTO,BAJAJFINSV,BAJFINANCE,BEL,BHARTIARTL,BPCL,"
        "BRITANNIA,CIPLA,COALINDIA,DRREDDY,EICHERMOT,GRASIM,HCLTECH,HDFCLIFE,"
        "HEROMOTOCO,HINDALCO,HINDUNILVR,INDUSINDBK,ITC,JSWSTEEL,KOTAKBANK,LT,LTIM,"
        "M&M,MARUTI,MAXHEALTH,NESTLEIND,NTPC,ONGC,POWERGRID,SBILIFE,SHRIRAMFIN,"
        "SUNPHARMA,TATACONSUM,TATAMOTORS,TATASTEEL,TECHM,TITAN,ULTRACEMCO"
    )
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_TRIAGE_MODEL: str = "qwen3.5:4b"
    OLLAMA_TRIAGE_TIMEOUT_SECONDS: int = 120
    OLLAMA_TRIAGE_ENABLED: bool = True
    OLLAMA_TRIAGE_BATCH_SIZE: int = 10

    NEWS_POLL_INTERVAL_SECONDS: int = 30
    MARKETAUX_POLL_INTERVAL_SECONDS: int = 240
    GOOGLE_NEWS_TICKER_POLL_INTERVAL_SECONDS: int = 120
    YFINANCE_NEWS_POLL_INTERVAL_SECONDS: int = 180
    YFINANCE_NEWS_BATCH_SIZE: int = 5
    TOOL_BUDGET_DEFAULT: int = 8
    DEBATE_DAILY_LIMIT: int = 50
    MAX_POSITION_INR: float = 0.0
    LIVE: bool = False
    CANARY: bool = False
    PENDING_ACTION_POLL_INTERVAL_SECONDS: int = 15
    MONITOR_POLL_INTERVAL_SECONDS: int = 15
    MONITOR_DEFAULT_DURATION_MINUTES: int = 15
    MONITOR_DEFAULT_CADENCE_SECONDS: int = 30
    MARKET_SESSION_OPEN_IST: str = "09:15"
    MARKET_SESSION_CLOSE_IST: str = "15:30"
    UPSTOX_STREAM_STALE_AFTER_SECONDS: int = 60
    UPSTOX_STREAM_IDLE_CHECK_SECONDS: int = 5
    DASHBOARD_SNAPSHOT_INTERVAL_SECONDS: int = 60
    DASHBOARD_V2_HOST: str = "127.0.0.1"
    DASHBOARD_V2_PORT: int = 8000

    # Data provider selection (swappable read sources; writes stay on Upstox).
    DATA_PROVIDER_QUOTE: str = "composite"
    DATA_PROVIDER_CANDLES: str = "composite"
    DATA_PROVIDER_FUNDAMENTALS: str = "composite"
    YFINANCE_THROTTLE_RPS: float = 1.0
    YFINANCE_INTRADAY_CACHE_TTL_SECONDS: int = 60
    YFINANCE_DAILY_CACHE_TTL_SECONDS: int = 86400
    TICK_CACHE_MAX_AGE_SECONDS: float = 5.0
    DASHBOARD_TICK_SUPERVISOR_ENABLED: bool = True

    @computed_field
    @property
    def data_dir_path(self) -> Path:
        return Path(self.DATA_DIR)

    @computed_field
    @property
    def news_db_path(self) -> Path:
        return self.data_dir_path / "news.sqlite"

    @computed_field
    @property
    def trades_db_path(self) -> Path:
        return self.data_dir_path / "trades.sqlite"

    @computed_field
    @property
    def cache_dir_path(self) -> Path:
        return Path(self.CACHE_DIR)

    @computed_field
    @property
    def upstox_access_token_file_path(self) -> Path:
        return Path(self.UPSTOX_ACCESS_TOKEN_FILE).expanduser()

    @computed_field
    @property
    def nse_cache_dir_path(self) -> Path:
        return self.cache_dir_path / "nse"

    @computed_field
    @property
    def watchlist_symbols(self) -> list[str]:
        return [symbol.strip().upper() for symbol in self.WATCHLIST.split(",") if symbol.strip()]

    @computed_field
    @property
    def llm_provider(self) -> Literal["anthropic", "fireworks"]:
        provider = (self.LLM_PROVIDER or "anthropic").strip().lower()
        if provider not in {"anthropic", "fireworks"}:
            raise ValueError(
                f"Unsupported LLM_PROVIDER={self.LLM_PROVIDER!r}. Expected 'anthropic' or 'fireworks'."
            )
        return provider

    @computed_field
    @property
    def llm_api_key_name(self) -> str:
        return "ANTHROPIC_API_KEY" if self.llm_provider == "anthropic" else "FIREWORKS_API_KEY"

    @computed_field
    @property
    def llm_api_key(self) -> str:
        return self.ANTHROPIC_API_KEY if self.llm_provider == "anthropic" else self.FIREWORKS_API_KEY

    @computed_field
    @property
    def llm_model(self) -> str:
        return self.ANTHROPIC_MODEL if self.llm_provider == "anthropic" else self.FIREWORKS_MODEL

    @computed_field
    @property
    def llm_base_url(self) -> str | None:
        if self.llm_provider == "anthropic":
            return None
        base_url = (self.FIREWORKS_BASE_URL or "https://api.fireworks.ai/inference").strip()
        return base_url or None

    @computed_field
    @property
    def upstox_symbol_map(self) -> dict[str, str]:
        try:
            raw = json.loads(self.UPSTOX_SYMBOL_MAP or "{}")
        except json.JSONDecodeError:
            return {}
        return {key.upper(): value for key, value in raw.items()}

    def resolve_upstox_symbol(self, symbol: str) -> str:
        normalized = symbol.upper()
        return self.upstox_symbol_map.get(normalized, symbol)

    @computed_field
    @property
    def telegram_owner_chat_id(self) -> str:
        return self.TELEGRAM_OWNER_CHAT_ID or self.TELEGRAM_CHAT_ID


settings = Settings()
