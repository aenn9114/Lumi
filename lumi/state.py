from __future__ import annotations

import uuid
from datetime import datetime

import streamlit as st

MAX_FRONTEND_HISTORY_MESSAGES = 20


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
    """Call the multi-provider router directly; no FastAPI server required."""
    from .direct_backend import chat as direct_chat

    prompt = prompt.strip()
    if not prompt:
        return

    chat_state = st.session_state.lumi_chats[st.session_state.lumi_active_chat]
    chat_state["messages"].append({"role": "user", "content": prompt})
    if chat_state["title"] == "New conversation":
        chat_state["title"] = prompt.replace("\n", " ")[:38] or "New conversation"

    history = chat_state["messages"][:-1][-MAX_FRONTEND_HISTORY_MESSAGES:]
    try:
        result = direct_chat(prompt, history)
        reply = str(result.get("reply") or "Lumi tidak memberikan jawaban.")
        # The model response is complete before display. Reveal in small chunks
        # to retain the existing progressive visual effect in the chat UI.
        if on_token:
            for end in range(48, len(reply) + 48, 48):
                on_token(reply[:end])
        chat_state["messages"].append({"role": "assistant", "content": reply})
        st.session_state["lumi_last_provider"] = result.get("provider", "")
        st.session_state["lumi_last_model"] = result.get("model", "")
    except Exception as exc:
        message = str(exc).strip() or exc.__class__.__name__
        chat_state["messages"].append({
            "role": "assistant",
            "content": f"**Lumi belum dapat menjawab.**\n\n{message[:600]}",
        })
