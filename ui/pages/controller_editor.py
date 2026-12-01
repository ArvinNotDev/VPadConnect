"""Desktop editor for the versioned shared mobile controller layout schema."""
from __future__ import annotations

import copy
import json
import uuid
from typing import Any

from PySide6.QtCore import QSignalBlocker, QTimer, Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QBrush
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget,
    QInputDialog, QSpinBox,
)

from core.controller_layouts import (
    CONTROL_ACTIONS, ControllerLayoutError, default_controller_layout,
    load_controller_layouts, save_controller_layouts, validate_controller_layout,
)


class _LayoutCanvas(QWidget):
    selection_changed = Signal(str)
    layout_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(290, 420)
        self.setMouseTracking(True)
        self.layout_value: dict[str, Any] | None = None
        self.selected_id = ""
        self._gesture: dict[str, Any] | None = None

    def set_layout(self, layout: dict[str, Any]) -> None:
        self.layout_value = layout
        self.update()

    def _viewport(self) -> QRectF:
        bounds = QRectF(self.rect()).adjusted(12, 12, -12, -12)
        orientation = (self.layout_value or {}).get("orientation", "auto")
        ratio = 16 / 9 if orientation == "landscape" else 9 / 16
        width, height = bounds.width(), bounds.height()
        if width / max(height, 1) > ratio:
            width = height * ratio
        else:
            height = width / ratio
        return QRectF(bounds.center().x() - width / 2, bounds.center().y() - height / 2, width, height)

    def _control_rect(self, control: dict[str, Any], viewport: QRectF) -> QRectF:
        return QRectF(viewport.x() + control["x"] * viewport.width(),
                      viewport.y() + control["y"] * viewport.height(),
                      control["width"] * viewport.width(),
                      control["height"] * viewport.height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#0B111B"))
        viewport = self._viewport()
        painter.setPen(QPen(QColor("#34455E"), 1))
        painter.setBrush(QBrush(QColor("#101A29")))
        painter.drawRoundedRect(viewport, 22, 22)
        painter.save()
        painter.setClipRect(viewport.adjusted(1, 1, -1, -1))
        painter.setPen(QPen(QColor("#1D2B3D"), 1, Qt.PenStyle.DotLine))
        for part in (1, 2):
            x = viewport.x() + viewport.width() * part / 3
            y = viewport.y() + viewport.height() * part / 3
            painter.drawLine(QPointF(x, viewport.top()), QPointF(x, viewport.bottom()))
            painter.drawLine(QPointF(viewport.left(), y), QPointF(viewport.right(), y))
        layout = self.layout_value or {}
        for control in layout.get("controls", []):
            rect = self._control_rect(control, viewport)
            visual = control.get("visual", {})
            background = QColor(str(visual.get("background", "#263C59")))
            try:
                background.setAlphaF(max(0.0, min(1.0, float(visual.get("opacity", .85)))))
            except (TypeError, ValueError):
                background.setAlphaF(.85)
            kind = control.get("type")
            painter.setBrush(QBrush(background))
            selected = control.get("id") == self.selected_id
            painter.setPen(QPen(QColor("#67D8CE" if selected else "#5B718E"), 2 if selected else 1))
            painter.drawRoundedRect(rect, rect.width() / 2 if kind == "joystick" else 13,
                                    rect.width() / 2 if kind == "joystick" else 13)
            foreground = QColor(str(visual.get("foreground", "#FFFFFF")))
            painter.setPen(QPen(foreground))
            if kind == "joystick":
                diameter = min(rect.width(), rect.height()) * .42
                knob = QRectF(rect.center().x() - diameter / 2, rect.center().y() - diameter / 2,
                              diameter, diameter)
                painter.setBrush(QBrush(QColor("#A8BEE0")))
                painter.drawEllipse(knob)
            elif kind == "slider":
                line_x = rect.center().x() if control.get("config", {}).get("orientation") != "horizontal" else None
                if line_x is not None:
                    painter.setPen(QPen(foreground, max(3, rect.width() * .08), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    painter.drawLine(QPointF(line_x, rect.top() + rect.height() * .25),
                                     QPointF(line_x, rect.bottom() - rect.height() * .25))
                else:
                    painter.setPen(QPen(foreground, max(3, rect.height() * .08), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    painter.drawLine(QPointF(rect.left() + rect.width() * .2, rect.center().y()),
                                     QPointF(rect.right() - rect.width() * .2, rect.center().y()))
            painter.setPen(QPen(foreground))
            font = painter.font()
            font.setBold(True)
            font.setPointSize(max(7, min(11, int(rect.width() / 20))))
            painter.setFont(font)
            painter.drawText(rect.adjusted(3, 3, -3, -3), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             str(control.get("label", "")))
            if selected:
                painter.setBrush(QBrush(QColor("#67D8CE")))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(QRectF(rect.right() - 11, rect.bottom() - 11, 11, 11), 3, 3)
        painter.restore()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.layout_value is None:
            return
        viewport = self._viewport()
        point = event.position()
        controls = self.layout_value.get("controls", [])
        selected = next((item for item in reversed(controls)
                         if self._control_rect(item, viewport).contains(point)), None)
        if selected is None:
            self.selected_id = ""
            self.selection_changed.emit("")
            self.update()
            return
        self.selected_id = selected["id"]
        self.selection_changed.emit(self.selected_id)
        rect = self._control_rect(selected, viewport)
        self._gesture = {
            "id": selected["id"], "start": point, "start_rect": rect,
            "resizing": QRectF(rect.right() - 18, rect.bottom() - 18, 18, 18).contains(point),
        }
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._gesture is None or self.layout_value is None:
            return
        point = event.position()
        viewport = self._viewport()
        start, rect = self._gesture["start"], self._gesture["start_rect"]
        dx, dy = point.x() - start.x(), point.y() - start.y()
        control = next((item for item in self.layout_value["controls"]
                        if item["id"] == self._gesture["id"]), None)
        if control is None:
            return
        if self._gesture["resizing"]:
            control["width"] = max(.06, min(1 - control["x"], rect.width() / viewport.width() + dx / viewport.width()))
            control["height"] = max(.06, min(1 - control["y"], rect.height() / viewport.height() + dy / viewport.height()))
        else:
            control["x"] = max(0.0, min(1 - control["width"], (rect.x() - viewport.x() + dx) / viewport.width()))
            control["y"] = max(0.0, min(1 - control["height"], (rect.y() - viewport.y() + dy) / viewport.height()))
        self.update()
        self.layout_changed.emit()

    def mouseReleaseEvent(self, event) -> None:
        self._gesture = None


class ControllerLayoutEditorDialog(QDialog):
    """Controller library, normalized canvas editor, property inspector and phone preview."""

    _COLORS = ["#263C59", "#365E9D", "#326E69", "#68528F", "#8B4D58", "#A16A35", "#293648"]
    _ACTIONS_BY_TYPE = {
        "button": sorted(CONTROL_ACTIONS - {"left", "right", "L2", "R2"}),
        "joystick": ["left", "right"],
        "touchpad": ["left", "right"],
        "slider": ["L2", "R2"],
    }

    def __init__(self, server=None, parent=None):
        super().__init__(parent)
        self.server = server
        self.setWindowTitle("Visual Controller Editor")
        self.resize(1080, 720)
        self.setMinimumSize(900, 600)
        self.layouts = load_controller_layouts()
        self.current = self.layouts[0]
        self._loading_inspector = False
        self._preview_active = False
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(110)
        self._preview_timer.timeout.connect(self._send_preview)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(500)
        self._poll_timer.timeout.connect(self._refresh_phone_preview)
        self._build_ui()
        self._refresh_library()
        self._load_selected()
        self._refresh_preview_clients()
        self._poll_timer.start()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 14)
        root.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("Visual Controller Editor")
        title.setStyleSheet("font-size: 20px; font-weight: 700")
        top.addWidget(title)
        top.addStretch(1)
        self.orientation = QComboBox()
        self.orientation.addItem("Automatic", "auto")
        self.orientation.addItem("Portrait", "portrait")
        self.orientation.addItem("Landscape", "landscape")
        self.orientation.currentIndexChanged.connect(self._orientation_changed)
        top.addWidget(QLabel("Canvas:"))
        top.addWidget(self.orientation)
        root.addLayout(top)

        work = QHBoxLayout()
        work.setSpacing(12)
        library = QVBoxLayout()
        library.addWidget(QLabel("LAYOUT LIBRARY"))
        self.library = QListWidget()
        self.library.setMinimumWidth(170)
        self.library.currentRowChanged.connect(self._library_changed)
        library.addWidget(self.library, 1)
        for label, callback in (("New", self._new_layout), ("Rename", self._rename_layout),
                                ("Duplicate", self._duplicate_layout), ("Delete", self._delete_layout)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            library.addWidget(button)
        work.addLayout(library)

        canvas_column = QVBoxLayout()
        toolbar = QHBoxLayout()
        for label, kind in (("+ Button", "button"), ("+ Joystick", "joystick"),
                            ("+ Touchpad", "touchpad"), ("+ Slider", "slider")):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, value=kind: self._add_control(value))
            toolbar.addWidget(button)
        canvas_column.addLayout(toolbar)
        self.canvas = _LayoutCanvas()
        self.canvas.selection_changed.connect(self._select_control)
        self.canvas.layout_changed.connect(self._canvas_changed)
        canvas_column.addWidget(self.canvas, 1)
        work.addLayout(canvas_column, 1)

        inspector = QVBoxLayout()
        inspector.addWidget(QLabel("CONTROL PROPERTIES"))
        self.selected_name = QLabel("Select a control to edit its properties.")
        self.selected_name.setWordWrap(True)
        inspector.addWidget(self.selected_name)
        self.properties = QWidget()
        form = QFormLayout(self.properties)
        self.label_edit = QLineEdit()
        self.label_edit.setMaxLength(24)
        form.addRow("Label", self.label_edit)
        self.action_combo = QComboBox()
        self.action_combo.addItems(sorted(CONTROL_ACTIONS))
        form.addRow("Input mapping", self.action_combo)
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(.06, 1.0)
        self.width_spin.setSingleStep(.02)
        self.width_spin.setSuffix(" × canvas")
        form.addRow("Width", self.width_spin)
        self.height_spin = QDoubleSpinBox()
        self.height_spin.setRange(.06, 1.0)
        self.height_spin.setSingleStep(.02)
        self.height_spin.setSuffix(" × canvas")
        form.addRow("Height", self.height_spin)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        form.addRow("Opacity", self.opacity)
        self.background_button = QPushButton("Choose background…")
        self.foreground_button = QPushButton("Choose text color…")
        form.addRow("Background", self.background_button)
        form.addRow("Text", self.foreground_button)
        inspector.addWidget(self.properties)
        self.config_panel = QWidget()
        self.config_form = QFormLayout(self.config_panel)
        self.deadzone_spin = QDoubleSpinBox()
        self.deadzone_spin.setRange(0, .8)
        self.deadzone_spin.setSingleStep(.02)
        self.config_form.addRow("Deadzone", self.deadzone_spin)
        self.sensitivity_spin = QDoubleSpinBox()
        self.sensitivity_spin.setRange(.1, 5)
        self.sensitivity_spin.setSingleStep(.1)
        self.config_form.addRow("Sensitivity", self.sensitivity_spin)
        self.tap_click = QCheckBox("Tap to click")
        self.config_form.addRow("Touchpad", self.tap_click)
        self.slider_orientation = QComboBox()
        self.slider_orientation.addItem("Vertical", "vertical")
        self.slider_orientation.addItem("Horizontal", "horizontal")
        self.config_form.addRow("Orientation", self.slider_orientation)
        self.slider_min = QSpinBox()
        self.slider_min.setRange(0, 254)
        self.slider_max = QSpinBox()
        self.slider_max.setRange(1, 255)
        self.config_form.addRow("Slider minimum", self.slider_min)
        self.config_form.addRow("Slider maximum", self.slider_max)
        inspector.addWidget(self.config_panel)
        inspector.addStretch(1)
        self.preview_target = QComboBox()
        self.preview_target.setMinimumWidth(210)
        inspector.addWidget(QLabel("PHONE PREVIEW"))
        inspector.addWidget(self.preview_target)
        self.preview_button = QPushButton("Preview on phone")
        self.preview_button.clicked.connect(self._toggle_preview)
        inspector.addWidget(self.preview_button)
        self.preview_status = QLabel("Preview only sends layout data; it does not send controller input.")
        self.preview_status.setWordWrap(True)
        inspector.addWidget(self.preview_status)
        work.addLayout(inspector)
        root.addLayout(work, 1)

        bottom = QHBoxLayout()
        self.import_button = QPushButton("Import JSON…")
        self.import_button.clicked.connect(self._import_layout)
        self.export_button = QPushButton("Export JSON…")
        self.export_button.clicked.connect(self._export_layout)
        self.save_button = QPushButton("Save Layouts")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save_layouts)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.accept)
        bottom.addWidget(self.import_button)
        bottom.addWidget(self.export_button)
        bottom.addStretch(1)
        bottom.addWidget(self.save_button)
        bottom.addWidget(self.close_button)
        root.addLayout(bottom)

        for widget, signal in ((self.label_edit, self.label_edit.textChanged),
                               (self.action_combo, self.action_combo.currentTextChanged),
                               (self.width_spin, self.width_spin.valueChanged),
                               (self.height_spin, self.height_spin.valueChanged),
                               (self.opacity, self.opacity.valueChanged)):
            signal.connect(self._inspector_changed)
        self.background_button.clicked.connect(lambda: self._choose_color("background"))
        self.foreground_button.clicked.connect(lambda: self._choose_color("foreground"))
        self.deadzone_spin.valueChanged.connect(self._inspector_changed)
        self.sensitivity_spin.valueChanged.connect(self._inspector_changed)
        self.tap_click.toggled.connect(self._inspector_changed)
        self.slider_orientation.currentIndexChanged.connect(self._inspector_changed)
        self.slider_min.valueChanged.connect(self._inspector_changed)
        self.slider_max.valueChanged.connect(self._inspector_changed)
        self.properties.setEnabled(False)

    def _refresh_library(self):
        row = next((index for index, item in enumerate(self.layouts) if item["id"] == self.current["id"]), 0)
        blocker = QSignalBlocker(self.library)
        self.library.clear()
        for layout in self.layouts:
            self.library.addItem(QListWidgetItem(layout["name"]))
        self.library.setCurrentRow(min(row, self.library.count() - 1))
        del blocker

    def _library_changed(self, row):
        if 0 <= row < len(self.layouts) and self.layouts[row]["id"] != self.current["id"]:
            self.current = self.layouts[row]
            self.canvas.selected_id = ""
            self._load_selected()
            self._queue_preview()

    def _load_selected(self):
        self.canvas.set_layout(self.current)
        blocker = QSignalBlocker(self.orientation)
        self.orientation.setCurrentIndex(max(0, self.orientation.findData(self.current.get("orientation", "auto"))))
        del blocker
        self._select_control(self.canvas.selected_id)

    def _selected_control(self):
        return next((item for item in self.current.get("controls", [])
                     if item.get("id") == self.canvas.selected_id), None)

    def _select_control(self, control_id):
        control = next((item for item in self.current.get("controls", []) if item.get("id") == control_id), None)
        self.canvas.selected_id = control_id
        self.properties.setEnabled(control is not None)
        self.config_panel.setEnabled(control is not None)
        self.selected_name.setText(f"{control.get('type', '').title()} · {control.get('id', '')[:8]}" if control else "Select a control to edit its properties.")
        self._loading_inspector = True
        try:
            with QSignalBlocker(self.label_edit), QSignalBlocker(self.action_combo), \
                 QSignalBlocker(self.width_spin), QSignalBlocker(self.height_spin), QSignalBlocker(self.opacity):
                if control:
                    blockers = [
                        QSignalBlocker(self.deadzone_spin), QSignalBlocker(self.sensitivity_spin),
                        QSignalBlocker(self.tap_click), QSignalBlocker(self.slider_orientation),
                        QSignalBlocker(self.slider_min), QSignalBlocker(self.slider_max),
                    ]
                    self.deadzone_spin.setVisible(control.get("type") == "joystick")
                    self.sensitivity_spin.setVisible(control.get("type") in {"joystick", "touchpad"})
                    self.tap_click.setVisible(control.get("type") == "touchpad")
                    self.slider_orientation.setVisible(control.get("type") == "slider")
                    self.slider_min.setVisible(control.get("type") == "slider")
                    self.slider_max.setVisible(control.get("type") == "slider")
                    config = control.get("config", {})
                    self.deadzone_spin.setValue(float(config.get("deadzone", .12)))
                    self.sensitivity_spin.setValue(float(config.get("sensitivity", 1)))
                    self.tap_click.setChecked(config.get("tap_to_click", True))
                    self.slider_orientation.setCurrentIndex(max(0, self.slider_orientation.findData(config.get("orientation", "vertical"))))
                    self.slider_min.setValue(int(config.get("min", 0)))
                    self.slider_max.setValue(int(config.get("max", 255)))
                    del blockers
                self.label_edit.setText(control.get("label", "") if control else "")
                if control:
                    self.action_combo.clear()
                    self.action_combo.addItems(self._ACTIONS_BY_TYPE.get(control.get("type"), []))
                    index = self.action_combo.findText(control.get("action", "A"))
                    self.action_combo.setCurrentIndex(max(0, index))
                    self.width_spin.setValue(float(control.get("width", .12)))
                    self.height_spin.setValue(float(control.get("height", .13)))
                    self.opacity.setValue(round(float(control.get("visual", {}).get("opacity", .85)) * 100))
        finally:
            self._loading_inspector = False
        self.canvas.update()

    def _inspector_changed(self, *_):
        if self._loading_inspector:
            return
        control = self._selected_control()
        if control is None:
            return
        control["label"] = self.label_edit.text()[:24]
        control["action"] = self.action_combo.currentText()
        control["width"] = self.width_spin.value()
        control["height"] = self.height_spin.value()
        control["x"] = min(float(control["x"]), 1.0 - control["width"])
        control["y"] = min(float(control["y"]), 1.0 - control["height"])
        control.setdefault("visual", {})["opacity"] = self.opacity.value() / 100
        kind = control.get("type")
        config = control.setdefault("config", {})
        if kind == "joystick":
            config.update(deadzone=self.deadzone_spin.value(), sensitivity=self.sensitivity_spin.value())
        elif kind == "touchpad":
            config.update(sensitivity=self.sensitivity_spin.value(), tap_to_click=self.tap_click.isChecked())
        elif kind == "slider":
            minimum = min(self.slider_min.value(), self.slider_max.value() - 1)
            maximum = max(self.slider_max.value(), minimum + 1)
            config.update(orientation=self.slider_orientation.currentData(), min=minimum, max=maximum)
        self._changed()

    def _choose_color(self, key):
        control = self._selected_control()
        if control is None:
            return
        initial = QColor(control.get("visual", {}).get(key, "#263C59"))
        color = QColorDialog.getColor(initial, self, "Choose control color")
        if color.isValid():
            control.setdefault("visual", {})[key] = color.name().upper()
            self._changed()

    def _orientation_changed(self, _index):
        self.current["orientation"] = self.orientation.currentData()
        self._changed()

    def _add_control(self, kind):
        if len(self.current.get("controls", [])) >= 32:
            QMessageBox.information(self, "Controller layout", "A layout can contain up to 32 controls.")
            return
        sizes = {"button": (.12, .13, "A", "A"), "joystick": (.24, .28, "STICK", "left"),
                 "touchpad": (.30, .24, "TOUCH", "left"), "slider": (.10, .30, "L2", "L2")}
        width, height, label, action = sizes[kind]
        config = ({"deadzone": .12, "sensitivity": 1.0} if kind == "joystick" else
                  {"sensitivity": 1.0} if kind == "touchpad" else
                  {"orientation": "vertical", "min": 0, "max": 255} if kind == "slider" else {})
        control = {"id": uuid.uuid4().hex, "type": kind, "x": .44, "y": .42,
                   "width": width, "height": height, "label": label, "action": action,
                   "visual": {"background": self._COLORS[0], "foreground": "#FFFFFF", "opacity": .88},
                   "config": config}
        self.current["controls"].append(control)
        self.canvas.selected_id = control["id"]
        self._select_control(control["id"])
        self._changed()

    def _changed(self):
        self.layouts = [item for item in self.layouts if item["id"] != self.current["id"]] + [self.current]
        self.canvas.set_layout(self.current)
        self._queue_preview()

    def _canvas_changed(self):
        self._changed()

    def _new_layout(self):
        layout = default_controller_layout(f"Controller {len(self.layouts) + 1}")
        self.layouts.append(layout)
        self.current = layout
        self._refresh_library()
        self._load_selected()

    def _rename_layout(self):
        name, accepted = QInputDialog.getText(
            self, "Rename layout", "Controller name:", text=self.current.get("name", "")
        )
        if not accepted or not name.strip():
            return
        self.current["name"] = name.strip()[:48]
        self.layouts = [item for item in self.layouts if item["id"] != self.current["id"]] + [self.current]
        self._refresh_library()
        self._queue_preview()

    def _duplicate_layout(self):
        value = copy.deepcopy(self.current)
        value["id"] = uuid.uuid4().hex
        value["name"] = f"{value['name']} Copy"[:48]
        for control in value["controls"]:
            control["id"] = uuid.uuid4().hex
        self.layouts.append(value)
        self.current = value
        self._refresh_library()
        self._load_selected()

    def _delete_layout(self):
        if len(self.layouts) <= 1:
            QMessageBox.information(self, "Controller layout", "Keep at least one saved layout.")
            return
        answer = QMessageBox.question(self, "Delete controller layout", f"Delete ‘{self.current['name']}’?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.layouts = [item for item in self.layouts if item["id"] != self.current["id"]]
        self.current = self.layouts[0]
        self._refresh_library()
        self._load_selected()

    def _save_layouts(self):
        try:
            self.layouts = [validate_controller_layout(item) for item in self.layouts]
            save_controller_layouts(self.layouts)
        except (ControllerLayoutError, OSError) as exc:
            QMessageBox.critical(self, "Could not save layouts", str(exc))
            return
        self.preview_status.setText("Layouts saved on this PC.")
        self._refresh_library()

    def _import_layout(self):
        path, _filter = QFileDialog.getOpenFileName(self, "Import controller layout", "", "JSON files (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as stream:
                layout = validate_controller_layout(json.load(stream))
            self.layouts = [item for item in self.layouts if item["id"] != layout["id"]] + [layout]
            self.current = layout
            self._refresh_library()
            self._load_selected()
        except (OSError, ValueError, TypeError, ControllerLayoutError) as exc:
            QMessageBox.critical(self, "Could not import layout", str(exc))

    def _export_layout(self):
        path, _filter = QFileDialog.getSaveFileName(self, "Export controller layout", f"{self.current['name']}.json", "JSON files (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(validate_controller_layout(self.current), stream, ensure_ascii=False, indent=2)
        except (OSError, ValueError, TypeError, ControllerLayoutError) as exc:
            QMessageBox.critical(self, "Could not export layout", str(exc))

    def _refresh_preview_clients(self):
        selected = self.preview_target.currentData() if self.preview_target.count() else ""
        self.preview_target.clear()
        self.preview_target.addItem("Select a connected phone", "")
        available = set()
        if self.server is not None:
            for session in self.server.sessions_snapshot():
                session_id = session.get("session_id", "")
                if session_id:
                    available.add(session_id)
                self.preview_target.addItem(session.get("name", "Mobile Device"), session_id)
        index = self.preview_target.findData(selected)
        if self._preview_active and selected and selected not in available:
            self._preview_timer.stop()
            self._preview_active = False
            self.preview_button.setText("Preview on phone")
            self.preview_status.setText(
                "Phone disconnected. Live preview stopped; reconnect and start it again."
            )
        self.preview_target.setCurrentIndex(max(0, index))

    def _toggle_preview(self):
        session_id = self.preview_target.currentData()
        if self.server is None or not session_id:
            self.preview_status.setText("Connect a phone through the secure mobile QR flow first.")
            return
        if self._preview_active:
            self.server.stop_layout_preview(session_id)
            self._preview_active = False
            self.preview_button.setText("Preview on phone")
            self.preview_status.setText("Phone preview stopped.")
            return
        if not self.server.send_layout_preview(session_id, self.current):
            self.preview_status.setText("The phone is paired but its live stream is not connected.")
            return
        self._preview_active = True
        self.preview_button.setText("Stop phone preview")
        self.preview_status.setText("Live preview active. Editing sends layout data only, never controller input.")

    def _queue_preview(self):
        if self._preview_active:
            self._preview_timer.start()

    def _send_preview(self):
        if not self._preview_active or self.server is None:
            return
        session_id = self.preview_target.currentData()
        if session_id and not self.server.send_layout_preview(session_id, self.current):
            self.preview_status.setText("Phone preview paused because the stream is unavailable.")

    def _refresh_phone_preview(self):
        self._refresh_preview_clients()
        if not self._preview_active or self.server is None:
            return
        session_id = self.preview_target.currentData()
        incoming = self.server.get_layout_preview(session_id) if session_id else None
        if incoming and incoming.get("id") == self.current.get("id"):
            try:
                validated = validate_controller_layout(incoming)
            except ControllerLayoutError:
                return
            if validated != self.current:
                self.current = validated
                self.layouts = [item for item in self.layouts if item["id"] != validated["id"]] + [validated]
                self._load_selected()

    def closeEvent(self, event):
        self._poll_timer.stop()
        self._preview_timer.stop()
        if self._preview_active and self.server is not None:
            session_id = self.preview_target.currentData()
            if session_id:
                self.server.stop_layout_preview(session_id)
        super().closeEvent(event)
