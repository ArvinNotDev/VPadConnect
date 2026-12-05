"""Semantic desktop colors shared by the Qt stylesheet and custom widgets."""
from dataclasses import dataclass

from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class DesktopPalette:
    canvas: str
    chrome: str
    surface: str
    inset: str
    border: str
    control_border: str
    text: str
    muted: str
    disabled: str
    hover: str
    pressed: str
    selected: str
    accent_text: str
    focus: str
    primary: str
    primary_hover: str
    primary_pressed: str
    danger: str
    danger_hover: str
    success: str
    success_fill: str
    scroll: str


DARK = DesktopPalette(
    "#111821", "#151e29", "#1a2532", "#141e2a", "#324155", "#43546a",
    "#f0f5fc", "#b1c0d2", "#8292a6", "#243449", "#2b4058", "#263d5c",
    "#c0dcff", "#92c2ff", "#225fb3", "#286cc3", "#1c5097", "#a02f44",
    "#b8354b", "#92e6bf", "#203c37", "#52667e",
)
LIGHT = DesktopPalette(
    "#edf1f7", "#f7f9fc", "#ffffff", "#f2f6fb", "#d2dce9", "#aabbd0",
    "#192a40", "#4c6079", "#64758a", "#e7effa", "#d9e7f7", "#e0ebfb",
    "#164a88", "#245fbe", "#245fbe", "#2155aa", "#194583", "#a02f44",
    "#b8354b", "#146245", "#dff4e9", "#8194ae",
)


def desktop_palette(theme_name: str | None = None) -> DesktopPalette:
    app = QApplication.instance()
    if theme_name is None and app is not None:
        theme_name = app.property("vpadTheme")
    return LIGHT if theme_name == "light" else DARK
