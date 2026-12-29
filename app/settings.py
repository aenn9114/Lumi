from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_title: str = "Lumi"
    app_env: str = "production"
    log_level: str = "INFO"
    api_access_token: str = ""
    request_timeout: float = 35.0

    gemini_api_key: str = ""
    groq_api_key: str = ""
    openrouter_api_key: str = ""

    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_fast_model: str = "gemini-2.5-flash-lite"
    gemini_chat_model: str = "gemini-2.5-flash"
    gemini_code_model: str = "gemini-2.5-flash"
    gemini_reasoning_model: str = "gemini-2.5-flash"
    gemini_embed_model: str = "text-embedding-004"

    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_fast_model: str = "llama-3.1-8b-instant"
    groq_chat_model: str = "llama-3.3-70b-versatile"
    groq_code_model: str = "llama-3.3-70b-versatile"
    groq_reasoning_model: str = "llama-3.3-70b-versatile"

    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_fast_model: str = "openrouter/free"
    openrouter_chat_model: str = "openrouter/free"
    openrouter_code_model: str = "openrouter/free"
    openrouter_reasoning_model: str = "openrouter/free"
    http_referer: str = "http://localhost:8501"
    openrouter_x_title: str = "Lumi AI"
    max_history_messages: int = 8
    max_history_chars: int = 6000
    max_system_chars: int = 5000

    max_tokens_fast: int = 450
    max_tokens_chat: int = 900
    max_tokens_code: int = 1400
    max_tokens_reasoning: int = 1400


@lru_cache
def get_settings() -> Settings:
    return Settings()
