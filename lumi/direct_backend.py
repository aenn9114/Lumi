from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future
from typing import Any
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)

from app.settings import Settings
from app.lumi_router import LumiRouter


_SECRET_FIELDS = {
    "APP_TITLE": "app_title", "APP_ENV": "app_env", "LOG_LEVEL": "log_level",
    "REQUEST_TIMEOUT": "request_timeout", "GEMINI_API_KEY": "gemini_api_key",
    "GEMINI_BASE_URL": "gemini_base_url", "GEMINI_FAST_MODEL": "gemini_fast_model",
    "GEMINI_CHAT_MODEL": "gemini_chat_model", "GEMINI_CODE_MODEL": "gemini_code_model",
    "GEMINI_REASONING_MODEL": "gemini_reasoning_model", "GEMINI_EMBED_MODEL": "gemini_embed_model",
    "GROQ_API_KEY": "groq_api_key", "GROQ_BASE_URL": "groq_base_url",
    "GROQ_FAST_MODEL": "groq_fast_model", "GROQ_CHAT_MODEL": "groq_chat_model",
    "GROQ_CODE_MODEL": "groq_code_model", "GROQ_REASONING_MODEL": "groq_reasoning_model",
    "OPENROUTER_API_KEY": "openrouter_api_key", "OPENROUTER_BASE_URL": "openrouter_base_url",
    "OPENROUTER_FAST_MODEL": "openrouter_fast_model", "OPENROUTER_CHAT_MODEL": "openrouter_chat_model",
    "OPENROUTER_CODE_MODEL": "openrouter_code_model", "OPENROUTER_REASONING_MODEL": "openrouter_reasoning_model",
    "OPENROUTER_HTTP_REFERER": "http_referer", "OPENROUTER_X_TITLE": "openrouter_x_title",
    "MAX_HISTORY_MESSAGES": "max_history_messages", "MAX_HISTORY_CHARS": "max_history_chars",
    "MAX_SYSTEM_CHARS": "max_system_chars", "FAST_MAX_TOKENS": "max_tokens_fast",
    "CHAT_MAX_TOKENS": "max_tokens_chat", "CODE_MAX_TOKENS": "max_tokens_code",
    "REASONING_MAX_TOKENS": "max_tokens_reasoning",
}


def _load_settings() -> Settings:
    values: dict[str, Any] = {}
    try:
        secrets = dict(st.secrets)
    except Exception:
        secrets = {}
    # Streamlit Cloud secrets are kept server-side. Also allow local .env variables.
    import os
    for key, field in _SECRET_FIELDS.items():
        value = secrets.get(key, os.getenv(key))
        if value is not None and str(value).strip() != "":
            values[field] = value
    return Settings(_env_file=None, **values)


class _AsyncRuntime:
    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="lumi-ai-runtime")
        self.thread.start()
        self.ready.wait()
        self.router: LumiRouter | None = None
        self._submit(self._create_router()).result()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.ready.set()
        self.loop.run_forever()

    async def _create_router(self) -> None:
        self.router = LumiRouter(_load_settings())

    def _submit(self, coro) -> Future:
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def chat(self, message: str, history: list[dict[str, str]]) -> dict[str, Any]:
        assert self.router is not None
        result = self._submit(self.router.chat(message=message, history=history)).result()
        return {"reply": result.reply, "provider": result.provider, "model": result.model,
                "task": result.task, "errors": result.errors}

    def embed(self, texts: list[str], dim: int = 384) -> dict[str, Any]:
        assert self.router is not None
        return self._submit(self.router.embed_auto(texts, dim=dim)).result()

    def health(self) -> dict[str, Any]:
        assert self.router is not None
        return self._submit(self.router.health()).result()


@st.cache_resource(show_spinner=False)
def get_runtime() -> _AsyncRuntime:
    return _AsyncRuntime()


def chat(message: str, history: list[dict[str, str]]) -> dict[str, Any]:
    return get_runtime().chat(message, history)


def embed(texts: list[str], dim: int = 384) -> dict[str, Any]:
    return get_runtime().embed(texts, dim)
