# Phase 00 — Bootstrap

## Goal
Stand up the empty project skeleton: dependency management, env handling, LLM client singletons, and external-service accounts. After this phase, every subsequent phase can `import` from `src/` and talk to Anthropic / Google / Groq / Upstox / Telegram without rewriting plumbing.

## Depends on
None. This is the first phase.

## Prerequisites the human must do manually
These cannot be automated:
- [ ] Upstox developer app created; `UPSTOX_API_KEY`, `UPSTOX_API_SECRET`, redirect URI captured.
- [ ] Anthropic API key with ~$10 credit added.
- [ ] Google AI Studio key (free tier; for Gemini 3.1 Pro + `text-embedding-004`).
- [ ] Groq API key (free).
- [ ] Marketaux free tier key.
- [ ] Finnhub free tier key.
- [ ] Qdrant Cloud free cluster (1 GB) — URL + API key.
- [ ] Telegram bot created via BotFather — token + your personal chat_id.

All of the above land in `.env` (see template below). Do **not** commit `.env`.

## Deliverables

```
agentic-trader/
├── pyproject.toml
├── .env.example
├── .gitignore
├── README.md
├── src/
│   ├── __init__.py
│   ├── config.py           # pydantic-settings loader for .env
│   ├── llm/
│   │   ├── __init__.py
│   │   ├── clients.py      # sonnet, gemini_pro, groq singletons
│   │   └── caching.py      # Anthropic prompt-cache helpers
│   └── journal/
│       ├── __init__.py
│       └── sqlite_store.py # opens data/trades.sqlite & data/news.sqlite, creates tables
├── data/.gitkeep
└── tests/
    ├── __init__.py
    └── test_bootstrap.py
```

## Implementation steps

1. **`pyproject.toml`** — use `uv` or `hatch`. Dependencies needed now:
   `anthropic`, `google-genai`, `groq`, `pydantic`, `pydantic-settings`, `python-dotenv`, `httpx`, `sqlite-utils`, `pytest`, `pytest-asyncio`.
2. **`.gitignore`** — `.env`, `data/*.sqlite`, `__pycache__/`, `.venv/`, `.pytest_cache/`, `*.egg-info/`.
3. **`.env.example`** — every key listed above, empty values, with a comment per line.
4. **`src/config.py`** — `Settings(BaseSettings)` reading `.env`. One `settings` singleton exported.
5. **`src/llm/clients.py`** — three lazily-initialized singletons (`get_sonnet()`, `get_gemini_pro()`, `get_groq()`). Each wraps its vendor SDK and adds:
   - retry with exponential backoff on 429/5xx
   - a `usage_counter` that accumulates tokens per process for the cost kill-switch later
6. **`src/llm/caching.py`** — helper to wrap a system prompt string in the Anthropic `cache_control` block format.
7. **`src/journal/sqlite_store.py`** — `init_db()` creates tables: `trades`, `positions`, `debates`, `tool_calls`, `news_raw`, `news_briefs`. Idempotent.
8. **`tests/test_bootstrap.py`** — see acceptance criteria.

## Acceptance criteria

- [x] `uv sync` succeeds on a clean machine.
- [x] `python -c "from src.config import settings; print(settings.UPSTOX_API_KEY[:6])"` prints the first 6 chars of a configured key (proves `.env` loads).
- [x] `pytest tests/test_bootstrap.py` passes. It:
  - imports all three LLM clients without raising
  - runs the Anthropic smoke as a `@pytest.mark.network` test when `RUN_LIVE_API_TESTS=1` and `ANTHROPIC_API_KEY` is configured
  - calls `init_db()` twice in a row and asserts idempotency
- [x] `git status` shows no `.env` or `*.sqlite` files staged.

## Verification notes

- Verified on 2026-04-11 with `uv sync`, `uv run pytest`, and `RUN_LIVE_API_TESTS=1 uv run pytest -m network`.
- Live smoke coverage for Anthropic/Gemini/Groq is present in the test suite and intentionally skips until those vendor keys are configured locally.

## Reference
- [`PLAN.md`](../PLAN.md) § "The Stack", § "Cost Model", § "Phase 0 — Bootstrap"
- Anthropic SDK: https://docs.anthropic.com/en/api/client-sdks
- Google GenAI SDK: https://ai.google.dev/gemini-api/docs/sdks
- Groq SDK: https://console.groq.com/docs/libraries

## Out of scope
- Actually calling Upstox (that's Phase 01)
- Prompt caching behavior verification (covered in Phase 04)
- Any business logic whatsoever
