from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from datetime import datetime

import requests
import streamlit as st
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

API_URL = os.getenv(
    "LUMI_BACKEND_URL",
    "http://127.0.0.1:8000/api/chat",
).strip()
API_ACCESS_TOKEN = os.getenv("API_ACCESS_TOKEN", "").strip()
# Keep the browser-side timeout longer than the backend's worst configured
# queue + retry window. An explicit .env value still takes precedence.
_BACKEND_AI_TIMEOUT = max(1.0, float(os.getenv("LUMI_AI_TIMEOUT", "90")))
_BACKEND_MAX_ATTEMPTS = max(1, int(os.getenv("LUMI_AI_MAX_ATTEMPTS", "3")))
_BACKEND_QUEUE_WAIT = max(1.0, float(os.getenv("LUMI_QUEUE_WAIT_TIMEOUT", "60")))
_DEFAULT_FRONTEND_TIMEOUT = max(360.0, _BACKEND_AI_TIMEOUT * _BACKEND_MAX_ATTEMPTS + _BACKEND_QUEUE_WAIT + 30.0)
API_TIMEOUT_SECONDS = float(
    os.getenv("LUMI_FRONTEND_TIMEOUT", str(_DEFAULT_FRONTEND_TIMEOUT))
)
MAX_FRONTEND_HISTORY_MESSAGES = int(os.getenv("LUMI_MAX_HISTORY_MESSAGES", "20"))


def initialize_session_state() -> None:
    """Initialize Lumi state while migrating older theme names safely."""
    if "lumi_theme" not in st.session_state:
        legacy_theme = (
            st.session_state.get("lumi_theme_main")
            or st.session_state.get("theme_choice")
        )
        if legacy_theme in {"Midnight", "Dark"}:
            st.session_state.lumi_theme = "Dark"
        elif legacy_theme in {"Sunny", "Light"}:
            st.session_state.lumi_theme = "Light"
        else:
            st.session_state.lumi_theme = "Dark"
    else:
        st.session_state.lumi_theme = {
            "Midnight": "Dark",
            "Sunny": "Light",
        }.get(st.session_state.lumi_theme, st.session_state.lumi_theme)

    if "lumi_chats" not in st.session_state:
        first_chat_id = uuid.uuid4().hex[:8]
        st.session_state.lumi_chats = {
            first_chat_id: {
                "title": "New conversation",
                "messages": [],
                "created": datetime.now().isoformat(),
            }
        }
        st.session_state.lumi_active_chat = first_chat_id

    chats = st.session_state.lumi_chats
    if not chats:
        first_chat_id = uuid.uuid4().hex[:8]
        chats[first_chat_id] = {
            "title": "New conversation",
            "messages": [],
            "created": datetime.now().isoformat(),
        }
        st.session_state.lumi_active_chat = first_chat_id

    if (
        "lumi_active_chat" not in st.session_state
        or st.session_state.lumi_active_chat not in chats
    ):
        st.session_state.lumi_active_chat = next(iter(chats))

    if "lumi_pending_prompt" not in st.session_state:
        st.session_state.lumi_pending_prompt = None


def toggle_lumi_theme() -> None:
    """Native Streamlit callback for the icon-only theme switch."""
    current_theme = st.session_state.get("lumi_theme", "Dark")
    st.session_state.lumi_theme = "Light" if current_theme == "Dark" else "Dark"


def create_new_chat() -> None:
    chat_id = uuid.uuid4().hex[:8]
    st.session_state.lumi_chats[chat_id] = {
        "title": "New conversation",
        "messages": [],
        "created": datetime.now().isoformat(),
    }
    st.session_state.lumi_active_chat = chat_id


def clear_active_chat() -> None:
    chat = st.session_state.lumi_chats[st.session_state.lumi_active_chat]
    chat["messages"] = []
    chat["title"] = "New conversation"


def ask_lumi(prompt: str, on_token=None) -> None:
    """Send a prompt and progressively deliver streamed tokens to the UI."""
    prompt = prompt.strip()
    if not prompt:
        return

    chat = st.session_state.lumi_chats[st.session_state.lumi_active_chat]
    chat["messages"].append({"role": "user", "content": prompt})
    if chat["title"] == "New conversation":
        chat["title"] = prompt.replace("\n", " ")[:38] or "New conversation"

    history = chat["messages"][:-1][-MAX_FRONTEND_HISTORY_MESSAGES:]
    request_id = uuid.uuid4().hex
    stream_url = API_URL.rstrip("/")
    if stream_url.endswith("/api/chat"):
        stream_url += "/stream"
    elif not stream_url.endswith("/api/chat/stream"):
        stream_url = stream_url.rstrip("/") + "/api/chat/stream"

    chunks: list[str] = []
    try:
        headers = {
            "X-Request-ID": request_id,
            "Accept": "text/event-stream",
        }
        if API_ACCESS_TOKEN:
            headers["Authorization"] = f"Bearer {API_ACCESS_TOKEN}"

        with requests.post(
            stream_url,
            json={"message": prompt, "history": history, "request_id": request_id},
            headers=headers,
            timeout=(10, API_TIMEOUT_SECONDS),
            stream=True,
        ) as response:
            response.raise_for_status()
            # Decode each SSE line explicitly as UTF-8 to preserve emoji and
            # non-ASCII punctuation regardless of the Windows console locale.
            for raw_line in response.iter_lines(decode_unicode=False):
                if not raw_line:
                    continue
                try:
                    line = raw_line.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise RuntimeError("Respons backend bukan UTF-8 yang valid.") from exc
                if not line.startswith("data:"):
                    continue
                try:
                    event = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                if event.get("error"):
                    raise RuntimeError(event["error"])
                token = event.get("token")
                if isinstance(token, str) and token:
                    chunks.append(token)
                    if on_token:
                        on_token("".join(chunks))
                if event.get("done"):
                    break

        reply = "".join(chunks).strip() or "Lumi tidak memberikan jawaban."
        chat["messages"].append({"role": "assistant", "content": reply})

    except requests.exceptions.ConnectionError:
        chat["messages"].append({"role": "assistant", "content": "**Backend Lumi belum terhubung.**\n\nPastikan FastAPI dan FreeLLMAPI aktif."})
    except requests.exceptions.Timeout:
        chat["messages"].append({"role": "assistant", "content": "**Permintaan Lumi melewati batas waktu.**\n\nCoba lagi sebentar."})
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "?"
        chat["messages"].append({"role": "assistant", "content": f"**Lumi mengalami kendala (HTTP {status}).**\n\nPeriksa antrean dan log backend."})
    except RuntimeError as exc:
        chat["messages"].append({"role": "assistant", "content": f"**Lumi belum dapat menjawab.**\n\n{exc}"})
    except requests.exceptions.RequestException as exc:
        chat["messages"].append({"role": "assistant", "content": f"Terjadi kesalahan koneksi: `{str(exc)[:300]}`"})
