from __future__ import annotations

import streamlit as st

from lumi.chat import render_chat
from lumi.sidebar import render_sidebar
from lumi.state import initialize_session_state, toggle_lumi_theme
from lumi.theme import build_stylesheet


# ------------------------------------------------------------
# LUMI — THE QUIET ORBIT
# Modular Streamlit frontend + existing FastAPI / FreeLLMAPI backend
# ------------------------------------------------------------

st.set_page_config(
    page_title="Lumi — Your AI Space",
    page_icon="✦",
    layout="wide",
    initial_sidebar_state="expanded",
)

# One canonical theme value controls both the icon and all theme tokens.
initialize_session_state()
theme_icon = "☀" if st.session_state.lumi_theme == "Light" else "☾"
st.button(
    theme_icon,
    key="lumi_theme_switch",
    type="secondary",
    on_click=toggle_lumi_theme,
)

# Load the external stylesheet and matching bundled landscape SVG.
st.markdown(
    f"<style>{build_stylesheet(st.session_state.lumi_theme)}</style>",
    unsafe_allow_html=True,
)

render_sidebar()
render_chat()
