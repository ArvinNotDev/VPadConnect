"""Nintendo Wii Remote HID protocol decoding and report helpers.

This module deliberately contains only protocol-level code. HID transport,
controller lifecycle, settings and XInput mapping remain owned by VPadConnect's
existing components.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

WIIMOTE_VENDOR_ID = 0x057E
WIIMOTE_PRODUCT_IDS = frozenset({0x0306, 0x0330})
OUTPUT_PREFIX = 0x52
REPORT_STATUS = 0x20
REPORT_MEMORY = 0x21
REPORT_CORE = 0x30
REPORT_CORE_ACCEL = 0x31
REPORT_CORE_EXT8 = 0x32
REPORT_CORE_ACCEL_IR = 0x33
REPORT_CORE_EXT19 = 0x34
REPORT_CORE_ACCEL_EXT16 = 0x35
REPORT_CORE_IR_EXT9 = 0x36
REPORT_CORE_ACCEL_IR_EXT6 = 0x37

BUTTON_MASKS = {
    "two": 0x0001,
    "one": 0x0002,
    "b": 0x0004,
    "a": 0x0008,
    "minus": 0x0010,
    "home": 0x0080,
    "left": 0x0100,
    "right": 0x0200,
    "down": 0x0400,
    "up": 0x0800,
    "plus": 0x1000,
}

EXTENSION_IDS = {
    bytes.fromhex("0000a4200000"): "nunchuk",
    bytes.fromhex("0000a4200101"): "classic",
    bytes.fromhex("0000a6200005"): "motionplus",
}


def _as_int(value: Any) -> int | None:
    try:
        if isinstance(value, bool) or value is None:
            return None
        return int(value, 0) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        return None


def is_wiimote_device(device_info: dict | None) -> bool:
    """Return true for Nintendo RVL-CNT HID devices exposed by Windows."""
    if not isinstance(device_info, dict):
        return False
    vendor = _as_int(device_info.get("vendor_id"))
    product = _as_int(device_info.get("product_id"))
    if vendor == WIIMOTE_VENDOR_ID and product in WIIMOTE_PRODUCT_IDS:
        return True
    name = str(device_info.get("product_string") or device_info.get("manufacturer_string") or "")
    return vendor == WIIMOTE_VENDOR_ID and "RVL-CNT" in name.upper()


def normalize_input_report(data: bytes | bytearray | list[int] | None) -> bytes:
    """Normalize hidapi input while tolerating a Bluetooth HIDP transaction byte."""
    if data is None:
        return b""
    report = bytes(data)
    if report[:1] == b"\xA1":
        report = report[1:]
    return report


def output_report(report_id: int, *payload: int) -> bytes:
    """Build a Wii Remote Bluetooth output transaction."""
    return bytes((OUTPUT_PREFIX, int(report_id) & 0xFF, *(int(v) & 0xFF for v in payload)))


def set_report_mode(mode: int = REPORT_CORE_ACCEL_IR_EXT6) -> bytes:
    """Enable continuous reporting in the selected Wii Remote data mode."""
    return output_report(0x12, 0x04, mode)


def request_status() -> bytes:
    return output_report(0x15, 0x00)


def set_player_led(player: int = 1, rumble: bool = False) -> bytes:
    player = max(1, min(4, int(player)))
    return output_report(0x11, (0x10 << (player - 1)) | int(bool(rumble)))


def set_rumble(enabled: bool) -> bytes:
    return output_report(0x10, int(bool(enabled)))


def write_register(address: int, data: bytes) -> bytes:
    """Write up to 16 bytes to a Wii Remote memory-mapped register."""
    value = bytes(data)
    if not value or len(value) > 16:
        raise ValueError("Wii Remote register writes must contain 1..16 bytes")
    address = int(address) & 0xFFFFFF
    payload = (
        0x04, (address >> 16) & 0xFF, (address >> 8) & 0xFF,
        address & 0xFF, len(value), *value, *(0x00 for _ in range(16 - len(value))),
    )
    return output_report(0x16, *payload)


def read_register(address: int, size: int = 6) -> bytes:
    """Request up to 16 bytes from a Wii Remote memory-mapped register."""
    size = int(size)
    if not 1 <= size <= 16:
        raise ValueError("Wii Remote register reads must request 1..16 bytes")
    address = int(address) & 0xFFFFFF
    return output_report(
        0x17, 0x00, (address >> 16) & 0xFF,
        (address >> 8) & 0xFF, address & 0xFF, 0x00, size,
    )


def initialization_reports(player: int = 1, enable_ir: bool = True) -> tuple[bytes, ...]:
    """Return safe startup commands for buttons, battery, extension and IR."""
    reports = [
        set_player_led(player),
        request_status(),
        set_report_mode(REPORT_CORE_ACCEL_IR_EXT6),
    ]
    if enable_ir:
        reports.extend((
            output_report(0x13, 0x04),
            write_register(0xB00030, b"\x08"),
            write_register(0xB00000, b"\x02"),
            write_register(0xB0001A, b"\x63"),
            write_register(0xB00033, b"\x03"),
        ))
    # A Remote Plus exposes its internal MotionPlus ID at this address.
    reports.append(read_register(0xA600FA, 6))
    return tuple(reports)


def parse_button_word(report: bytes) -> dict[str, bool]:
    """Decode the active-high 16-bit core button word."""
    if len(report) < 3:
        return {}
    word = (report[1] << 8) | report[2]
    return {name: bool(word & mask) for name, mask in BUTTON_MASKS.items()}


def parse_accelerometer(report: bytes) -> dict[str, int] | None:
    """Decode the 10-bit accelerometer values from a core+accel report."""
    if len(report) < 6:
        return None
    return {
        "x": (report[3] << 2) | ((report[1] >> 5) & 0x03),
        "y": (report[4] << 2) | ((report[2] >> 4) & 0x02),
        "z": (report[5] << 2) | ((report[2] >> 5) & 0x02),
    }


def _stick_axis(value: int, center: int = 128, deadzone: float = 0.08) -> int:
    """Normalize an 8-bit stick axis to 0..255 with center/deadzone handling."""
    value = max(0, min(255, int(value)))
    center = max(1, min(254, int(center)))
    span = 127.0 if value >= center else float(center)
    delta = (value - center) / span
    threshold = max(0.0, min(0.5, float(deadzone)))
    magnitude = abs(delta)
    if magnitude <= threshold:
        return 128
    magnitude = (magnitude - threshold) / (1.0 - threshold)
    return max(0, min(255, int(round(128 + math.copysign(magnitude * 127, delta)))))


def parse_nunchuk(data: bytes, calibration: dict | None = None,
                   deadzone: float = 0.08) -> dict | None:
    """Decode the six-byte Nunchuk extension payload."""
    if len(data) < 6:
        return None
    calibration = calibration if isinstance(calibration, dict) else {}
    sx = _stick_axis(data[0], calibration.get("stick_x_center", 128), deadzone)
    sy = _stick_axis(data[1], calibration.get("stick_y_center", 128), deadzone)
    packed = data[5]
    accel = {
        "x": (data[2] << 2) | ((packed >> 2) & 0x03),
        "y": (data[3] << 2) | ((packed >> 4) & 0x03),
        "z": (data[4] << 2) | ((packed >> 6) & 0x03),
    }
    return {
        "left_stick": (sx, sy),
        "right_stick": (128, 128),
        "left_trigger": 0,
        "right_trigger": 0,
        "buttons": {"nunchuk_c": not bool(packed & 0x02),
                    "nunchuk_z": not bool(packed & 0x01)},
        "accelerometer": accel,
    }


def parse_classic(data: bytes) -> dict | None:
    """Decode the standard six-byte Classic Controller/Classic Pro payload."""
    if len(data) < 6:
        return None
    b0, b1, b2, b3, b4, b5 = data[:6]
    lx = b0 & 0x3F
    ly = b1 & 0x3F
    rx = ((b0 & 0xC0) >> 3) | ((b1 & 0xC0) >> 5) | ((b2 & 0x80) >> 7)
    ry = b2 & 0x1F
    lt = ((b2 & 0x60) >> 2) | ((b3 & 0xE0) >> 5)
    rt = b3 & 0x1F
    # Classic Controller digital contacts are active-low.
    buttons = {
        "classic_r": not bool(b4 & 0x02),
        "plus": not bool(b4 & 0x04),
        "home": not bool(b4 & 0x08),
        "minus": not bool(b4 & 0x10),
        "classic_l": not bool(b4 & 0x20),
        "down": not bool(b4 & 0x40),
        "right": not bool(b4 & 0x80),
        "zr": not bool(b5 & 0x01),
        "x": not bool(b5 & 0x02),
        "a": not bool(b5 & 0x04),
        "y": not bool(b5 & 0x08),
        "b": not bool(b5 & 0x10),
        "up": not bool(b5 & 0x20),
        "left": not bool(b5 & 0x40),
        "zl": not bool(b5 & 0x80),
    }
    return {
        "left_stick": (int(round(lx * 255 / 63)), int(round(ly * 255 / 63))),
        "right_stick": (int(round(rx * 255 / 31)), int(round(ry * 255 / 31))),
        "left_trigger": int(round(lt * 255 / 31)),
        "right_trigger": int(round(rt * 255 / 31)),
        "buttons": buttons,
        "accelerometer": None,
    }


def parse_motionplus(data: bytes) -> dict | None:
    """Decode one six-byte MotionPlus gyro frame (not an extension frame)."""
    if len(data) < 6 or not (data[5] & 0x02):
        return None
    raw = (
        data[0] | ((data[3] & 0xFC) << 6),
        data[1] | ((data[4] & 0xFC) << 6),
        data[2] | ((data[5] & 0xFC) << 6),
    )
    slow = (bool(data[3] & 0x01), bool(data[4] & 0x01), bool(data[5] & 0x01))
    rates = tuple(
        (value - 8192) / 13.768 * (1.0 if is_slow else (2000.0 / 440.0))
        for value, is_slow in zip(raw, slow)
    )
    return {"raw": raw, "slow": slow, "rates_dps": rates}


def parse_ir_points(data: bytes) -> tuple[tuple[int, int], ...]:
    """Decode four basic-mode IR coordinates; invalid 0x3ff points are omitted."""
    if len(data) < 10:
        return ()
    points = []
    for offset in (0, 5):
        x1, y1, packed, x2, y2 = data[offset:offset + 5]
        candidates = (
            (x1 | (((packed >> 4) & 0x03) << 8),
             y1 | (((packed >> 6) & 0x03) << 8)),
            (x2 | (((packed >> 0) & 0x03) << 8),
             y2 | (((packed >> 2) & 0x03) << 8)),
        )
        for x, y in candidates:
            if x != 0x3FF and y != 0x3FF and x <= 1023 and y <= 767:
                points.append((x, y))
    return tuple(points)


def parse_extension_id(data: bytes) -> str | None:
    """Identify known Wii extension signatures without guessing hardware revisions."""
    value = bytes(data[:6])
    return EXTENSION_IDS.get(value)


def parse_status_report(report: bytes) -> dict | None:
    if len(report) < 5 or report[0] != REPORT_STATUS:
        return None
    flags = report[3]
    return {
        "extension_connected": bool(flags & 0x02),
        "speaker_enabled": bool(flags & 0x04),
        "ir_enabled": bool(flags & 0x08),
        "low_battery": bool(flags & 0x01),
        "battery_raw": report[4],
        "battery_percent": max(0, min(100, int(round(report[4] * 100 / 255)))),
    }


@dataclass
class WiiRemoteState:
    buttons: dict[str, bool] = field(default_factory=dict)
    left_stick: tuple[int, int] = (128, 128)
    right_stick: tuple[int, int] = (128, 128)
    left_trigger: int = 0
    right_trigger: int = 0
    accelerometer: dict | None = None
    gyro: dict | None = None
    ir_points: tuple[tuple[int, int], ...] = ()
    extension: str | None = None
    extension_connected: bool = False
    motionplus_available: bool = False
    battery_percent: int | None = None
    low_battery: bool = False
    report_id: int | None = None
    extension_changed: bool = False


class WiiRemoteParser:
    """Stateful report decoder with extension hot-plug and MotionPlus discovery."""

    def __init__(self) -> None:
        self.state = WiiRemoteState()
        self._extension_memory_pending = False
        self._motionplus_memory_pending = False
        self._motionplus_probe_pending = True
        self.nunchuk_calibration = {"stick_x_center": 128, "stick_y_center": 128}
        self.nunchuk_deadzone = 0.08
        self._nunchuk_samples: list[tuple[int, int]] = []

    def configure_settings(self, settings: dict | None) -> None:
        settings = settings if isinstance(settings, dict) else {}
        self.nunchuk_calibration = {
            "stick_x_center": max(1, min(254, int(settings.get("nunchuk_stick_x_center", 128)))),
            "stick_y_center": max(1, min(254, int(settings.get("nunchuk_stick_y_center", 128)))),
        }
        self.nunchuk_deadzone = max(0.0, min(0.5, float(settings.get("nunchuk_deadzone", 0.08))))

    def calibrate_nunchuk_center(self) -> tuple[int, int] | None:
        if len(self._nunchuk_samples) < 10:
            return None
        count = len(self._nunchuk_samples)
        center_x = int(round(sum(sample[0] for sample in self._nunchuk_samples) / count))
        center_y = int(round(sum(sample[1] for sample in self._nunchuk_samples) / count))
        self.nunchuk_calibration = {
            "stick_x_center": max(1, min(254, center_x)),
            "stick_y_center": max(1, min(254, center_y)),
        }
        self._nunchuk_samples.clear()
        return self.nunchuk_calibration["stick_x_center"], self.nunchuk_calibration["stick_y_center"]

    def handle_report(self, data: bytes | bytearray | list[int]) -> tuple[WiiRemoteState, tuple[bytes, ...]]:
        report = normalize_input_report(data)
        if not report:
            return self.state, ()
        report_id = report[0]
        self.state.report_id = report_id
        commands: list[bytes] = []

        if report_id == REPORT_STATUS:
            status = parse_status_report(report)
            if status is None:
                return self.state, ()
            self.state.extension_connected = status["extension_connected"]
            self.state.battery_percent = status["battery_percent"]
            self.state.low_battery = status["low_battery"]
            if status["extension_connected"] and not self._extension_memory_pending:
                self._extension_memory_pending = True
                commands.extend((
                    write_register(0xA400F0, b"\x55"),
                    write_register(0xA400FB, b"\x00"),
                    read_register(0xA400FA, 6),
                ))
            elif not status["extension_connected"] and self.state.extension is not None:
                self.state.extension = None
                self.state.gyro = None
                self.state.motionplus_available = False
                self.state.left_stick = (128, 128)
                self.state.right_stick = (128, 128)
                self.state.left_trigger = 0
                self.state.right_trigger = 0
                self.state.extension_changed = True
                self._nunchuk_samples.clear()
                commands.append(set_report_mode())
            return self.state, tuple(commands)

        if report_id == REPORT_MEMORY:
            # 0x21: report ID, core buttons, size/error, address, then data.
            if len(report) >= 12 and (report[3] & 0x0F) == 0:
                address = (report[4] << 8) | report[5]
                payload = report[6:]
                if address == 0x00FA and self._extension_memory_pending:
                    extension = parse_extension_id(payload)
                    self.state.extension = extension
                    self.state.motionplus_available = extension == "motionplus" or self.state.motionplus_available
                    self.state.extension_changed = True
                    self._extension_memory_pending = False
                    commands.append(set_report_mode())
                    if extension == "motionplus":
                        self.state.motionplus_available = True
                        self._motionplus_memory_pending = True
                        commands.extend((
                            write_register(0xA400F0, b"\x55"),
                            write_register(0xA400FE, b"\x04"),
                            read_register(0xA400FA, 6),
                        ))
                elif address == 0x00FA and self._motionplus_memory_pending:
                    extension = parse_extension_id(payload)
                    self.state.extension = extension or "motionplus"
                    self.state.motionplus_available = True
                    self.state.extension_changed = True
                    self._motionplus_memory_pending = False
                    commands.append(set_report_mode())
                elif address == 0x00FA and self._motionplus_probe_pending:
                    self._motionplus_probe_pending = False
                    if parse_extension_id(payload) == "motionplus":
                        self.state.motionplus_available = True
                        self.state.extension = "motionplus"
                        self.state.extension_changed = True
                        self._motionplus_memory_pending = True
                        commands.extend((
                            write_register(0xA600F0, b"\x55"),
                            write_register(0xA600FE, b"\x04"),
                            read_register(0xA400FA, 6),
                        ))
            return self.state, tuple(commands)

        buttons = parse_button_word(report)
        self.state.buttons = buttons
        self.state.gyro = None
        self.state.ir_points = ()

        if report_id in (REPORT_CORE_ACCEL, REPORT_CORE_ACCEL_IR,
                         REPORT_CORE_ACCEL_EXT16, REPORT_CORE_ACCEL_IR_EXT6):
            self.state.accelerometer = parse_accelerometer(report)

        if report_id in (REPORT_CORE_ACCEL_IR, REPORT_CORE_IR_EXT9):
            self.state.ir_points = parse_ir_points(report[6:16] if report_id == REPORT_CORE_ACCEL_IR else report[3:13])
        elif report_id == REPORT_CORE_ACCEL_IR_EXT6 and len(report) >= 22:
            self.state.ir_points = parse_ir_points(report[6:16])

        extension_data = b""
        if report_id == REPORT_CORE_EXT8 and len(report) >= 11:
            extension_data = report[3:11]
        elif report_id == REPORT_CORE_EXT19 and len(report) >= 22:
            extension_data = report[3:22]
        elif report_id == REPORT_CORE_ACCEL_EXT16 and len(report) >= 22:
            extension_data = report[6:22]
        elif report_id == REPORT_CORE_IR_EXT9 and len(report) >= 22:
            extension_data = report[13:22]
        elif report_id == REPORT_CORE_ACCEL_IR_EXT6 and len(report) >= 22:
            extension_data = report[16:22]

        if extension_data:
            extension = None
            if self.state.motionplus_available:
                self.state.gyro = parse_motionplus(extension_data[:6])
            if self.state.gyro is None and self.state.extension in ("nunchuk", "motionplus"):
                raw_extension = extension_data[:6]
                if len(raw_extension) >= 2:
                    self._nunchuk_samples.append((raw_extension[0], raw_extension[1]))
                    if len(self._nunchuk_samples) > 120:
                        del self._nunchuk_samples[:len(self._nunchuk_samples) - 120]
                extension = parse_nunchuk(
                    raw_extension, self.nunchuk_calibration, self.nunchuk_deadzone
                )
            elif self.state.extension == "nunchuk":
                raw_extension = extension_data[:6]
                if len(raw_extension) >= 2:
                    self._nunchuk_samples.append((raw_extension[0], raw_extension[1]))
                    if len(self._nunchuk_samples) > 120:
                        del self._nunchuk_samples[:len(self._nunchuk_samples) - 120]
                extension = parse_nunchuk(
                    raw_extension, self.nunchuk_calibration, self.nunchuk_deadzone
                )
            elif self.state.extension == "classic":
                extension = parse_classic(extension_data[:6])
            if extension:
                self.state.buttons.update(extension["buttons"])
                self.state.left_stick = extension["left_stick"]
                self.state.right_stick = extension["right_stick"]
                self.state.left_trigger = extension["left_trigger"]
                self.state.right_trigger = extension["right_trigger"]
                if extension.get("accelerometer"):
                    self.state.accelerometer = extension["accelerometer"]

        if self.state.extension not in ("nunchuk", "classic"):
            self.state.left_stick = (128, 128)
            self.state.right_stick = (128, 128)
            self.state.left_trigger = 0
            self.state.right_trigger = 0
        self.state.extension_changed = False
        return self.state, tuple(commands)


def build_generic_report(state: WiiRemoteState) -> bytes:
    """Encode parsed Wii inputs into the existing generic HID profile layout."""
    report = bytearray(13)
    lx, ly = state.left_stick
    rx, ry = state.right_stick
    report[2:8] = bytes((
        max(0, min(255, lx)), max(0, min(255, ly)),
        max(0, min(255, rx)), max(0, min(255, ry)),
        max(0, min(255, state.left_trigger)),
        max(0, min(255, state.right_trigger)),
    ))
    buttons = state.buttons
    source_states = {
        "cross": buttons.get("a", False),
        "circle": buttons.get("b", False),
        "square": buttons.get("one", False) or buttons.get("x", False),
        "triangle": buttons.get("two", False) or buttons.get("y", False),
        "l1": buttons.get("nunchuk_c", False) or buttons.get("classic_l", False),
        "r1": buttons.get("nunchuk_z", False) or buttons.get("classic_r", False),
        "share": buttons.get("home", False),
        "option": buttons.get("plus", False),
        "l3": buttons.get("zl", False),
        "r3": buttons.get("zr", False),
        "minus": buttons.get("minus", False),
        "plus": buttons.get("plus", False),
        "home": buttons.get("home", False),
        "nunchuk_c": buttons.get("nunchuk_c", False),
        "nunchuk_z": buttons.get("nunchuk_z", False),
        "classic_l": buttons.get("classic_l", False),
        "classic_r": buttons.get("classic_r", False),
        "zl": buttons.get("zl", False),
        "zr": buttons.get("zr", False),
    }
    for bit, pressed in enumerate(source_states.values()):
        if pressed:
            report[8 + bit // 8] |= 1 << (bit % 8)
    dpad_directions = ("up", "right", "down", "left")
    pressed = {name for name in dpad_directions if state.buttons.get(name, False)}
    hat_values = {
        frozenset(): 8, frozenset(("up",)): 0, frozenset(("up", "right")): 1,
        frozenset(("right",)): 2, frozenset(("right", "down")): 3,
        frozenset(("down",)): 4, frozenset(("down", "left")): 5,
        frozenset(("left",)): 6, frozenset(("left", "up")): 7,
    }
    report[12] = hat_values.get(frozenset(pressed), 8)
    return bytes(report)


class WiiMotionProcessor:
    """Small gyro integrator with stationary calibration and a recenterable origin."""

    def __init__(self) -> None:
        self.center_rates = [0.0, 0.0, 0.0]
        self.orientation = [0.0, 0.0]
        self._origin = [0.0, 0.0]
        self._filtered_rates = [0.0, 0.0, 0.0]
        self._samples: list[tuple[float, float, float]] = []

    def reset(self) -> None:
        self.orientation[:] = (0.0, 0.0)
        self._origin[:] = (0.0, 0.0)
        self._filtered_rates[:] = (0.0, 0.0, 0.0)
        self._samples.clear()

    def update(
        self,
        gyro: dict | None,
        dt: float,
        sensitivity: float = 1.0,
        deadzone_dps: float = 1.5,
        smoothing: float = 0.08,
        invert_x: bool = False,
        invert_y: bool = False,
    ) -> tuple[int, int]:
        if not isinstance(gyro, dict):
            return self.to_stick(invert_x, invert_y)
        rates = gyro.get("rates_dps")
        if not isinstance(rates, (tuple, list)) or len(rates) != 3:
            return self.to_stick(invert_x, invert_y)
        rates = tuple(float(value) for value in rates)
        self._samples.append(rates)
        if len(self._samples) > 180:
            del self._samples[:len(self._samples) - 180]

        dt = max(0.0005, min(0.05, float(dt)))
        sensitivity = max(0.05, min(8.0, float(sensitivity)))
        deadzone = max(0.0, min(25.0, float(deadzone_dps)))
        smoothing = max(0.0, min(0.5, float(smoothing)))
        alpha = 1.0 if smoothing <= 0 else 1.0 - math.exp(-dt / smoothing)

        for index, value in enumerate(rates):
            value -= self.center_rates[index]
            if abs(value) < deadzone:
                value = 0.0
            self._filtered_rates[index] += (value - self._filtered_rates[index]) * alpha

        # With the remote held like a pointer, Z rotation steers horizontally
        # and X rotation steers vertically. Calibration removes per-unit bias.
        self.orientation[0] += self._filtered_rates[2] * dt * sensitivity
        self.orientation[1] += self._filtered_rates[0] * dt * sensitivity
        self.orientation[0] = max(-90.0, min(90.0, self.orientation[0]))
        self.orientation[1] = max(-90.0, min(90.0, self.orientation[1]))
        return self.to_stick(invert_x, invert_y)

    def to_stick(self, invert_x: bool = False, invert_y: bool = False) -> tuple[int, int]:
        x_angle = self.orientation[0] - self._origin[0]
        y_angle = self.orientation[1] - self._origin[1]
        x = max(-1.0, min(1.0, x_angle / 45.0))
        y = max(-1.0, min(1.0, y_angle / 45.0))
        if invert_x:
            x = -x
        if invert_y:
            y = -y
        return (
            max(0, min(255, int(round(128 + x * 127)))),
            max(0, min(255, int(round(128 - y * 127)))),
        )

    def calibrate(self) -> bool:
        """Estimate gyro bias from the recent stationary sample window."""
        if len(self._samples) < 10:
            return False
        self.center_rates = [
            sum(sample[axis] for sample in self._samples) / len(self._samples)
            for axis in range(3)
        ]
        self._filtered_rates[:] = (0.0, 0.0, 0.0)
        return True

    def recenter(self) -> None:
        self._origin = list(self.orientation)
