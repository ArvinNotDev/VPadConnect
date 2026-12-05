"""Semantic desktop colors shared by the Qt stylesheet and custom widgets."""
from dataclasses import dataclass, replace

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


_ACCENT_PALETTES = {
    "cyan": {
        "dark": {
            "accent_text": "#62D8EF", "focus": "#27B9D4", "primary": "#138EA7",
            "primary_hover": "#1AA5BE", "primary_pressed": "#0E7187", "selected": "#153C4B",
        },
        "light": {
            "accent_text": "#086C82", "focus": "#1599B5", "primary": "#087F9B",
            "primary_hover": "#0A7189", "primary_pressed": "#075A6F", "selected": "#DDF5FA",
        },
    },
    "violet": {
        "dark": {
            "accent_text": "#C1A6FF", "focus": "#9C7AFF", "primary": "#7952D6",
            "primary_hover": "#8D66E9", "primary_pressed": "#6842BE", "selected": "#352852",
        },
        "light": {
            "accent_text": "#6541A5", "focus": "#8058CF", "primary": "#6943B2",
            "primary_hover": "#59369F", "primary_pressed": "#482B83", "selected": "#EEE7FB",
        },
    },
    "emerald": {
        "dark": {
            "accent_text": "#79E0B0", "focus": "#35C88A", "primary": "#16845B",
            "primary_hover": "#219B6E", "primary_pressed": "#116D4B", "selected": "#183E33",
        },
        "light": {
            "accent_text": "#126B48", "focus": "#1A9363", "primary": "#147A52",
            "primary_hover": "#0F6945", "primary_pressed": "#0C5638", "selected": "#E1F5EA",
        },
    },
    "rose": {
        "dark": {
            "accent_text": "#FFA0B2", "focus": "#F17891", "primary": "#C94D6B",
            "primary_hover": "#DB607C", "primary_pressed": "#AF3D5A", "selected": "#482637",
        },
        "light": {
            "accent_text": "#A62D50", "focus": "#C34364", "primary": "#B53B5C",
            "primary_hover": "#9F2E4D", "primary_pressed": "#822440", "selected": "#FBE7ED",
        },
    },
}


def desktop_palette(theme_name: str | None = None) -> DesktopPalette:
    app = QApplication.instance()
    if theme_name is None and app is not None:
        theme_name = app.property("vpadTheme")
    is_light = theme_name == "light"
    palette = LIGHT if is_light else DARK

    accent = app.property("uiAccent") if app is not None else "blue"
    accent_values = _ACCENT_PALETTES.get(str(accent).lower(), {}).get(
        "light" if is_light else "dark"
    )
    if accent_values:
        palette = replace(palette, **accent_values)

    high_contrast = bool(app.property("uiHighContrast")) if app is not None else False
    if high_contrast:
        palette = replace(
            palette,
            border="#496783" if not is_light else "#A9B9CB",
            control_border="#6D8BA8" if not is_light else "#8298B0",
            muted="#B7C7D9" if not is_light else "#415A75",
        )
    return palette
