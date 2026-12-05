"""Tests that the tray exposes application actions, never connection inventories."""

from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _method_source(method_name: str) -> str:
    source = (ROOT / "ui" / "main_window.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    main_window = next(
        node for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "MainWindow"
    )
    method = next(
        node for node in main_window.body
        if isinstance(node, ast.FunctionDef) and node.name == method_name
    )
    return ast.get_source_segment(source, method) or ""


def test_tray_menu_contains_only_static_application_navigation():
    create_menu = _method_source("_create_tray_menu")
    refresh_menu = _method_source("_refresh_tray_menu")
    combined = create_menu + refresh_menu

    for forbidden in (
        "_tray_status_action",
        "_tray_status_separator",
        "controller_count",
        "web_count",
        "summary_counts",
        "tooltip_counts",
        "client_count",
        "mappers",
    ):
        assert forbidden not in combined

    assert "Show window" in create_menu
    assert "Hide window" in create_menu
    assert "Quit" in create_menu
    assert "self.tray_icon.setToolTip(self.WINDOW_TITLE)" in refresh_menu
