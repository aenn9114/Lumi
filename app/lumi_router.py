from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable

import httpx

from .settings import Settings, get_settings


class TaskType(str, Enum):
    FAST = "fast"
    CHAT = "chat"
    CODE = "code"
    REASONING = "reasoning"
    EMBEDDING = "embedding"


@dataclass
class CircuitState:
    failures: int = 0
    cooldown_until: float = 0.0
    last_error: str = ""
    last_success: float = 0.0

    @property
    def cooling_down(self) -> bool:
        return time.time() < self.cooldown_until

    def record_failure(self, error: str) -> None:
        self.failures += 1
        # 60, 120, 240, then capped at 300 seconds.
        delay = min(60 * (2 ** max(0, self.failures - 1)), 300)
        self.cooldown_until = time.time() + delay
        self.last_error = error[:300]

    def record_success(self) -> None:
        self.failures = 0
        self.cooldown_until = 0.0
        self.last_error = ""
        self.last_success = time.time()


@dataclass(frozen=True)
class ModelTarget:
    provider: str
    model: str


@dataclass
class ChatResult:
    reply: str
    provider: str
    model: str
    task: str
    errors: dict[str, str] = field(default_factory=dict)


class LumiRouter:
    """Async multi-provider router with per-provider circuit breakers."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.states = {
            "gemini": CircuitState(),
            "groq": CircuitState(),
            "openrouter": CircuitState(),
        }
        self._state_lock = asyncio.Lock()
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(self.settings.request_timeout),
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
            headers={"User-Agent": f"{self.settings.app_title}/1.0"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    @property
    def model_routes(self) -> dict[TaskType, list[ModelTarget]]:
        s = self.settings
        return {
            TaskType.FAST: [
                ModelTarget("groq", s.groq_fast_model),
                ModelTarget("gemini", s.gemini_fast_model),
                ModelTarget("openrouter", s.openrouter_fast_model),
            ],
            TaskType.CHAT: [
                ModelTarget("groq", s.groq_chat_model),
                ModelTarget("gemini", s.gemini_chat_model),
                ModelTarget("openrouter", s.openrouter_chat_model),
            ],
            TaskType.CODE: [
                ModelTarget("openrouter", s.openrouter_code_model),
                ModelTarget("gemini", s.gemini_code_model),
                ModelTarget("groq", s.groq_code_model),
            ],
            TaskType.REASONING: [
                ModelTarget("gemini", s.gemini_reasoning_model),
                ModelTarget("openrouter", s.openrouter_reasoning_model),
                ModelTarget("groq", s.groq_reasoning_model),
            ],
        }

    def classify_task(self, prompt: str, requested_task: str | None = None) -> TaskType:
        if requested_task:
            try:
                chosen = TaskType(requested_task.strip().lower())
            except ValueError as exc:
                raise ValueError(
                    "task harus salah satu: fast, chat, code, reasoning, embedding"
                ) from exc
            if chosen == TaskType.EMBEDDING:
                raise ValueError("Gunakan endpoint /api/embed untuk task embedding.")
            return chosen

        p = (prompt or "").strip()
        low = p.lower()

        code_patterns = (
            r"\b(traceback|stack trace|exception|error|bug|debug|refactor|"
            r"python|fastapi|sql|css|html|javascript|typescript|regex|"
            r"function|class|api|endpoint|database|query|code)\b",
            r"```|^\s*(def |class |import |from |SELECT |INSERT |UPDATE )",
        )
        if any(re.search(pattern, low, re.MULTILINE) for pattern in code_patterns):
            return TaskType.CODE

        reasoning_patterns = (
            "analisis", "analisis mendalam", "bandingkan", "perbandingan",
            "evaluasi", "langkah demi langkah", "step by step", "mengapa",
            "diagnosis", "diferensial", "interpretasikan", "kritisi",
            "kelebihan dan kekurangan", "jelaskan secara detail",
        )
        if len(p) >= 500 or any(term in low for term in reasoning_patterns):
            return TaskType.REASONING

        fast_patterns = (
            "halo", "hai", "hi", "hello", "terima kasih", "makasih",
            "selamat pagi", "selamat siang", "selamat malam", "ringkas",
            "rangkum singkat", "apa kabar",
        )
        if len(p) < 80 or any(term in low for term in fast_patterns):
            return TaskType.FAST

        return TaskType.CHAT

    def max_tokens_for(self, task: TaskType) -> int:
        return {
            TaskType.FAST: self.settings.max_tokens_fast,
            TaskType.CHAT: self.settings.max_tokens_chat,
            TaskType.CODE: self.settings.max_tokens_code,
            TaskType.REASONING: self.settings.max_tokens_reasoning,
        }[task]

    def _has_key(self, provider: str) -> bool:
        s = self.settings
        return {
            "gemini": bool(s.gemini_api_key),
            "groq": bool(s.groq_api_key),
            "openrouter": bool(s.openrouter_api_key),
        }[provider]

    async def _ordered_targets(self, task: TaskType) -> list[ModelTarget]:
        configured = [t for t in self.model_routes[task] if self._has_key(t.provider) and t.model]
        if not configured:
            raise RuntimeError("Tidak ada API key provider yang aktif atau model belum dikonfigurasi.")
        async with self._state_lock:
            available = [t for t in configured if not self.states[t.provider].cooling_down]
        # If all configured providers are cooling down, make a last-resort attempt in route order.
        return available if available else configured

    def prune_history(self, history: list[dict[str, Any]] | None) -> list[dict[str, str]]:
        if not history:
            return []
        normalized: list[dict[str, str]] = []
        system_message: dict[str, str] | None = None
        others: list[dict[str, str]] = []
        for item in history:
            role = str(item.get("role", "")).lower()
            content = item.get("content", "")
            if role not in {"system", "user", "assistant"} or not isinstance(content, str):
                continue
            content = content.strip()
            if not content:
                continue
            # Bound individual message size to avoid accidental huge context payloads.
            content = content[-self.settings.max_history_chars:]
            entry = {"role": role, "content": content}
            if role == "system":
                if system_message is None:
                    system_message = entry
            else:
                others.append(entry)
        # Keep at most max_history_messages non-system messages plus one system message.
        others = others[-self.settings.max_history_messages:]
        if system_message:
            normalized.append(system_message)
        normalized.extend(others)
        return normalized

    async def _request_target(
        self,
        target: ModelTarget,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
    ) -> str:
        s = self.settings
        if target.provider == "gemini":
            return await self._gemini_generate(target.model, messages, max_tokens, temperature)
        if target.provider == "groq":
            return await self._openai_compatible(
                "groq", target.model, messages, max_tokens, temperature
            )
        if target.provider == "openrouter":
            return await self._openai_compatible(
                "openrouter", target.model, messages, max_tokens, temperature
            )
        raise RuntimeError(f"Provider tidak dikenal: {target.provider}")

    @staticmethod
    def _decode_json_response(response: httpx.Response) -> dict[str, Any]:
        """Decode provider JSON explicitly as UTF-8 to avoid charset guessing."""
        response.raise_for_status()
        try:
            payload = response.content.decode("utf-8-sig")
            data = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"Respons provider bukan JSON UTF-8 yang valid: {type(exc).__name__}"
            ) from exc
        if not isinstance(data, dict):
            raise RuntimeError("Format JSON provider tidak sesuai: objek JSON diharapkan.")
        return data

    async def _gemini_generate(
        self, model: str, messages: list[dict[str, str]], max_tokens: int, temperature: float
    ) -> str:
        s = self.settings
        system_parts = [m["content"] for m in messages if m["role"] == "system"]
        contents = []
        for msg in messages:
            if msg["role"] == "system":
                continue
            role = "model" if msg["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": msg["content"]}]})
        if not contents:
            raise RuntimeError("Pesan user kosong.")
        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": temperature,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}
        url = f"{s.gemini_base_url}/models/{model}:generateContent"
        response = await self._client.post(
            url,
            headers={"x-goog-api-key": s.gemini_api_key},
            json=payload,
        )
        data = self._decode_json_response(response)
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("Gemini mengembalikan respons tanpa candidates.")
        parts = candidates[0].get("content", {}).get("parts", [])
        reply = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        if not reply.strip():
            raise RuntimeError("Gemini mengembalikan respons kosong.")
        return reply.strip()

    async def _openai_compatible(
        self, provider: str, model: str, messages: list[dict[str, str]],
        max_tokens: int, temperature: float
    ) -> str:
        s = self.settings
        if provider == "groq":
            base_url, api_key = s.groq_base_url, s.groq_api_key
            headers = {"Authorization": f"Bearer {api_key}"}
        else:
            base_url, api_key = s.openrouter_base_url, s.openrouter_api_key
            headers = {
                "Authorization": f"Bearer {api_key}",
                "HTTP-Referer": s.http_referer,
                "X-Title": s.openrouter_x_title or s.app_title,
            }
        response = await self._client.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers=headers,
            json={
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        )
        data = self._decode_json_response(response)
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"{provider} mengembalikan choices kosong.")
        reply = choices[0].get("message", {}).get("content", "")
        if isinstance(reply, list):
            reply = "".join(
                p.get("text", "") for p in reply if isinstance(p, dict)
            )
        if not isinstance(reply, str) or not reply.strip():
            raise RuntimeError(f"{provider} mengembalikan respons kosong.")
        return reply.strip()

    @staticmethod
    def _error_summary(exc: Exception) -> str:
        if isinstance(exc, httpx.HTTPStatusError):
            status = exc.response.status_code
            # Do not expose response body; it can contain sensitive provider details.
            return f"HTTP {status}"
        if isinstance(exc, httpx.TimeoutException):
            return "timeout"
        if isinstance(exc, httpx.RequestError):
            return "network_error"
        return f"{type(exc).__name__}: {str(exc)[:180]}"

    async def chat(
        self,
        message: str,
        history: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        requested_task: str | None = None,
        temperature: float = 0.4,
    ) -> ChatResult:
        if not message or not message.strip():
            raise ValueError("message tidak boleh kosong.")
        task = self.classify_task(message, requested_task)
        messages = self.prune_history(history)
        # Ensure one system instruction is retained and the current user message is last.
        if system_prompt and system_prompt.strip():
            # An explicit system_prompt overrides any system message in history.
            messages = [m for m in messages if m["role"] != "system"]
            messages.insert(0, {"role": "system", "content": system_prompt.strip()[-self.settings.max_system_chars:]})
        messages.append({"role": "user", "content": message.strip()})
        max_tokens = self.max_tokens_for(task)
        errors: dict[str, str] = {}

        for target in await self._ordered_targets(task):
            try:
                reply = await self._request_target(
                    target, messages, max_tokens=max_tokens, temperature=temperature
                )
                async with self._state_lock:
                    self.states[target.provider].record_success()
                return ChatResult(
                    reply=reply, provider=target.provider, model=target.model,
                    task=task.value, errors=errors,
                )
            except Exception as exc:
                summary = self._error_summary(exc)
                errors[f"{target.provider}:{target.model}"] = summary
                async with self._state_lock:
                    self.states[target.provider].record_failure(summary)
                continue

        raise AllProvidersFailed(errors)

    async def embed_auto(self, texts: list[str], dim: int = 384) -> dict[str, Any]:
        if not texts:
            return {"embeddings": [], "provider": "local_hash_fallback", "model": "blake2b-feature-hash", "degraded": True}
        if dim < 8 or dim > 3072:
            raise ValueError("dim harus berada pada rentang 8–3072.")
        if self.settings.gemini_api_key:
            try:
                vectors = []
                for text in texts:
                    vector = await self._gemini_embed(text, dim)
                    if len(vector) != dim:
                        raise RuntimeError(
                            f"Dimensi embedding tidak sesuai: diminta {dim}, diterima {len(vector)}."
                        )
                    vectors.append(vector)
                async with self._state_lock:
                    self.states["gemini"].record_success()
                return {
                    "embeddings": vectors,
                    "provider": "gemini",
                    "model": self.settings.gemini_embed_model,
                    "degraded": False,
                }
            except Exception as exc:
                summary = self._error_summary(exc)
                async with self._state_lock:
                    self.states["gemini"].record_failure(summary)
        return {
            "embeddings": [self._hash_embedding(text, dim) for text in texts],
            "provider": "local_hash_fallback",
            "model": "blake2b-feature-hash",
            "degraded": True,
        }

    async def _gemini_embed(self, text: str, dim: int) -> list[float]:
        s = self.settings
        url = f"{s.gemini_base_url}/models/{s.gemini_embed_model}:embedContent"
        payload = {
            "model": f"models/{s.gemini_embed_model}",
            "content": {"parts": [{"text": text}]},
            "outputDimensionality": dim,
        }
        response = await self._client.post(
            url, params={"key": s.gemini_api_key}, json=payload
        )
        data = self._decode_json_response(response)
        values = data.get("embedding", {}).get("values")
        if not isinstance(values, list) or not values:
            raise RuntimeError("Gemini embedding mengembalikan vektor kosong.")
        return self._normalize_vector([float(v) for v in values])

    @staticmethod
    def _normalize_vector(values: list[float]) -> list[float]:
        norm = math.sqrt(sum(v * v for v in values))
        if norm == 0:
            return values
        return [v / norm for v in values]

    @classmethod
    def _hash_embedding(cls, text: str, dim: int) -> list[float]:
        """Deterministic signed feature hashing; normalized to unit L2 length."""
        tokens = re.findall(r"[\w]+", (text or "").lower(), flags=re.UNICODE)
        if not tokens:
            return [0.0] * dim
        features = list(tokens)
        features.extend(f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1))
        vector = [0.0] * dim
        for feature in features:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=16).digest()
            index = int.from_bytes(digest[:8], "little") % dim
            sign = 1.0 if digest[8] & 1 else -1.0
            vector[index] += sign
        return cls._normalize_vector(vector)

    async def health(self) -> dict[str, Any]:
        async with self._state_lock:
            providers = {}
            for name, state in self.states.items():
                providers[name] = {
                    "configured": self._has_key(name),
                    "cooling_down": state.cooling_down,
                    "failures": state.failures,
                    "cooldown_remaining_seconds": max(0, round(state.cooldown_until - time.time(), 1)),
                    "last_error": state.last_error,
                    "last_success_unix": state.last_success or None,
                }
        return {
            "status": "ok",
            "providers": providers,
            "models": {
                "gemini": {
                    "fast": self.settings.gemini_fast_model,
                    "chat": self.settings.gemini_chat_model,
                    "code": self.settings.gemini_code_model,
                    "reasoning": self.settings.gemini_reasoning_model,
                    "embedding": self.settings.gemini_embed_model,
                },
                "groq": {
                    "fast": self.settings.groq_fast_model,
                    "chat": self.settings.groq_chat_model,
                    "code": self.settings.groq_code_model,
                    "reasoning": self.settings.groq_reasoning_model,
                },
                "openrouter": {
                    "fast": self.settings.openrouter_fast_model,
                    "chat": self.settings.openrouter_chat_model,
                    "code": self.settings.openrouter_code_model,
                    "reasoning": self.settings.openrouter_reasoning_model,
                },
            },
        }


class AllProvidersFailed(RuntimeError):
    def __init__(self, errors: dict[str, str]) -> None:
        self.errors = errors
        super().__init__("Semua provider gagal atau tidak tersedia.")
