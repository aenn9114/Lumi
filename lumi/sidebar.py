from __future__ import annotations

import streamlit as st

from .state import clear_active_chat, create_new_chat


def render_sidebar() -> None:
    """Render Lumi's existing navigation and recent-conversation sidebar."""
    with st.sidebar:
        st.markdown(
            """
            <div class="lumi-brand">
              <div class="lumi-mark">✦</div>
              <div>
                <div class="lumi-brand-name">lumi</div>
                <div class="lumi-brand-caption">a space to think clearly</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button(
            "＋   Start a new chat",
            key="new_chat",
            use_container_width=True,
            type="primary",
        ):
            create_new_chat()
            st.rerun()

        st.markdown('<div class="section-label">Workspace</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="workspace-link"><span class="workspace-glyph">✦</span>'
            '<span>AI Assistant</span></div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="soon-link"><span>▤ &nbsp; Documents</span><span class="soon-pill">SOON</span></div>'
            '<div class="soon-link"><span>⌘ &nbsp; Study mode</span><span class="soon-pill">SOON</span></div>',
            unsafe_allow_html=True,
        )

        st.markdown('<div class="section-label">Recent conversations</div>', unsafe_allow_html=True)
        search = st.text_input(
            "Search conversations",
            placeholder="Find a conversation...",
            label_visibility="collapsed",
            key="lumi_search_chats",
        )

        recent = list(st.session_state.lumi_chats.items())[::-1]
        shown = 0
        for chat_id, chat in recent:
            title = chat["title"]
            if search and search.lower() not in title.lower():
                continue

            is_active = chat_id == st.session_state.lumi_active_chat
            label = ("✦  " if is_active else "   ") + title[:31]
            if st.button(label, key=f"chat_{chat_id}", use_container_width=True):
                st.session_state.lumi_active_chat = chat_id
                st.rerun()

            shown += 1
            if shown >= 12:
                break

        if shown == 0:
            st.caption("No conversations found." if search else "Your conversations will appear here.")

        st.markdown('<div class="section-label">Workspace settings</div>', unsafe_allow_html=True)
        with st.expander("⚙  Workspace settings", expanded=False):
            st.caption("Engine · Gemini / Groq / OpenRouter")
            if st.button("Clear current conversation", use_container_width=True):
                clear_active_chat()
                st.rerun()

        st.markdown(
            '<div class="sidebar-foot"><div class="sidebar-foot-row">'
            '<span><i class="local-dot"></i>Local workspace</span>'
            '<span> LUMI / 01 </span></div></div>',
            unsafe_allow_html=True,
        )
