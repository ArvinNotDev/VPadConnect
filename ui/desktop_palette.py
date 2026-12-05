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
    "#0b1422", "#111d2d", "#16263a", "#101e30", "#2a4059", "#3b5875",
    "#edf5ff", "#a2b5ca", "#6d829a", "#1d344d", "#29445f", "#1b3e60",
    "#8bdcff", "#54c5f3", "#2478d4", "#328be9", "#1b62b6", "#c43c55",
    "#dc4d66", "#61d6aa", "#153f37", "#405b75",
)
LIGHT = DesktopPalette(
    "#f2f6fc", "#ffffff", "#ffffff", "#f2f6fb", "#dce5f0", "#c2d2e3",
    "#172b42", "#5b7189", "#91a1b3", "#eaf2fb", "#dceaf8", "#e1f1ff",
    "#145d9e", "#2d8bd0", "#216dc5", "#195caf", "#12498f", "#b93650",
    "#ce3e58", "#16835f", "#e2f5ed", "#899eb5",
)


def desktop_palette(theme_name: str | None = None) -> DesktopPalette:
    app = QApplication.instance()
    if theme_name is None and app is not None:
        theme_name = app.property("vpadTheme")
    return LIGHT if theme_name == "light" else DARK
