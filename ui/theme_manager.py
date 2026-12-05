import logging
from dataclasses import asdict
from pathlib import Path
from string import Template

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QWidget

from core.utils.paths import resource_path
from ui.desktop_palette import desktop_palette


class _Stylesheet(Template):
    delimiter = "@"
    pattern = r"@(?:(?P<escaped>@)|(?P<named>[a-z_]+)@|\{(?P<braced>[a-z_]+)\}|(?P<invalid>))"


class ThemeManager:
    def __init__(self, app, base_path=None):
        self.app = app
        self.base_path = (
            resource_path("ui", "themes")
            if base_path is None
            else Path(base_path)
        )
        self._cache = {}
        self._composed = {}

    def apply_theme(self, theme_name: str):
        theme_name = "light" if theme_name == "light" else "dark"
        colors = desktop_palette(theme_name)
        if theme_name not in self._composed:
            base = self._read(self.base_path / "desktop.qss")
            self._composed[theme_name] = (
                _Stylesheet(base).substitute(
                    **asdict(colors),
                    arrow=(self.base_path / f"arrow-{theme_name}.svg").resolve().as_posix(),
                    carbon=(self.base_path / f"carbon-{theme_name}.svg").resolve().as_posix(),
                ) if base else self._read(self.base_path / f"{theme_name}.qss")
            )
        self.base_qss = self._composed[theme_name]
        self.current_theme = theme_name
        self.app.setProperty("vpadTheme", theme_name)

        # Supply consistent colors to native Qt controls and unstyled viewports.
        palette = QPalette(self.app.palette())
        for role, color in {
            "Window": colors.surface, "WindowText": colors.text, "Base": colors.inset,
            "AlternateBase": colors.surface, "Text": colors.text, "Button": colors.surface,
            "ButtonText": colors.text, "PlaceholderText": colors.muted,
            "Highlight": colors.selected, "HighlightedText": colors.text,
            "ToolTipBase": colors.surface, "ToolTipText": colors.text, "Link": colors.accent_text,
        }.items():
            palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
            palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors.disabled))
        self.app.setPalette(palette)
        self.app.setStyleSheet(self.base_qss)

        # Some rich cards own compact local stylesheets. Let those widgets
        # refresh their palettes whenever the application theme changes.
        for window in self.app.topLevelWidgets():
            for widget in (window, *window.findChildren(QWidget)):
                apply_widget_theme = getattr(widget, "apply_theme", None)
                if callable(apply_widget_theme):
                    try:
                        apply_widget_theme(theme_name)
                    except Exception:
                        logging.getLogger("vpadconnect.theme").exception(
                            "Could not apply %s theme to %s",
                            theme_name,
                            type(widget).__name__,
                        )

    def apply_component(self, component_name: str):
        """Append a component QSS (e.g. 'dashboard') to base and apply."""
        comp_path = self.base_path / "components" / f"{component_name}.qss"
        comp_qss = self._read(comp_path)
        composed = (self.base_qss or "") + "\n\n" + (comp_qss or "")
        self.app.setStyleSheet(composed)

    def clear_component(self):
        """Revert to base theme only."""
        self.app.setStyleSheet(self.base_qss or "")
        
    def _read(self, path):
        if path in self._cache:
            return self._cache[path]
        path = Path(path)
        if not path.exists():
            return ""
        with open(path, "r", encoding="utf-8") as f:
            txt = f.read()
        self._cache[path] = txt
        return txt
