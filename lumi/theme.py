from __future__ import annotations

import base64
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSS_FILES = (
    "base.css",
    "layout_fixes.css",
    "chat_input.css",
    "scroll_dock.css",
    "theme_switch.css",
    "chat_conversation.css",
)
ASSETS_DIR = PROJECT_ROOT / "assets"

DARK_TOKENS = {
    "page": "#100F18",
    "sidebar": "rgba(15, 12, 25, .52)",
    "surface": "rgba(31, 27, 46, .48)",
    "surface_solid": "#1E1B2B",
    "surface2": "rgba(39, 33, 58, .48)",
    "surface3": "rgba(54, 46, 76, .52)",
    "text": "#F4F0FC",
    "muted": "#AAA3BC",
    "subtle": "#777087",
    "line": "rgba(225, 213, 255, .10)",
    "accent": "#B69BFF",
    "accent2": "#8BD8E5",
    "accent_bg": "rgba(182, 155, 255, .13)",
    "user": "rgba(83, 67, 119, .30)",
    "input": "rgba(27, 24, 41, .66)",
    "hover": "rgba(182, 155, 255, .09)",
    "shadow": "0 18px 55px rgba(0, 0, 0, .26)",
    "glow1": "rgba(124, 86, 211, .23)",
    "glow2": "rgba(74, 150, 170, .10)",
    "grid": "rgba(219, 207, 255, .025)",
}

LIGHT_TOKENS = {
    "page": "#FFF8EC",
    "sidebar": "rgba(255, 247, 229, .72)",
    "surface": "rgba(255, 252, 242, .62)",
    "surface_solid": "#FFFCF4",
    "surface2": "rgba(255, 250, 237, .56)",
    "surface3": "rgba(255, 239, 211, .62)",
    "text": "#3B3028",
    "muted": "#75665A",
    "subtle": "#9A8978",
    "line": "rgba(111, 77, 42, .15)",
    "accent": "#B66F3F",
    "accent2": "#278F91",
    "accent_bg": "rgba(205, 139, 78, .13)",
    "user": "rgba(250, 222, 184, .62)",
    "input": "rgba(255, 250, 238, .78)",
    "hover": "rgba(190, 126, 69, .09)",
    "shadow": "0 18px 55px rgba(112, 76, 40, .12)",
    "glow1": "rgba(255, 190, 112, .26)",
    "glow2": "rgba(108, 190, 184, .17)",
    "grid": "rgba(111, 77, 42, .035)",
}


def get_theme_tokens(theme: str) -> dict[str, str]:
    """Return the existing Midnight or Sunny theme tokens."""
    return dict(LIGHT_TOKENS if theme == "Light" else DARK_TOKENS)


def get_scene_base64(theme: str) -> str:
    """Load and encode the matching bundled landscape SVG."""
    filename = "sunny.svg" if theme == "Light" else "midnight.svg"
    svg_path = ASSETS_DIR / filename
    if not svg_path.is_file():
        raise FileNotFoundError(f"Lumi background asset not found: {svg_path}")
    svg = svg_path.read_text(encoding="utf-8")
    return base64.b64encode(svg.encode("utf-8")).decode("ascii")


def build_stylesheet(theme: str) -> str:
    """Build the stylesheet from ordered external CSS files and scene assets."""
    tokens = get_theme_tokens(theme)
    css_parts: list[str] = []
    for filename in CSS_FILES:
        css_path = PROJECT_ROOT / "styles" / filename
        if not css_path.is_file():
            raise FileNotFoundError(f"Lumi stylesheet not found: {css_path}")
        css_parts.append(css_path.read_text(encoding="utf-8"))
    css = "\n\n".join(css_parts)

    for key, value in tokens.items():
        css = css.replace(f"__LUMI_C_{key}__", value)

    css = css.replace("__LUMI_SCENE_B64__", get_scene_base64(theme))

    unresolved = [part for part in css.split() if "__LUMI_" in part]
    if unresolved:
        raise RuntimeError(f"Unresolved theme placeholders: {unresolved[:5]}")
    return css
