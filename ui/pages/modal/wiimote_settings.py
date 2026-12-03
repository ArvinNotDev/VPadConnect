"""Per-controller setup and live diagnostics for Nintendo Wii Remotes."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QGroupBox, QLabel, QPushButton, QSpinBox, QVBoxLayout,
)


class WiiRemoteSettingsDialog(QDialog):
    """Expose only Wii Remote features backed by the active mapper."""

    def __init__(self, controller_name: str, mapper, settings: dict, parent=None):
        super().__init__(parent)
        self.mapper = mapper
        self._values = dict(settings or {})
        self.setWindowTitle(f"Wii Remote · {controller_name}")
        self.setMinimumWidth(540)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        self.status_label = QLabel("Waiting for Wii Remote reports…")
        self.status_label.setWordWrap(True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.status_label)

        motion_group = QGroupBox("Motion controls")
        motion_form = QFormLayout(motion_group)
        self.gyro_stick = QCheckBox("Gyro → right stick")
        self.gyro_mouse = QCheckBox("Gyro → mouse")
        self.tilt_stick = QCheckBox("Accelerometer tilt → right stick")
        self.gyro_invert_x = QCheckBox("Invert gyro horizontal axis")
        self.gyro_invert_y = QCheckBox("Invert gyro vertical axis")
        for control, key in (
            (self.gyro_stick, "gyro_to_right_stick"),
            (self.gyro_mouse, "gyro_to_mouse"),
            (self.tilt_stick, "tilt_to_right_stick"),
            (self.gyro_invert_x, "gyro_invert_x"),
            (self.gyro_invert_y, "gyro_invert_y"),
        ):
            control.setChecked(bool(self._values.get(key, False)))
            motion_form.addRow(control)
        self.gyro_sensitivity = self._double(0.05, 8.0, 0.05, "gyro_sensitivity", 1.0)
        self.gyro_deadzone = self._double(0.0, 25.0, 0.5, "gyro_deadzone_dps", 1.5)
        self.gyro_smoothing = self._double(0.0, 0.5, 0.01, "gyro_smoothing", 0.08)
        motion_form.addRow("Sensitivity", self.gyro_sensitivity)
        motion_form.addRow("Deadzone (°/s)", self.gyro_deadzone)
        motion_form.addRow("Smoothing (s)", self.gyro_smoothing)
        calibration_row = QVBoxLayout()
        self.gyro_calibrate = QPushButton("Calibrate gyro bias (keep still)")
        self.gyro_recenter = QPushButton("Recenter gyro")
        self.gyro_calibrate.clicked.connect(self._calibrate_gyro)
        self.gyro_recenter.clicked.connect(self._recenter_gyro)
        calibration_row.addWidget(self.gyro_calibrate)
        calibration_row.addWidget(self.gyro_recenter)
        motion_form.addRow(calibration_row)
        root.addWidget(motion_group)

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

    def _calibrate_gyro(self):
        success = self.mapper.calibrate_wiimote_gyro()
        self.status_label.setText(
            "Gyro bias calibrated from recent still samples."
            if success else "Not enough gyro samples yet. Keep the controller still and try again."
        )

    def _recenter_gyro(self):
        self.mapper.recenter_wiimote_gyro()
        self.status_label.setText("Gyro orientation recentered.")

    def _calibrate_nunchuk(self):
        center = self.mapper.calibrate_wiimote_nunchuk()
        if center is None:
            self.status_label.setText("Not enough Nunchuk samples. Keep the stick centered and try again.")
            return
        self.nunchuk_center_x.setValue(center[0])
        self.nunchuk_center_y.setValue(center[1])
        self.status_label.setText(f"Nunchuk center calibrated: X {center[0]}, Y {center[1]}.")

    def refresh_status(self):
        state = getattr(self.mapper, "wiimote_state", None)
        if state is None:
            self.status_label.setText("Waiting for Bluetooth input reports…")
            return
        extension = state.extension or ("Connected, identifying…" if state.extension_connected else "None")
        battery = "Unknown" if state.battery_percent is None else f"{state.battery_percent}%"
        gyro = "Detected" if state.motionplus_available else "Not detected"
        ir = f"{len(state.ir_points)} points"
        accel = state.accelerometer or {}
        rates = state.gyro.get("rates_dps") if state.gyro else None
        self.status_label.setText(
            f"Extension: {extension}    Battery: {battery}\n"
            f"MotionPlus: {gyro}    IR tracking: {ir}\n"
            f"Accelerometer: {accel or 'No sample'}    Gyro (°/s): {rates or 'No sample'}\n"
            f"Buttons: {', '.join(name for name, pressed in state.buttons.items() if pressed) or 'None'}"
        )
        enabled = bool(state.motionplus_available)
        for control in (self.gyro_stick, self.gyro_mouse, self.gyro_invert_x,
                        self.gyro_invert_y, self.gyro_sensitivity, self.gyro_deadzone,
                        self.gyro_smoothing, self.gyro_calibrate, self.gyro_recenter):
            control.setEnabled(enabled)
        self.nunchuk_group_enabled = state.extension == "nunchuk"
        self.nunchuk_calibrate.setEnabled(self.nunchuk_group_enabled)

    def get_settings(self) -> dict:
        values = {
            "gyro_to_right_stick": self.gyro_stick.isChecked(),
            "gyro_to_mouse": self.gyro_mouse.isChecked(),
            "tilt_to_right_stick": self.tilt_stick.isChecked(),
            "gyro_invert_x": self.gyro_invert_x.isChecked(),
            "gyro_invert_y": self.gyro_invert_y.isChecked(),
            "gyro_sensitivity": self.gyro_sensitivity.value(),
            "gyro_deadzone_dps": self.gyro_deadzone.value(),
            "gyro_smoothing": self.gyro_smoothing.value(),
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
        return values
