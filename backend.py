from __future__ import annotations

import logging
import os
import random
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
import json
from fastapi.middleware.cors import CORSMiddleware
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    OpenAI,
    OpenAIError,
    RateLimitError,
)
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

logging.basicConfig(level=os.getenv("LUMI_LOG_LEVEL", "INFO").upper())
logger = logging.getLogger("lumi.backend")

FREELLMAPI_BASE_URL = os.getenv(
    "FREELLMAPI_BASE_URL", "http://127.0.0.1:31415/v1"
).strip().rstrip("/")
FREELLMAPI_API_KEY = os.getenv("FREELLMAPI_API_KEY", "").strip()
FREELLMAPI_MODEL = os.getenv("FREELLMAPI_MODEL", "auto").strip() or "auto"

# Per-attempt timeout. Total request time can be longer when retries are used.
REQUEST_TIMEOUT_SECONDS = float(os.getenv("LUMI_AI_TIMEOUT", "90"))
MAX_HISTORY_MESSAGES = int(os.getenv("LUMI_MAX_HISTORY_MESSAGES", "20"))
MAX_MESSAGE_CHARS = int(os.getenv("LUMI_MAX_MESSAGE_CHARS", "30000"))

# Backend traffic protection. These limits apply to this single Uvicorn process.
MAX_CONCURRENT_REQUESTS = max(1, int(os.getenv("LUMI_MAX_CONCURRENT_REQUESTS", "2")))
MAX_QUEUED_REQUESTS = max(0, int(os.getenv("LUMI_MAX_QUEUED_REQUESTS", "10")))
QUEUE_WAIT_TIMEOUT_SECONDS = max(1.0, float(os.getenv("LUMI_QUEUE_WAIT_TIMEOUT", "60")))

# Retry only transient failures. Do not retry authentication or invalid requests.
MAX_AI_ATTEMPTS = max(1, min(4, int(os.getenv("LUMI_AI_MAX_ATTEMPTS", "3"))))
RETRY_BASE_SECONDS = max(0.1, float(os.getenv("LUMI_RETRY_BASE_SECONDS", "1.5")))
RETRY_MAX_SECONDS = max(RETRY_BASE_SECONDS, float(os.getenv("LUMI_RETRY_MAX_SECONDS", "8")))
MAX_AUTOMATIC_RETRY_AFTER_SECONDS = max(
    0.0, float(os.getenv("LUMI_MAX_AUTOMATIC_RETRY_AFTER", "20"))
)

# Idempotency cache stops the same frontend submission from reaching AI twice.
IDEMPOTENCY_TTL_SECONDS = max(60.0, float(os.getenv("LUMI_IDEMPOTENCY_TTL", "600")))
IDEMPOTENCY_WAIT_SECONDS = max(1.0, float(os.getenv("LUMI_IDEMPOTENCY_WAIT", "120")))
MAX_IDEMPOTENCY_ENTRIES = max(100, int(os.getenv("LUMI_IDEMPOTENCY_MAX_ENTRIES", "2000")))

SYSTEM_PROMPT = os.getenv(
    "LUMI_SYSTEM_PROMPT",
    "Kamu adalah Lumi, asisten AI yang ramah, cerdas, informatif, dan komunikatif. "
    "Jawab dalam bahasa yang digunakan pengguna. Berikan penjelasan yang jelas, "
    "terstruktur, dan jujur ketika ada informasi yang belum pasti.",
)

_client: OpenAI | None = None


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ChatRequest(BaseModel):
    # `message` remains compatible with existing Lumi clients.
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    history: list[ConversationMessage] = Field(default_factory=list)
    # Optional for older clients; the modular frontend now sends a UUID.
    request_id: str | None = Field(default=None, min_length=8, max_length=100)


def get_freellmapi_client() -> OpenAI:
    """Create the OpenAI-compatible FreeLLMAPI client only when needed."""
    global _client

    if not FREELLMAPI_BASE_URL:
        raise HTTPException(
            status_code=503,
            detail="FREELLMAPI_BASE_URL belum diatur. Periksa file .env Lumi.",
        )
    if not FREELLMAPI_API_KEY:
        raise HTTPException(
            status_code=503,
            detail=(
                "FREELLMAPI_API_KEY belum diatur. Masukkan unified API key "
                "FreeLLMAPI ke file .env."
            ),
        )

    if _client is None:
        _client = OpenAI(
            base_url=FREELLMAPI_BASE_URL,
            api_key=FREELLMAPI_API_KEY,
            timeout=REQUEST_TIMEOUT_SECONDS,
            # Retries are managed below so there is only one retry policy.
            max_retries=0,
        )
    return _client


# ---------------------------------------------------------------------------
# Bounded FIFO-style request gate
# ---------------------------------------------------------------------------
class RequestGate:
    """Limit active AI calls and keep a bounded number of waiting requests."""

    def __init__(self, max_active: int, max_waiting: int, wait_timeout: float) -> None:
        self.max_active = max_active
        self.max_waiting = max_waiting
        self.wait_timeout = wait_timeout
        self._condition = threading.Condition()
        self._active = 0
        self._waiting = 0
        self._accepted = 0
        self._rejected = 0

    def acquire(self) -> float:
        """Wait for a slot and return how many seconds the caller queued."""
        started = time.monotonic()
        with self._condition:
            if self._active < self.max_active and self._waiting == 0:
                self._active += 1
                self._accepted += 1
                return 0.0

            if self._waiting >= self.max_waiting:
                self._rejected += 1
                raise HTTPException(
                    status_code=429,
                    detail=(
                        "Antrean Lumi sedang penuh. Tunggu beberapa saat lalu "
                        "kirim ulang pesan Anda."
                    ),
                    headers={"Retry-After": "5"},
                )

            self._waiting += 1
            deadline = started + self.wait_timeout
            try:
                while self._active >= self.max_active:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self._rejected += 1
                        raise HTTPException(
                            status_code=503,
                            detail=(
                                "Antrean Lumi terlalu lama. Tidak ada slot AI yang "
                                "tersedia; silakan coba lagi."
                            ),
                            headers={"Retry-After": "5"},
                        )
                    self._condition.wait(timeout=remaining)

                self._active += 1
                self._accepted += 1
            finally:
                self._waiting -= 1
                self._condition.notify_all()

        return max(0.0, time.monotonic() - started)

    def release(self) -> None:
        with self._condition:
            if self._active > 0:
                self._active -= 1
            self._condition.notify_all()

    def snapshot(self) -> dict[str, int]:
        with self._condition:
            return {
                "active": self._active,
                "waiting": self._waiting,
                "max_active": self.max_active,
                "max_waiting": self.max_waiting,
                "accepted": self._accepted,
                "rejected": self._rejected,
            }


REQUEST_GATE = RequestGate(
    max_active=MAX_CONCURRENT_REQUESTS,
    max_waiting=MAX_QUEUED_REQUESTS,
    wait_timeout=QUEUE_WAIT_TIMEOUT_SECONDS,
)


# ---------------------------------------------------------------------------
# In-memory idempotency for repeated delivery of the same UI submission
# ---------------------------------------------------------------------------
class RequestDeduplicator:
    def __init__(self, ttl_seconds: float, max_entries: int) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._condition = threading.Condition()
        self._entries: dict[str, dict[str, Any]] = {}

    def _prune_locked(self) -> None:
        now = time.monotonic()
        expired = [
            key for key, value in self._entries.items()
            if value.get("state") == "done"
            and now - value.get("completed_at", now) > self.ttl_seconds
        ]
        for key in expired:
            self._entries.pop(key, None)

        if len(self._entries) >= self.max_entries:
            completed = sorted(
                (
                    (value.get("completed_at", 0.0), key)
                    for key, value in self._entries.items()
                    if value.get("state") == "done"
                )
            )
            remove_count = len(self._entries) - self.max_entries + 1
            for _, key in completed[:remove_count]:
                self._entries.pop(key, None)

    def claim(self, request_id: str | None) -> tuple[str, dict[str, Any] | None]:
        if not request_id:
            return "owner", None

        deadline = time.monotonic() + IDEMPOTENCY_WAIT_SECONDS
        with self._condition:
            self._prune_locked()
            while True:
                entry = self._entries.get(request_id)
                if entry is None:
                    self._entries[request_id] = {
                        "state": "processing",
                        "created_at": time.monotonic(),
                    }
                    return "owner", None

                if entry.get("state") == "done":
                    return "cached", dict(entry["result"])

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return "in_progress", None
                self._condition.wait(timeout=remaining)

    def complete(self, request_id: str | None, result: dict[str, Any]) -> None:
        if not request_id:
            return
        with self._condition:
            self._entries[request_id] = {
                "state": "done",
                "completed_at": time.monotonic(),
                "result": dict(result),
            }
            self._prune_locked()
            self._condition.notify_all()


DEDUPLICATOR = RequestDeduplicator(IDEMPOTENCY_TTL_SECONDS, MAX_IDEMPOTENCY_ENTRIES)


# ---------------------------------------------------------------------------
# Retry helpers
# ---------------------------------------------------------------------------
RETRYABLE_STATUS_CODES = {408, 425, 429, 500, 502, 503, 504}


def _retry_after_seconds(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", {}) or {}

    retry_after_ms = headers.get("retry-after-ms") or headers.get("Retry-After-Ms")
    if retry_after_ms:
        try:
            return max(0.0, float(retry_after_ms) / 1000.0)
        except (TypeError, ValueError):
            pass

    value = headers.get("retry-after") or headers.get("Retry-After")
    if not value:
        return None

    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def _retry_delay(exc: Exception, attempt_index: int) -> float:
    server_delay = _retry_after_seconds(exc)
    if server_delay is not None:
        return server_delay
    base = min(RETRY_BASE_SECONDS * (2 ** attempt_index), RETRY_MAX_SECONDS)
    return base + random.uniform(0.0, min(0.35, base * 0.15))


def create_completion_with_retries(client: OpenAI, messages: list[dict[str, str]]):
    """Call FreeLLMAPI with bounded retry/backoff for temporary upstream issues."""
    for attempt_index in range(MAX_AI_ATTEMPTS):
        try:
            return client.chat.completions.create(
                model=FREELLMAPI_MODEL,
                messages=messages,
            )
        except RateLimitError as exc:
            if attempt_index >= MAX_AI_ATTEMPTS - 1:
                raise
            delay = _retry_delay(exc, attempt_index)
            if delay > MAX_AUTOMATIC_RETRY_AFTER_SECONDS:
                raise
            logger.warning(
                "FreeLLMAPI rate limit (attempt %s/%s); retrying in %.2fs.",
                attempt_index + 1,
                MAX_AI_ATTEMPTS,
                delay,
            )
            time.sleep(delay)
        except APIStatusError as exc:
            if exc.status_code not in RETRYABLE_STATUS_CODES or attempt_index >= MAX_AI_ATTEMPTS - 1:
                raise
            delay = _retry_delay(exc, attempt_index)
            if delay > MAX_AUTOMATIC_RETRY_AFTER_SECONDS:
                raise
            logger.warning(
                "FreeLLMAPI returned HTTP %s (attempt %s/%s); retrying in %.2fs.",
                exc.status_code,
                attempt_index + 1,
                MAX_AI_ATTEMPTS,
                delay,
            )
            time.sleep(delay)
        except (APITimeoutError, APIConnectionError) as exc:
            if attempt_index >= MAX_AI_ATTEMPTS - 1:
                raise
            delay = _retry_delay(exc, attempt_index)
            logger.warning(
                "Temporary FreeLLMAPI connection failure (%s); retrying in %.2fs.",
                type(exc).__name__,
                delay,
            )
            time.sleep(delay)

    # The loop either returns or raises, but keep a defensive error for type checkers.
    raise HTTPException(status_code=502, detail="FreeLLMAPI gagal menyelesaikan permintaan.")


def _build_messages(request: ChatRequest) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for item in request.history[-MAX_HISTORY_MESSAGES:]:
        content = item.content.strip()
        if content:
            messages.append({"role": item.role, "content": content})
    messages.append({"role": "user", "content": request.message.strip()})
    return messages


def _execute_chat(request: ChatRequest) -> dict[str, Any]:
    prompt = request.message.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="Pesan tidak boleh kosong.")

    client = get_freellmapi_client()
    try:
        response = create_completion_with_retries(client, _build_messages(request))
        if not response.choices:
            raise HTTPException(
                status_code=502,
                detail="FreeLLMAPI mengembalikan respons kosong tanpa pilihan jawaban.",
            )

        answer = response.choices[0].message.content
        if not isinstance(answer, str) or not answer.strip():
            raise HTTPException(status_code=502, detail="FreeLLMAPI mengembalikan jawaban kosong.")

        return {
            "reply": answer.strip(),
            "model": response.model or FREELLMAPI_MODEL,
            "request_id": request.request_id,
        }

    except AuthenticationError:
        logger.warning("FreeLLMAPI rejected credentials for a chat request.")
        raise HTTPException(
            status_code=502,
            detail="API key ditolak FreeLLMAPI. Periksa FREELLMAPI_API_KEY di .env.",
        ) from None
    except RateLimitError as exc:
        retry_after = _retry_after_seconds(exc)
        logger.warning("Rate limit persisted after retry policy.")
        headers = {"Retry-After": str(max(1, int(retry_after)))} if retry_after is not None else {"Retry-After": "10"}
        raise HTTPException(
            status_code=429,
            detail=(
                "Provider AI sedang mencapai batas penggunaan. FreeLLMAPI akan "
                "mengelola fallback; tunggu sebentar lalu coba lagi."
            ),
            headers=headers,
        ) from None
    except APITimeoutError:
        logger.warning("FreeLLMAPI chat request timed out after retry policy.")
        raise HTTPException(
            status_code=504,
            detail="FreeLLMAPI membutuhkan waktu terlalu lama untuk menjawab. Silakan coba lagi.",
        ) from None
    except APIConnectionError:
        logger.warning("Could not connect to FreeLLMAPI for a chat request.")
        raise HTTPException(
            status_code=503,
            detail=(
                "Tidak dapat terhubung ke FreeLLMAPI. Pastikan aplikasi FreeLLMAPI "
                "aktif dan berjalan pada 127.0.0.1:31415."
            ),
            headers={"Retry-After": "5"},
        ) from None
    except APIStatusError as exc:
        logger.warning("FreeLLMAPI chat request returned HTTP %s.", exc.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"FreeLLMAPI mengembalikan HTTP {exc.status_code}. Periksa provider dan model di FreeLLMAPI.",
        ) from None
    except OpenAIError as exc:
        logger.exception("Unexpected FreeLLMAPI chat error: %s", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="Terjadi kesalahan saat memproses permintaan AI. Lihat log terminal backend untuk detail.",
        ) from None


# ---------------------------------------------------------------------------
# FastAPI application and endpoints
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Lumi AI Backend",
    version="1.1.0",
    description="Lumi backend with bounded request queue, deduplication and retry protection.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8501",
        "http://127.0.0.1:8501",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)


@app.get("/")
def home() -> dict[str, str]:
    return {"app": "Lumi AI Backend", "status": "online", "version": "1.1.0"}


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "online",
        "backend": "lumi",
        "provider": "FreeLLMAPI",
        "provider_configured": bool(FREELLMAPI_BASE_URL and FREELLMAPI_API_KEY),
        "model": FREELLMAPI_MODEL,
        "base_url": FREELLMAPI_BASE_URL,
    }


@app.get("/health/traffic")
def traffic_health() -> dict[str, object]:
    """Expose queue counters without exposing API keys or prompt content."""
    return {
        "status": "online",
        "traffic": REQUEST_GATE.snapshot(),
        "retry": {
            "max_attempts": MAX_AI_ATTEMPTS,
            "retry_base_seconds": RETRY_BASE_SECONDS,
            "retry_max_seconds": RETRY_MAX_SECONDS,
        },
    }


@app.get("/health/freellmapi")
def freellmapi_health() -> dict[str, object]:
    client = get_freellmapi_client()
    try:
        model_list = client.models.list()
        model_ids = [model.id for model in model_list.data[:15]]
        return {
            "status": "connected",
            "provider": "FreeLLMAPI",
            "base_url": FREELLMAPI_BASE_URL,
            "selected_model": FREELLMAPI_MODEL,
            "available_model_count": len(model_list.data),
            "sample_models": model_ids,
        }
    except AuthenticationError:
        logger.warning("FreeLLMAPI health check rejected credentials.")
        raise HTTPException(status_code=502, detail="FreeLLMAPI menolak API key. Periksa unified key di .env.") from None
    except (APIConnectionError, APITimeoutError):
        raise HTTPException(
            status_code=503,
            detail="FreeLLMAPI tidak terjangkau. Pastikan aplikasi dan alamat 127.0.0.1:31415 benar.",
        ) from None
    except APIStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"FreeLLMAPI mengembalikan HTTP {exc.status_code} saat memeriksa model.",
        ) from None
    except OpenAIError:
        logger.exception("Unexpected FreeLLMAPI health-check error.")
        raise HTTPException(status_code=502, detail="FreeLLMAPI gagal diperiksa. Lihat log backend.") from None


@app.get("/api/models")
def list_models() -> dict[str, object]:
    client = get_freellmapi_client()
    try:
        model_list = client.models.list()
        return {
            "selected_model": FREELLMAPI_MODEL,
            "models": [
                {"id": model.id, "object": getattr(model, "object", "model")}
                for model in model_list.data
            ],
        }
    except AuthenticationError:
        raise HTTPException(status_code=502, detail="FreeLLMAPI menolak API key.") from None
    except (APIConnectionError, APITimeoutError):
        raise HTTPException(status_code=503, detail="FreeLLMAPI tidak dapat dijangkau.") from None
    except APIStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"FreeLLMAPI mengembalikan HTTP {exc.status_code} saat mengambil daftar model.",
        ) from None


@app.post("/api/chat")
def chat(request: ChatRequest) -> dict[str, object]:
    """Queue a chat request, deduplicate repeated submissions, then call FreeLLMAPI."""
    request_id = request.request_id.strip() if request.request_id else None
    claim_status, cached = DEDUPLICATOR.claim(request_id)

    if claim_status == "cached" and cached is not None:
        if cached.get("ok"):
            return cached["body"]
        raise HTTPException(
            status_code=int(cached.get("status_code", 500)),
            detail=cached.get("detail", "Permintaan sebelumnya gagal."),
            headers=cached.get("headers"),
        )

    if claim_status == "in_progress":
        raise HTTPException(
            status_code=409,
            detail="Pesan yang sama masih diproses. Tunggu respons sebelumnya.",
            headers={"Retry-After": "2"},
        )

    acquired = False
    queued_seconds = 0.0
    try:
        queued_seconds = REQUEST_GATE.acquire()
        acquired = True
        if queued_seconds >= 1.0:
            logger.info("Chat request waited %.2fs in the Lumi queue.", queued_seconds)

        body = _execute_chat(request)
        result = {"ok": True, "body": body}
        DEDUPLICATOR.complete(request_id, result)
        return body

    except HTTPException as exc:
        DEDUPLICATOR.complete(
            request_id,
            {
                "ok": False,
                "status_code": exc.status_code,
                "detail": exc.detail,
                "headers": exc.headers or {},
            },
        )
        raise
    except Exception:
        logger.exception("Unexpected unhandled Lumi chat error.")
        DEDUPLICATOR.complete(
            request_id,
            {
                "ok": False,
                "status_code": 500,
                "detail": "Terjadi kesalahan internal pada backend Lumi.",
                "headers": {},
            },
        )
        raise HTTPException(status_code=500, detail="Terjadi kesalahan internal pada backend Lumi.") from None
    finally:
        if acquired:
            REQUEST_GATE.release()


@app.post("/api/chat/stream")
def chat_stream(request: ChatRequest):
    """Stream OpenAI-compatible output as Server-Sent Events."""
    queued_seconds = REQUEST_GATE.acquire()
    if queued_seconds >= 1.0:
        logger.info("Streaming chat request waited %.2fs in the Lumi queue.", queued_seconds)

    def events():
        try:
            client = get_freellmapi_client()
            stream = client.chat.completions.create(
                model=FREELLMAPI_MODEL,
                messages=_build_messages(request),
                stream=True,
            )
            for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                token = getattr(delta, "content", None)
                if isinstance(token, str) and token:
                    yield "data: " + json.dumps({"token": token}, ensure_ascii=False) + "\n\n"
            yield "data: " + json.dumps({"done": True, "request_id": request.request_id}) + "\n\n"
        except RateLimitError:
            logger.warning("Streaming request hit provider rate limit.")
            yield "data: " + json.dumps({"error": "Provider AI sedang mencapai batas penggunaan. Tunggu sebentar lalu coba lagi."}, ensure_ascii=False) + "\n\n"
        except (APITimeoutError, APIConnectionError) as exc:
            logger.warning("Streaming connection issue: %s", type(exc).__name__)
            yield "data: " + json.dumps({"error": "Koneksi ke FreeLLMAPI terputus atau timeout."}, ensure_ascii=False) + "\n\n"
        except OpenAIError as exc:
            logger.exception("Streaming AI error: %s", type(exc).__name__)
            yield "data: " + json.dumps({"error": "FreeLLMAPI gagal memproses jawaban. Periksa log backend."}, ensure_ascii=False) + "\n\n"
        except Exception:
            logger.exception("Unexpected streaming error.")
            yield "data: " + json.dumps({"error": "Terjadi kesalahan internal saat streaming."}, ensure_ascii=False) + "\n\n"
        finally:
            REQUEST_GATE.release()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
