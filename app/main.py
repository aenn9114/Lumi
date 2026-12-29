from __future__ import annotations

import json
import logging
import secrets
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

from .lumi_router import AllProvidersFailed, LumiRouter
from .settings import get_settings

settings = get_settings()
logging.basicConfig(level=settings.log_level.upper())
logger = logging.getLogger("lumi.backend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.router = LumiRouter(settings)
    yield
    await app.state.router.aclose()


app = FastAPI(
    title="Lumi API",
    version="1.0.0",
    description="Multi-provider AI backend with fallback and local embedding degradation.",
    lifespan=lifespan,
)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=30000)
    history: list[dict[str, Any]] | None = None
    system_prompt: str | None = Field(default=None, max_length=12000)
    task: str | None = None
    temperature: float = Field(default=0.4, ge=0.0, le=2.0)

    @field_validator("task")
    @classmethod
    def validate_task(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip().lower()
        if value not in {"fast", "chat", "code", "reasoning"}:
            raise ValueError("task harus fast, chat, code, atau reasoning")
        return value


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=128)
    dim: int = Field(default=384, ge=8, le=3072)


bearer_scheme = HTTPBearer(auto_error=False, scheme_name="LumiBearer")


async def require_access_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> None:
    token = settings.api_access_token
    if not token:
        return
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token diperlukan.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not secrets.compare_digest(credentials.credentials, token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token tidak valid.",
            headers={"WWW-Authenticate": "Bearer"},
        )


@app.get("/")
async def root():
    return {"service": "Lumi API", "status": "running", "docs": "/docs"}


@app.post("/api/chat", dependencies=[Depends(require_access_token)])
async def chat(payload: ChatRequest):
    router: LumiRouter = app.state.router
    try:
        result = await router.chat(
            message=payload.message,
            history=payload.history,
            system_prompt=payload.system_prompt,
            requested_task=payload.task,
            temperature=payload.temperature,
        )
        return {
            "reply": result.reply,
            "provider": result.provider,
            "model": result.model,
            "task": result.task,
            "errors": result.errors,
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AllProvidersFailed as exc:
        logger.warning("All providers failed: %s", exc.errors)
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Semua provider AI gagal atau belum dikonfigurasi.",
                "errors": exc.errors,
            },
        )
    except Exception:
        logger.exception("Unexpected /api/chat failure")
        raise HTTPException(status_code=500, detail="Internal server error")


@app.post("/api/chat/stream", dependencies=[Depends(require_access_token)])
async def chat_stream(payload: ChatRequest):
    """SSE-compatible chat endpoint for the Streamlit frontend.

    The current provider router returns a complete answer. This endpoint then
    emits that answer in UTF-8 chunks so the UI can reveal it progressively.
    It is progressive delivery, not provider-native token streaming.
    """
    router: LumiRouter = app.state.router
    try:
        result = await router.chat(
            message=payload.message,
            history=payload.history,
            system_prompt=payload.system_prompt,
            requested_task=payload.task,
            temperature=payload.temperature,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AllProvidersFailed as exc:
        logger.warning("All providers failed: %s", exc.errors)
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Semua provider AI gagal atau belum dikonfigurasi.",
                "errors": exc.errors,
            },
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected /api/chat/stream failure")
        raise HTTPException(status_code=500, detail="Internal server error") from exc

    async def event_stream():
        # Chunk by Unicode characters; never split a UTF-8 byte sequence.
        chunk_size = 36
        reply = result.reply
        for start in range(0, len(reply), chunk_size):
            event = {"token": reply[start:start + chunk_size]}
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        done = {
            "done": True,
            "provider": result.provider,
            "model": result.model,
            "task": result.task,
            "errors": result.errors,
        }
        yield f"data: {json.dumps(done, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/api/embed", dependencies=[Depends(require_access_token)])
async def embed(payload: EmbedRequest):
    router: LumiRouter = app.state.router
    try:
        return await router.embed_auto(payload.texts, dim=payload.dim)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        logger.exception("Unexpected /api/embed failure")
        raise HTTPException(status_code=500, detail="Embedding gagal.")


@app.get("/api/health", dependencies=[Depends(require_access_token)])
async def health():
    router: LumiRouter = app.state.router
    return await router.health()
