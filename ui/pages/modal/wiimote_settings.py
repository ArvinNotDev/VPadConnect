"""Per-controller setup and live diagnostics for Nintendo Wii Remotes."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from ui.i18n import current_language, tr
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGroupBox, QLabel, QPushButton, QSpinBox, QVBoxLayout,
)


class WiiRemoteSettingsDialog(QDialog):
    """Expose the Wii Remote's accelerometer, IR and extension controls."""

    def __init__(self, controller_name: str, mapper, settings: dict, parent=None):
        super().__init__(parent)
        self.mapper = mapper
        self._values = dict(settings or {})
        self.setWindowTitle(tr("Wii Remote · {controller_name}", current_language()).format(controller_name=controller_name))
        self.setMinimumWidth(540)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        self.status_label = QLabel("Waiting for Wii Remote reports…")
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.status_label)

        controller_group = QGroupBox("Controller")
        controller_form = QFormLayout(controller_group)
        self.player_led = self._integer(1, 4, "player_led", 1)
        controller_form.addRow("Player LED", self.player_led)
        self.tilt_stick = QCheckBox("Accelerometer tilt → right stick")
        self.tilt_stick.setChecked(bool(self._values.get("tilt_to_right_stick", False)))
        controller_form.addRow(self.tilt_stick)
        root.addWidget(controller_group)

        nunchuk_group = QGroupBox("Nunchuk")
        nunchuk_form = QFormLayout(nunchuk_group)
        self.nunchuk_deadzone = self._double(0.0, 0.5, 0.01, "nunchuk_deadzone", 0.08)
        self.nunchuk_center_x = self._integer(1, 254, "nunchuk_stick_x_center", 128)
        self.nunchuk_center_y = self._integer(1, 254, "nunchuk_stick_y_center", 128)
        self.nunchuk_calibrate = QPushButton("Calibrate stick center (leave stick neutral)")
        self.nunchuk_calibrate.clicked.connect(self._calibrate_nunchuk)
        nunchuk_form.addRow("Stick deadzone", self.nunchuk_deadzone)
        nunchuk_form.addRow("X center", self.nunchuk_center_x)
        nunchuk_form.addRow("Y center", self.nunchuk_center_y)
        nunchuk_form.addRow(self.nunchuk_calibrate)
        root.addWidget(nunchuk_group)

        ir_group = QGroupBox("IR pointer")
        ir_form = QFormLayout(ir_group)
        self.ir_enabled = QCheckBox("Enable absolute IR pointer")
        self.ir_enabled.setChecked(bool(self._values.get("ir_pointer_enabled", False)))
        self.ir_invert_y = QCheckBox("Invert vertical axis")
        self.ir_invert_y.setChecked(bool(self._values.get("ir_invert_y", False)))
        ir_form.addRow(self.ir_enabled)
        ir_form.addRow(self.ir_invert_y)
        self.ir_sensitivity = self._double(0.25, 2.0, 0.05, "ir_sensitivity", 1.0)
        self.ir_smoothing = self._double(0.0, 0.5, 0.01, "ir_smoothing", 0.04)
        self.ir_x_min = self._integer(0, 1023, "ir_x_min", 0)
        self.ir_x_max = self._integer(0, 1023, "ir_x_max", 1023)
        self.ir_y_min = self._integer(0, 767, "ir_y_min", 0)
        self.ir_y_max = self._integer(0, 767, "ir_y_max", 767)
        ir_form.addRow("Sensitivity", self.ir_sensitivity)
        ir_form.addRow("Smoothing (s)", self.ir_smoothing)
        ir_form.addRow("Screen left / right IR bounds", self._pair(self.ir_x_min, self.ir_x_max))
        ir_form.addRow("Screen top / bottom IR bounds", self._pair(self.ir_y_min, self.ir_y_max))
        root.addWidget(ir_group)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.refresh_status)
        self._timer.start()
        self.refresh_status()

    def _double(self, minimum, maximum, step, key, default):
        control = QDoubleSpinBox()
        control.setRange(minimum, maximum)
        control.setSingleStep(step)
        control.setDecimals(3)
        control.setValue(float(self._values.get(key, default)))
        return control

    def _integer(self, minimum, maximum, key, default):
        control = QSpinBox()
        control.setRange(minimum, maximum)
        control.setValue(int(self._values.get(key, default)))
        return control

    @staticmethod
    def _pair(first, second):
        from PySide6.QtWidgets import QWidget, QHBoxLayout
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(first)
        layout.addWidget(QLabel("to"))
        layout.addWidget(second)
        return row

    def _calibrate_nunchuk(self):
        center = self.mapper.calibrate_wiimote_nunchuk()
        if center is None:
            self.status_label.setText(tr("Not enough Nunchuk samples. Keep the stick centered and try again.", current_language()))
            return
        self.nunchuk_center_x.setValue(center[0])
        self.nunchuk_center_y.setValue(center[1])
        self.status_label.setText(tr("Nunchuk center calibrated: X {x}, Y {y}.", current_language()).format(x=center[0], y=center[1]))

    def refresh_status(self):
        state = getattr(self.mapper, "wiimote_state", None)
        if state is None:
            self.status_label.setText(tr("Waiting for Bluetooth input reports…", current_language()))
            return
        extension = state.extension or (
            tr("Connected, identifying…", current_language()) if state.extension_connected else tr("None", current_language())
        )
        battery = tr("Unknown", current_language()) if state.battery_percent is None else f"{state.battery_percent}%"
        ir = ", ".join(f"{x}/{y}" for x, y in state.ir_points) or tr("No points", current_language())
        accel = state.accelerometer or {}
        accel_text = (
            f"X {accel.get('x', '—')}  Y {accel.get('y', '—')}  Z {accel.get('z', '—')}"
            if accel else tr("No sample", current_language())
        )
        self.status_label.setText(
            f"{tr('Extension', current_language())}: {extension}    "
            f"{tr('Battery', current_language())}: {battery}\n"
            f"{tr('IR points', current_language())}: {ir}\n"
            f"{tr('Accelerometer', current_language())}: {accel_text}\n"
            f"{tr('Buttons', current_language())}: "
            f"{', '.join(name for name, pressed in state.buttons.items() if pressed) or tr('None', current_language())}"
        )
        self.nunchuk_calibrate.setEnabled(state.extension == "nunchuk")

    def get_settings(self) -> dict:
        return {
            "player_led": self.player_led.value(),
            "tilt_to_right_stick": self.tilt_stick.isChecked(),
            "nunchuk_deadzone": self.nunchuk_deadzone.value(),
            "nunchuk_stick_x_center": self.nunchuk_center_x.value(),
            "nunchuk_stick_y_center": self.nunchuk_center_y.value(),
            "ir_pointer_enabled": self.ir_enabled.isChecked(),
            "ir_invert_y": self.ir_invert_y.isChecked(),
            "ir_sensitivity": self.ir_sensitivity.value(),
            "ir_smoothing": self.ir_smoothing.value(),
            "ir_x_min": self.ir_x_min.value(),
            "ir_x_max": self.ir_x_max.value(),
            "ir_y_min": self.ir_y_min.value(),
            "ir_y_max": self.ir_y_max.value(),
        }

    def closeEvent(self, event):
        self._timer.stop()
        super().closeEvent(event)
