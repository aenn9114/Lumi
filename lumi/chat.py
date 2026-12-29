from __future__ import annotations

import html

import streamlit as st

from .state import ask_lumi
from .typing_audio import render_typing_audio


def _render_user_message(content: str) -> None:
    """Render a safe, right-aligned user bubble without Streamlit's default avatar."""
    safe_content = html.escape(content, quote=False).replace("\r\n", "\n").replace("\n", "<br>")
    st.markdown(
        f"""
        <div class="lumi-user-row">
          <div class="lumi-user-bubble">
            <div class="lumi-user-label">YOU</div>
            <div class="lumi-user-text">{safe_content}</div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_assistant_message(content: str) -> None:
    """Render Lumi's Markdown response in a theme-aware glass message panel."""
    with st.chat_message("assistant", avatar="✨"):
        st.markdown(
            """
            <div class="lumi-assistant-label">
              <span class="lumi-assistant-label-mark">✦</span>
              <span>LUMI</span>
              <span class="lumi-assistant-label-caption">AI ASSISTANT</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        # Keep Streamlit Markdown rendering for headings, lists, tables, and code blocks.
        st.markdown(content)


def render_chat() -> None:
    """Render the welcome screen or the active conversation and chat input."""
    active_id = st.session_state.lumi_active_chat
    active_chat = st.session_state.lumi_chats[active_id]
    messages = active_chat["messages"]

    # Typing sound controls are rendered in the sidebar and listen only to Lumi's chat input.
    render_typing_audio(
        is_dark=(st.session_state.lumi_theme != "Light"),
        accent_color="#9B7AE8" if st.session_state.lumi_theme != "Light" else "#B66F3F",
        accent_color_2="#55BFD0" if st.session_state.lumi_theme != "Light" else "#278F91",
    )

    # Theme marker drives the theme-specific background and switch styling.
    marker = (
        '<div class="lumi-theme-light" style="display:none" aria-hidden="true"></div>'
        if st.session_state.lumi_theme == "Light"
        else '<div class="lumi-theme-dark" style="display:none" aria-hidden="true"></div>'
    )
    st.markdown(marker, unsafe_allow_html=True)

    if not messages:
        st.markdown(
            """
            <div class="welcome">
              <div class="welcome-orbit">✦</div>
              <div class="welcome-kicker"><span class="kicker-line"></span> YOUR THOUGHTS, IN GOOD COMPANY <span class="kicker-line"></span></div>
              <h1>A little space for<br><span class="gradient-word">big ideas.</span></h1>
              <p class="welcome-subtitle">Bring a question, a half-formed thought, or a plan you've been meaning to start. We'll work through it together.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        safe_title = html.escape(active_chat["title"])
        st.markdown(
            '<div class="chat-heading">'
            '<div class="chat-heading-kicker">CURRENT CONVERSATION</div>'
            f'<div class="chat-heading-title">{safe_title}</div>'
            '</div>',
            unsafe_allow_html=True,
        )

        for message in messages:
            content = str(message.get("content", ""))
            if message.get("role") == "user":
                _render_user_message(content)
            else:
                _render_assistant_message(content)

    prompt = st.chat_input(
        "Message Lumi…  Share what's on your mind.",
        key="lumi_chat_input",
    )

    if not prompt and st.session_state.lumi_pending_prompt:
        prompt = st.session_state.lumi_pending_prompt
        st.session_state.lumi_pending_prompt = None

    if prompt and prompt.strip():
        # Keep the existing visual style while progressively revealing the
        # UTF-8 SSE chunks received from the FastAPI backend.
        with st.chat_message("assistant", avatar="✨"):
            st.markdown(
                """
                <div class="lumi-assistant-label">
                  <span class="lumi-assistant-label-mark">✦</span>
                  <span>LUMI</span>
                  <span class="lumi-assistant-label-caption">AI ASSISTANT</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            live_response = st.empty()
            ask_lumi(
                prompt.strip(),
                on_token=lambda partial: live_response.markdown(partial),
            )
        st.rerun()
