import sys
from typing import Optional, List, Tuple

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QComboBox,
    QPushButton,
    QGroupBox,
    QSpacerItem,
    QSizePolicy,
    QDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QFrame,
    QStackedWidget,
)

from core import emulator
from ui.animations import AnimatedDialog
from ui.i18n import current_language, tr
from ui.desktop_palette import desktop_palette
from ui.icons import icon


class PressTwoButtonsAtTheSameTime(AnimatedDialog):
    """
    Dialog for capturing a hotkey combination consisting of exactly two buttons.

    Logic:
    - Continuously monitor controller state via `instance._last_monitor`.
    - When exactly two buttons are pressed, the combination is locked.
    - After locking, Apply/Redo become enabled.
    - Result:
        selected_buttons : list[str] (e.g. ["A", "UP"])
        binary_string    : str      (bitmask for pressed buttons)
    """

    def __init__(self, instance):
        super().__init__()

        self.instance = instance

        self.selected_buttons: List[str] = []
        self.binary_string: Optional[str] = None

        self._locked: bool = False
        self._locked_buttons: List[str] = []
        self._locked_indices: List[int] = []

        self.setWindowTitle("Press Hotkey Combination")
        self.resize(520, 380)

        self._theme = "dark"


        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 18, 20, 18)
        main_layout.setSpacing(10)

        title_label = QLabel("Define Hotkey Combination")
        title_label.setObjectName("TitleLabel")
        title_label.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(title_label)

        step_label = QLabel("Press exactly two buttons on your controller at the same time.")
        step_label.setObjectName("StepLabel")
        step_label.setAlignment(Qt.AlignCenter)
        step_label.setWordWrap(True)
        main_layout.addWidget(step_label)

        outer_frame = QFrame()
        outer_frame.setObjectName("OuterFrame")
        outer_layout = QVBoxLayout(outer_frame)
        outer_layout.setContentsMargins(8, 8, 8, 8)
        outer_layout.setSpacing(6)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        outer_layout.addLayout(grid)

        self.lbl_a = QLabel("A")
        self.lbl_b = QLabel("B")
        self.lbl_x = QLabel("X")
        self.lbl_y = QLabel("Y")

        self.lbl_lb = QLabel("LB")
        self.lbl_rb = QLabel("RB")

        self.lbl_up = QLabel("↑")
        self.lbl_down = QLabel("↓")
        self.lbl_left = QLabel("←")
        self.lbl_right = QLabel("→")

        self.lbl_start = QLabel("START")
        self.lbl_back = QLabel("BACK")

        self.lbl_l3 = QLabel("L3")
        self.lbl_r3 = QLabel("R3")

        self.button_widgets = [
            self.lbl_a, self.lbl_b, self.lbl_x, self.lbl_y,
            self.lbl_lb, self.lbl_rb,
            self.lbl_up, self.lbl_down, self.lbl_left, self.lbl_right,
            self.lbl_start, self.lbl_back,
            self.lbl_l3, self.lbl_r3,
        ]

        for w in self.button_widgets:
            w.setAlignment(Qt.AlignCenter)
            w.setMinimumWidth(40)
            w.setMinimumHeight(28)
            w.setStyleSheet("""
                background:#444;
                color:white;
                border-radius:6px;
                padding:4px 8px;
            """)

        grid.addWidget(self.lbl_up,    1, 1, Qt.AlignCenter)
        grid.addWidget(self.lbl_left,  2, 0, Qt.AlignCenter)
        grid.addWidget(self.lbl_right, 2, 2, Qt.AlignCenter)
        grid.addWidget(self.lbl_down,  3, 1, Qt.AlignCenter)

        grid.addWidget(self.lbl_back,  2, 3, Qt.AlignCenter)
        grid.addWidget(self.lbl_start, 2, 4, Qt.AlignCenter)

        grid.addWidget(self.lbl_y, 1, 6, Qt.AlignCenter)
        grid.addWidget(self.lbl_x, 2, 5, Qt.AlignCenter)
        grid.addWidget(self.lbl_b, 2, 7, Qt.AlignCenter)
        grid.addWidget(self.lbl_a, 3, 6, Qt.AlignCenter)

        grid.addWidget(self.lbl_lb, 0, 2, Qt.AlignLeft)
        grid.addWidget(self.lbl_rb, 0, 5, Qt.AlignRight)

        grid.addWidget(self.lbl_l3, 5, 0, Qt.AlignLeft)
        grid.addWidget(self.lbl_r3, 5, 6, Qt.AlignRight)

        main_layout.addWidget(outer_frame)

        self.pressed_label = QLabel("No buttons pressed")
        self.pressed_label.setObjectName("PressedLabel")
        self.pressed_label.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(self.pressed_label)

        self.status_label = QLabel("0 buttons pressed")
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setAlignment(Qt.AlignCenter)
        main_layout.addWidget(self.status_label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.redo_btn = QPushButton("Redo")
        self.apply_btn = QPushButton("Apply")

        self.redo_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)

        self.redo_btn.clicked.connect(self.on_redo)
        self.apply_btn.clicked.connect(self.on_apply)

        btn_layout.addWidget(self.redo_btn)
        btn_layout.addWidget(self.apply_btn)
        btn_layout.addStretch()
        main_layout.addLayout(btn_layout)

        self.button_map = [
            ("A", self.lbl_a),         # 0
            ("B", self.lbl_b),         # 1
            ("Y", self.lbl_y),         # 2
            ("X", self.lbl_x),         # 3
            ("START", self.lbl_start), # 4
            ("BACK", self.lbl_back),   # 5
            ("R3", self.lbl_r3),       # 6
            ("L3", self.lbl_l3),       # 7
            ("UP", self.lbl_up),       # 8
            ("DOWN", self.lbl_down),   # 9
            ("RIGHT", self.lbl_right), # 10
            ("LEFT", self.lbl_left),   # 11
            ("RB", self.lbl_rb),       # 12
            ("LB", self.lbl_lb),       # 13
        ]

        self.instance.is_monitoring = True
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_view)
        self.timer.start(30)
        self.apply_theme()

    def apply_theme(self, theme_name: str | None = None) -> None:
        app = QApplication.instance()
        self._theme = theme_name or (
            app.property("vpadTheme") if app is not None else "dark"
        )
        light = self._theme == "light"
        background = "#f3f6fc" if light else "#2b2b2b"
        text = "#263650" if light else "#f0f0f0"
        muted = "#667892" if light else "#bbbbbb"
        panel = "#ffffff" if light else "#2b2b2b"
        border = "#d2deed" if light else "#555555"
        button_bg = "#e7eef8" if light else "#444444"
        button_text = "#344c6b" if light else "#ffffff"
        hover = "#dbe9f8" if light else "#555555"
        self.setStyleSheet(f"""
            QDialog {{ background:{background}; }}
            QLabel {{ color:{text}; font-size:12px; }}
            QLabel#TitleLabel {{ font-size:16px; font-weight:bold; }}
            QLabel#StepLabel {{ font-size:13px; }}
            QLabel#PressedLabel {{ font-size:18px; font-weight:bold; color:#16835d; }}
            QLabel#StatusLabel {{ font-size:11px; color:{muted}; }}
            QPushButton {{
                background:{button_bg}; color:{button_text};
                border:1px solid {border}; border-radius:7px; padding:6px 14px;
            }}
            QPushButton:hover:enabled {{ background:{hover}; }}
            QPushButton:disabled {{
                background:{'#edf1f6' if light else '#333333'};
                color:{'#8795a9' if light else '#777777'};
                border:1px solid {border};
            }}
            QFrame#OuterFrame {{ background:{panel}; border:1px solid {border}; border-radius:8px; }}
        """)
        for _name, label in self.button_map:
            self._set_pressed_style(label, bool(getattr(label, "_vpad_pressed", False)))

    def _set_pressed_style(self, label: QLabel, pressed: bool) -> None:
        """
        Apply visual state to a button label.

        :param label: QLabel representing the button.
        :param pressed: True if the button should be shown as pressed.
        """
        label._vpad_pressed = bool(pressed)
        light = getattr(self, "_theme", "dark") == "light"
        background = "#bdebd1" if light else "#2ecc71"
        text = "#155b3d" if light else "#000000"
        border = "#4f9a72" if light else "#2ecc71"
        idle_background = "#e6edf7" if light else "#444444"
        idle_text = "#425773" if light else "#ffffff"
        idle_border = "#c2d0e2" if light else "#555555"
        label.setStyleSheet(
            f"background:{background if pressed else idle_background}; "
            f"color:{text if pressed else idle_text}; "
            f"border:1px solid {border if pressed else idle_border}; "
            "border-radius:6px; padding:4px 8px;"
        )

    def _render_locked_state(self) -> None:
        """
        Render labels according to the locked combination, ignoring live input.
        """
        for idx, (_, label) in enumerate(self.button_map):
            self._set_pressed_style(label, idx in self._locked_indices)

        if self._locked_buttons:
            self.pressed_label.setText(" + ".join(self._locked_buttons))
            self.status_label.setText(tr("Combination locked - click Apply or Redo", current_language()))
        else:
            self.pressed_label.setText(tr("No buttons pressed", current_language()))
            self.status_label.setText(tr("0 buttons pressed", current_language()))

    def update_view(self) -> None:
        """
        Poll controller state, update UI, and lock combo when exactly two buttons are pressed.
        """
        if self._locked:
            self._render_locked_state()
            return

        try:
            data = getattr(self.instance, "_last_monitor", None)
            if not data:
                return

            binary = data[0]
            if len(binary) < len(self.button_map):
                binary = binary.ljust(len(self.button_map), "0")

            current_pressed: List[str] = []
            current_indices: List[int] = []

            for idx, (name, label) in enumerate(self.button_map):
                pressed = binary[idx] == "1"
                self._set_pressed_style(label, pressed)
                if pressed:
                    current_pressed.append(name)
                    current_indices.append(idx)

            if current_pressed:
                self.pressed_label.setText(" + ".join(current_pressed))
            else:
                self.pressed_label.setText(tr("No buttons pressed", current_language()))

            count = len(current_pressed)

            if count == 0:
                self.status_label.setText(tr("0 buttons pressed", current_language()))
            elif count == 1:
                self.status_label.setText(tr("1 button pressed - press one more", current_language()))
            elif count == 2:
                self.status_label.setText(tr("2 buttons detected - releasing will keep this combo", current_language()))

                self._locked = True
                self._locked_buttons = current_pressed[:]
                self._locked_indices = current_indices[:]
                self.selected_buttons = current_pressed[:]

                bits = ["0"] * len(self.button_map)
                for idx in current_indices:
                    bits[idx] = "1"
                self.binary_string = "".join(bits)

                self.apply_btn.setEnabled(True)
                self.redo_btn.setEnabled(True)
            else:
                self.status_label.setText(
                    tr("{count} buttons pressed - release until only two remain", current_language()).format(count=count)
                )

            if not self._locked:
                self.selected_buttons = []
                self.binary_string = None
                self.apply_btn.setEnabled(False)
                self.redo_btn.setEnabled(False)

        except Exception:
            # Keep UI responsive even if monitoring fails.
            pass

    def on_redo(self) -> None:
        """
        Clear locked combination and resume live monitoring.
        """
        self._locked = False
        self._locked_buttons = []
        self._locked_indices = []
        self.selected_buttons = []
        self.binary_string = None

        for _, label in self.button_map:
            self._set_pressed_style(label, False)

        self.pressed_label.setText(tr("No buttons pressed", current_language()))
        self.status_label.setText(tr("0 buttons pressed", current_language()))

        self.apply_btn.setEnabled(False)
        self.redo_btn.setEnabled(False)

    def on_apply(self) -> None:
        """
        Confirm the current locked combination and close dialog.
        """
        if self._locked and len(self.selected_buttons) == 2 and self.binary_string:
            print(
                f"Buttons selected for hotkey: "
                f"{self.selected_buttons[0]} + {self.selected_buttons[1]} "
                f"({self.binary_string})"
            )
            self.accept()

    def closeEvent(self, event) -> None:
        """
        Stop monitoring when dialog is closed.
        """
        self.instance.is_monitoring = False
        self.timer.stop()
        super().closeEvent(event)


def _hotkey_records(manager) -> list[tuple[str, str, list[str]]]:
    """Return normalized (binary pattern, action, pressed buttons) mappings."""
    raw_items = manager.list_hotkeys()
    entries = list(raw_items.items()) if isinstance(raw_items, dict) else list(raw_items or [])
    button_order = list(
        getattr(
            manager,
            "buttons_layout",
            ["a", "b", "y", "x", "start", "back", "r3", "l3",
             "up", "down", "right", "left", "rb", "lb"],
        )
    )
    display_names = {
        "up": "D-Pad Up", "down": "D-Pad Down",
        "left": "D-Pad Left", "right": "D-Pad Right",
        "start": "Start", "back": "Back",
        "r3": "R3", "l3": "L3", "rb": "RB", "lb": "LB",
    }
    records = []
    for entry in entries:
        if isinstance(entry, tuple) and len(entry) >= 2:
            pattern, payload = entry[0], entry[1]
        elif isinstance(entry, dict):
            pattern = entry.get("binary") or entry.get("combo") or ""
            payload = entry
        else:
            continue

        if isinstance(payload, dict):
            action = payload.get("function") or payload.get("action") or payload.get("func") or ""
            pressed = payload.get("pressed") or []
        else:
            action, pressed = payload or "", []

        pattern = pattern.decode("ascii", errors="ignore") if isinstance(pattern, (bytes, bytearray)) else str(pattern)
        action = str(action).strip()
        if not action:
            continue
        if not pressed and pattern and all(bit in "01" for bit in pattern):
            pressed = [
                button_order[index]
                for index, bit in enumerate(pattern)
                if bit == "1" and index < len(button_order)
            ]

        labels = []
        for button in pressed:
            key = str(button).strip().lower()
            labels.append(display_names.get(key, key.upper()))
        records.append((pattern, action, labels))
    return sorted(records, key=lambda record: (record[1].casefold(), record[2]))


class _HotkeyMappingRow(QFrame):
    """Compact mapping card used by both the Hotkeys overview and editor."""

    def __init__(self, action: str, buttons: list[str], on_remove=None, parent=None):
        super().__init__(parent)
        self.setObjectName("hotkeyMappingRow")
        self.setMinimumHeight(48)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(12)

        self.action_label = QLabel(action)
        self.action_label.setObjectName("hotkeyMappingAction")
        self.action_label.setMinimumWidth(110)
        layout.addWidget(self.action_label, 1)

        self.combo_label = QLabel("  +  ".join(buttons) if buttons else "—")
        self.combo_label.setObjectName("hotkeyMappingCombo")
        self.combo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.combo_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.combo_label)

        self.remove_button = None
        if on_remove is not None:
            self.remove_button = QPushButton("×")
            self.remove_button.setObjectName("hotkeyInlineRemoveButton")
            self.remove_button.setToolTip(tr("Remove shortcut", current_language()))
            self.remove_button.setAccessibleName(tr("Remove shortcut", current_language()))
            self.remove_button.setFixedSize(30, 30)
            self.remove_button.clicked.connect(on_remove)
            layout.addWidget(self.remove_button)


class HotkeyDialog(AnimatedDialog):
    """Manage shared hotkey mappings for one connected emulated controller."""

    def __init__(self, instance, name: str, hotkey):
        super().__init__()
        self.instance = instance
        self.controller_name = name
        self.hotkey = hotkey
        self._language = current_language()

        self.setObjectName("hotkeyEditorDialog")
        self.setWindowTitle(f"Hotkey Settings · {name}")
        self.setMinimumSize(800, 520)
        self.resize(900, 590)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)

        heading = QLabel(f"Hotkey settings · {name}")
        heading.setObjectName("hotkeyEditorTitle")
        root.addWidget(heading)

        description = QLabel(
            "Assign controller button combinations to media actions. "
            "These mappings are shared across connected controllers."
        )
        description.setObjectName("hotkeyEditorSubtitle")
        description.setWordWrap(True)
        root.addWidget(description)

        content = QHBoxLayout()
        content.setSpacing(12)
        root.addLayout(content, 1)

        capture_card = QFrame()
        capture_card.setObjectName("hotkeyEditorCard")
        capture_card.setMinimumWidth(235)
        capture_layout = QVBoxLayout(capture_card)
        capture_layout.setContentsMargins(15, 15, 15, 15)
        capture_layout.setSpacing(11)

        capture_title = QLabel("Create a shortcut")
        capture_title.setObjectName("hotkeyPanelTitle")
        capture_layout.addWidget(capture_title)

        capture_description = QLabel(
            "Choose the action, then press exactly two buttons on the controller."
        )
        capture_description.setObjectName("hotkeyPanelSubtitle")
        capture_description.setWordWrap(True)
        capture_layout.addWidget(capture_description)

        self.hotkey_combo = QComboBox()
        self.hotkey_combo.setObjectName("hotkeyActionCombo")
        self.hotkey_combo.setMinimumHeight(38)
        actions = getattr(
            hotkey,
            "function_choices",
            ["volume up", "volume down", "volume mute",
             "play/pause media", "next track", "previous track"],
        )
        for action in actions:
            self.hotkey_combo.addItem(tr(str(action), self._language), str(action))
        capture_layout.addWidget(self.hotkey_combo)

        self.add_button = QPushButton("Capture combination")
        self.add_button.setObjectName("hotkeyCaptureButton")
        self.add_button.setProperty("uiRole", "primary")
        self.add_button.setMinimumHeight(40)
        self.add_button.setIcon(icon("plus", "#ffffff"))
        self.add_button.clicked.connect(self.on_add_hotkey_clicked)
        capture_layout.addWidget(self.add_button)

        capture_hint = QLabel(
            "The combination is locked after two simultaneous button presses. "
            "You can retry before saving."
        )
        capture_hint.setObjectName("hotkeyPanelHint")
        capture_hint.setWordWrap(True)
        capture_layout.addWidget(capture_hint)
        capture_layout.addStretch(1)
        content.addWidget(capture_card, 0)

        mapping_card = QFrame()
        mapping_card.setObjectName("hotkeyEditorCard")
        mapping_layout = QVBoxLayout(mapping_card)
        mapping_layout.setContentsMargins(15, 15, 15, 15)
        mapping_layout.setSpacing(9)

        mapping_heading = QHBoxLayout()
        mapping_title = QLabel("Assigned shortcuts")
        mapping_title.setObjectName("hotkeyPanelTitle")
        mapping_heading.addWidget(mapping_title)
        mapping_heading.addStretch(1)
        self.mapping_count_label = QLabel()
        self.mapping_count_label.setObjectName("hotkeyMappingCount")
        mapping_heading.addWidget(self.mapping_count_label)
        mapping_layout.addLayout(mapping_heading)

        mapping_description = QLabel(
            "Select a row to remove one shortcut, or clear every shortcut for the selected action."
        )
        mapping_description.setObjectName("hotkeyPanelSubtitle")
        mapping_description.setWordWrap(True)
        mapping_layout.addWidget(mapping_description)

        self.hotkey_list = QListWidget()
        self.hotkey_list.setObjectName("hotkeyEditorList")
        self.hotkey_list.setSpacing(6)
        self.hotkey_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        mapping_layout.addWidget(self.hotkey_list, 1)

        mapping_actions = QHBoxLayout()
        mapping_actions.setSpacing(8)
        self.delete_button = QPushButton("Remove selected")
        self.delete_button.setObjectName("hotkeyRemoveButton")
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(self.on_delete_hotkey_clicked)
        mapping_actions.addWidget(self.delete_button)

        self.clear_action_button = QPushButton("Clear action")
        self.clear_action_button.setObjectName("hotkeyClearActionButton")
        self.clear_action_button.clicked.connect(self.on_clear_action_clicked)
        mapping_actions.addWidget(self.clear_action_button)
        mapping_layout.addLayout(mapping_actions)

        content.addWidget(mapping_card, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.close_button = QPushButton("Done")
        self.close_button.setObjectName("hotkeyDoneButton")
        self.close_button.setMinimumWidth(110)
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        root.addLayout(footer)

        self.hotkey_list.currentItemChanged.connect(
            lambda _current, _previous: self._update_editor_actions()
        )
        self.hotkey_combo.currentIndexChanged.connect(
            lambda _index: self._update_editor_actions()
        )
        self.refresh_hotkey_list()
        self.apply_theme()

    def apply_theme(self, theme_name: str | None = None) -> None:
        palette = desktop_palette(theme_name)
        self.setStyleSheet(f"""
            QDialog#hotkeyEditorDialog {{
                background: {palette.canvas};
                color: {palette.text};
            }}
            QLabel#hotkeyEditorTitle {{
                color: {palette.text};
                font-size: 19px;
                font-weight: 750;
            }}
            QLabel#hotkeyEditorSubtitle,
            QLabel#hotkeyPanelSubtitle,
            QLabel#hotkeyPanelHint {{
                color: {palette.muted};
                font-size: 11px;
            }}
            QFrame#hotkeyEditorCard {{
                background: {palette.surface};
                border: 1px solid {palette.border};
                border-radius: 12px;
            }}
            QLabel#hotkeyPanelTitle {{
                color: {palette.text};
                font-size: 14px;
                font-weight: 700;
            }}
            QLabel#hotkeyMappingCount {{
                color: {palette.accent_text};
                background: {palette.inset};
                border: 1px solid {palette.border};
                border-radius: 9px;
                padding: 4px 8px;
                font-weight: 650;
            }}
            QComboBox#hotkeyActionCombo,
            QListWidget#hotkeyEditorList {{
                background: {palette.inset};
                color: {palette.text};
                border: 1px solid {palette.border};
                border-radius: 8px;
                padding: 6px;
            }}
            QListWidget#hotkeyEditorList::item {{
                background: {palette.surface};
                border: 1px solid {palette.border};
                border-radius: 8px;
                margin: 3px 1px;
            }}
            QListWidget#hotkeyEditorList::item:selected {{
                background: {palette.selected};
                border-color: {palette.focus};
            }}
            QPushButton {{
                background: {palette.inset};
                color: {palette.text};
                border: 1px solid {palette.control_border};
                border-radius: 8px;
                padding: 8px 12px;
                min-height: 20px;
                font-weight: 600;
            }}
            QPushButton:hover:enabled {{
                background: {palette.hover};
                border-color: {palette.focus};
            }}
            QPushButton:disabled {{
                color: {palette.disabled};
                background: {palette.inset};
            }}
            QPushButton#hotkeyCaptureButton,
            QPushButton#hotkeyDoneButton {{
                color: #ffffff;
                background: {palette.primary};
                border-color: {palette.primary};
            }}
            QPushButton#hotkeyCaptureButton:hover:enabled,
            QPushButton#hotkeyDoneButton:hover:enabled {{
                background: {palette.primary_hover};
                border-color: {palette.primary_hover};
            }}
            QPushButton#hotkeyRemoveButton {{
                color: #ffffff;
                background: {palette.danger};
                border-color: {palette.danger};
            }}
        """)

    def _selected_action(self) -> str:
        return str(self.hotkey_combo.currentData() or self.hotkey_combo.currentText())

    def _update_editor_actions(self) -> None:
        selected = self.hotkey_list.currentItem() is not None
        action = self._selected_action()
        try:
            has_action = any(
                record[1] == action for record in _hotkey_records(self.hotkey)
            )
        except Exception:
            has_action = False
        self.delete_button.setEnabled(selected)
        self.clear_action_button.setEnabled(has_action)

    def refresh_hotkey_list(self) -> None:
        selected_item = self.hotkey_list.currentItem()
        selected_pattern = selected_item.data(Qt.ItemDataRole.UserRole) if selected_item is not None else None
        self.hotkey_list.clear()
        try:
            records = _hotkey_records(self.hotkey)
        except Exception as exc:
            self.mapping_count_label.setText(tr("Unavailable", self._language))
            self.hotkey_list.addItem(tr("Could not load shortcuts", self._language) + f": {exc}")
            self._update_editor_actions()
            return

        self.mapping_count_label.setText(
            tr("{count} shortcuts", self._language).format(count=len(records))
        )
        for pattern, action, buttons in records:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, pattern)
            item.setData(Qt.ItemDataRole.UserRole + 1, action)
            item.setToolTip(pattern)
            row = _HotkeyMappingRow(tr(action, self._language).capitalize(), buttons)
            item.setSizeHint(row.sizeHint())
            self.hotkey_list.addItem(item)
            self.hotkey_list.setItemWidget(item, row)
            if pattern == selected_pattern:
                self.hotkey_list.setCurrentItem(item)
        self._update_editor_actions()

    def on_add_hotkey_clicked(self) -> None:
        selected_action = self._selected_action()
        dialog = PressTwoButtonsAtTheSameTime(self.instance)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.binary_string:
            return

        ok, message = self.hotkey.set_hotkey(
            dialog.binary_string.encode("ascii"), selected_action
        )
        if not ok:
            QMessageBox.warning(
                self, tr("Could not save shortcut", self._language), str(message)
            )
        self.refresh_hotkey_list()

    def on_delete_hotkey_clicked(self) -> None:
        current_item = self.hotkey_list.currentItem()
        if current_item is None:
            return
        pattern = current_item.data(Qt.ItemDataRole.UserRole)
        ok, message = self.hotkey.clear_hotkey(pattern)
        if not ok:
            QMessageBox.warning(
                self, tr("Could not remove shortcut", self._language), str(message)
            )
        self.refresh_hotkey_list()

    def on_clear_action_clicked(self) -> None:
        selected_action = self._selected_action()
        try:
            records = _hotkey_records(self.hotkey)
        except Exception as exc:
            QMessageBox.warning(self, tr("Could not load shortcuts", self._language), str(exc))
            return

        patterns = [
            pattern for pattern, action, _buttons in records
            if action == selected_action
        ]
        if not patterns:
            return

        answer = QMessageBox.question(
            self,
            tr("Clear action shortcuts?", self._language),
            tr("Remove every shortcut assigned to {action}?", self._language).format(
                action=tr(selected_action, self._language)
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        for pattern in patterns:
            self.hotkey.clear_hotkey(pattern)
        self.refresh_hotkey_list()

    def closeEvent(self, event) -> None:
        self.instance.is_monitoring = False
        super().closeEvent(event)


class HotkeyPage(QWidget):
    """Action focused view of shared controller shortcut assignments."""

    def __init__(self, hotkey):
        super().__init__()
        self.setObjectName("hotkeyPage")
        self.hotkey = hotkey
        self.x360_instances = {}
        self._language = current_language()
        self._last_summary_snapshot = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 20)
        layout.setSpacing(14)

        heading_row = QHBoxLayout()
        heading_row.setSpacing(12)
        heading_text = QVBoxLayout()
        heading_text.setSpacing(3)
        title = QLabel("Hotkey Library")
        title.setObjectName("hotkeyPageTitle")
        title.setProperty("uiRole", "pageTitle")
        heading_text.addWidget(title)
        subtitle = QLabel(
            "Choose a controller to edit the shared shortcuts used by your setup."
        )
        subtitle.setObjectName("hotkeyPageSubtitle")
        subtitle.setProperty("uiRole", "muted")
        subtitle.setWordWrap(True)
        heading_text.addWidget(subtitle)
        heading_row.addLayout(heading_text, 1)

        self.controller_status = QLabel()
        self.controller_status.setObjectName("hotkeyControllerStatus")
        self.controller_status.setProperty("_i18n_dynamic", True)
        self.controller_status.setProperty("state", "idle")
        heading_row.addWidget(self.controller_status, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(heading_row)

        # Put controller choice in a compact toolbar; the mappings themselves
        # get the full page width because they are shared across controllers.
        controller_bar = QFrame()
        controller_bar.setObjectName("hotkeyControllerBar")
        bar_layout = QHBoxLayout(controller_bar)
        bar_layout.setContentsMargins(16, 12, 16, 12)
        bar_layout.setSpacing(12)

        controller_copy = QVBoxLayout()
        controller_copy.setSpacing(2)
        controller_label = QLabel("EDITING CONTROLLER")
        controller_label.setObjectName("hotkeyBarEyebrow")
        controller_copy.addWidget(controller_label)
        self.selected_controller_label = QLabel("No controller selected")
        self.selected_controller_label.setObjectName("hotkeySelectedController")
        controller_copy.addWidget(self.selected_controller_label)
        bar_layout.addLayout(controller_copy)

        self.empty_label = QLabel(
            "Start controller emulation to choose a controller and configure hotkeys."
        )
        self.empty_label.setObjectName("hotkeyEmptyState")
        self.empty_label.setProperty("_i18n_dynamic", True)
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.empty_label.setMaximumWidth(480)
        self.empty_label.setMinimumHeight(104)
        self.empty_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        bar_layout.addWidget(self.empty_label, 1)

        self.controller_combo = QComboBox()
        self.controller_combo.setObjectName("hotkeyControllerPicker")
        self.controller_combo.setMinimumWidth(200)
        self.controller_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # The popup is a separate item view and can still acquire focus even
        # when the combo itself cannot. Keep device rows from showing the
        # generic focused-item border while preserving mouse selection.
        self.controller_combo.view().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bar_layout.addWidget(self.controller_combo)

        self.configure_button = QPushButton("Edit shortcuts")
        self.configure_button.setObjectName("hotkeyConfigureButton")
        self.configure_button.setProperty("uiRole", "primary")
        self.configure_button.setMinimumHeight(40)
        self.configure_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.configure_button.setEnabled(False)
        self.configure_button.setIcon(icon("sliders", "#ffffff"))
        bar_layout.addWidget(self.configure_button)
        layout.addWidget(controller_bar)

        overview_panel = QFrame()
        overview_panel.setObjectName("hotkeyPanel")
        overview_layout = QVBoxLayout(overview_panel)
        overview_layout.setContentsMargins(18, 16, 18, 16)
        overview_layout.setSpacing(10)

        overview_heading = QHBoxLayout()
        overview_title = QLabel("Assigned shortcuts")
        overview_title.setObjectName("hotkeyPanelTitle")
        overview_heading.addWidget(overview_title)
        overview_heading.addStretch(1)
        self.mapping_count_label = QLabel()
        self.mapping_count_label.setObjectName("hotkeyMappingCount")
        overview_heading.addWidget(self.mapping_count_label)
        overview_layout.addLayout(overview_heading)

        shared_hint = QLabel(
            "Each shortcut is triggered by its controller combination. Assignments are shared across connected controllers."
        )
        shared_hint.setObjectName("hotkeyPanelSubtitle")
        shared_hint.setWordWrap(True)
        overview_layout.addWidget(shared_hint)

        self.summary_empty = QLabel(
            "No shortcuts assigned yet. Select Edit shortcuts to add one."
        )
        self.summary_empty.setObjectName("hotkeyEmptyState")
        self.summary_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.summary_empty.setWordWrap(True)
        self.summary_empty.setMinimumHeight(110)
        self.summary_empty.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.summary_list = QListWidget()
        self.summary_list.setObjectName("hotkeySummaryList")
        self.summary_list.setSpacing(7)
        self.summary_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.summary_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.summary_area = QStackedWidget()
        self.summary_area.setObjectName("hotkeySummaryArea")
        self.summary_area.addWidget(self.summary_empty)
        self.summary_area.addWidget(self.summary_list)
        self.summary_area.setCurrentWidget(self.summary_empty)
        overview_layout.addWidget(self.summary_area, 1)
        layout.addWidget(overview_panel, 1)

        self.controller_combo.currentIndexChanged.connect(
            lambda _index: self._update_page_state()
        )
        self.configure_button.clicked.connect(self._configure_selected_controller)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_list)
        self.refresh_timer.start(1000)
        self._update_page_state()

    def add_x360_instance(self, instance) -> None:
        """Register an emulated controller instance by its device path."""
        if hasattr(instance, "device_path"):
            self.x360_instances[instance.device_path] = instance
        self.refresh_list()

    def apply_language(self, language: str) -> None:
        self._language = language if language in ("eng", "fa", "es") else "eng"
        self._last_summary_snapshot = None
        self._update_page_state()
        self.refresh_list()

    def _update_page_state(self) -> None:
        count = self.controller_combo.count()
        if count == 0:
            status = tr("No active controllers", self._language)
            self.empty_label.setText(
                tr(
                    "No active emulated controllers. Start controller emulation to configure hotkeys.",
                    self._language,
                )
            )
            self.empty_label.setVisible(True)
            self.controller_combo.setVisible(False)
            self.controller_status.setProperty("state", "idle")
        else:
            status_key = (
                "1 active emulated controller"
                if count == 1
                else "{count} active emulated controllers"
            )
            status = tr(status_key, self._language).format(count=count)
            self.empty_label.setVisible(False)
            self.controller_combo.setVisible(True)
            self.controller_status.setProperty("state", "active")

        self.controller_status.setText(status)
        self.controller_status.style().unpolish(self.controller_status)
        self.controller_status.style().polish(self.controller_status)

        path = self.controller_combo.currentData()
        active_name = self.controller_combo.currentText() or tr("Select a controller", self._language)
        self.selected_controller_label.setText(active_name)
        self.configure_button.setEnabled(
            path in self.x360_instances if path is not None else False
        )
        self._refresh_summary()

    def _refresh_summary(self, force: bool = False) -> None:
        try:
            if force and hasattr(self.hotkey, "update_hotkeys"):
                self.hotkey.update_hotkeys(force=True)
            records = _hotkey_records(self.hotkey)
            snapshot = tuple(
                (pattern, action, tuple(buttons))
                for pattern, action, buttons in records
            )
            failed = False
        except Exception:
            records = []
            snapshot = ("error",)
            failed = True

        if not force and snapshot == self._last_summary_snapshot:
            return
        self._last_summary_snapshot = snapshot
        self.summary_list.clear()

        if failed:
            self.mapping_count_label.setText(tr("Unavailable", self._language))
            self.summary_empty.setText(tr("Could not load shortcuts", self._language))
            self.summary_area.setCurrentWidget(self.summary_empty)
            return

        self.mapping_count_label.setText(
            tr("{count} shortcuts", self._language).format(count=len(records))
        )
        if not records:
            self.summary_empty.setText(tr("No shortcuts assigned yet.", self._language))
            self.summary_area.setCurrentWidget(self.summary_empty)
            return

        for pattern, action, buttons in records:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, pattern)
            row = _HotkeyMappingRow(
                tr(action, self._language).capitalize(),
                buttons,
                on_remove=lambda _checked=False, key=pattern: self._remove_summary_hotkey(key),
            )
            item.setSizeHint(row.sizeHint())
            self.summary_list.addItem(item)
            self.summary_list.setItemWidget(item, row)
        self.mapping_count_label.setText(
            tr("{count} shortcuts", self._language).format(
                count=self.summary_list.count()
            )
        )
        self.summary_area.setCurrentWidget(self.summary_list)

    def _remove_summary_hotkey(self, pattern: str) -> None:
        try:
            ok, message = self.hotkey.clear_hotkey(pattern)
        except Exception as exc:
            ok, message = False, exc
        if not ok:
            QMessageBox.warning(
                self, tr("Could not remove shortcut", self._language), str(message)
            )
            return
        self._last_summary_snapshot = None
        self._refresh_summary(force=True)

    def refresh_list(self) -> None:
        """Reconcile active controller rows while preserving the current selection."""
        with emulator.ListOfAllControllers.lock:
            active_paths = list(emulator.ListOfAllControllers.controllers_path)
            active_names = list(emulator.ListOfAllControllers.controllers_name)

        active_pairs = [
            (active_paths[index], name)
            for index, name in enumerate(active_names)
            if index < len(active_paths) and active_paths[index] is not None
        ]
        active_paths_set = {path for path, _name in active_pairs}

        for path in list(self.x360_instances):
            if path not in active_paths_set:
                del self.x360_instances[path]

        selected_path = self.controller_combo.currentData()
        self.controller_combo.blockSignals(True)
        try:
            self.controller_combo.clear()
            for path, name in active_pairs:
                self.controller_combo.addItem(icon("gamepad", desktop_palette().accent_text), name, path)
            selected_index = self.controller_combo.findData(selected_path)
            self.controller_combo.setCurrentIndex(
                selected_index if selected_index >= 0 else (0 if active_pairs else -1)
            )
        finally:
            self.controller_combo.blockSignals(False)

        self._update_page_state()

    def _configure_selected_controller(self) -> None:
        device_path = self.controller_combo.currentData()
        if device_path in self.x360_instances:
            self.open_hotkey_dialog(device_path, self.controller_combo.currentText())

    def open_hotkey_dialog(self, device_path, name: str | None = None) -> None:
        """Open the shortcut editor for the selected emulated controller."""
        if isinstance(device_path, QListWidgetItem):
            item = device_path
            device_path = item.data(Qt.ItemDataRole.UserRole)
            name = name or item.text()
        if device_path not in self.x360_instances:
            return

        instance = self.x360_instances[device_path]
        dialog = HotkeyDialog(instance, name or self.controller_combo.currentText(), self.hotkey)
        dialog.exec()
        self._last_summary_snapshot = None
        self._refresh_summary(force=True)
