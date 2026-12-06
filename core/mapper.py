import json
import logging
import math
import time
from typing import Tuple

try:
    import keyboard as _keyboard
except Exception:
    _keyboard = None

from core.emulator import EmulateX360, EmulateKeyboard
from core.emulator import media_functions, custom_commands
from core.controller import resolve_sony_input_report_index, interpret_dualshock4_battery
from core.input_layout import (
    apply_analog_layout,
    apply_stick_inversion,
    merge_legacy_joystick_inversion,
    resolve_stick_inversion_settings,
    decode_button_polarity,
    normalize_controller_layout,
    resolve_digital_source_states,
    resolve_x360_button_states,
)
from core.input_actions import InputActionDispatcher
from core.dualsense_lightbar import resolve_lightbar_color
from core.dualsense_gyro import (
    DualSenseGyroSteering, DualShock4GyroSteering,
    decode_dualsense_motion, decode_dualshock4_motion,
    is_dualsense, is_dualshock4,
)
from core.mouse import Mouse, MouseMotion
from core.dualsense_touchpad import DualSenseTouchpadMouse
from core.utils.controller_monitor import controllerMonitor
from core.utils.hotkey_commander import HotkeyCommander
from core.utils.paths import resource_path
from core.wiimote import (
    WiiRemoteParser, accelerometer_tilt_to_stick, build_generic_report,
    set_player_led, set_rumble,
)

logger = logging.getLogger("vpadconnect.mapper")


class Mapper:
    """
    Maps input from a physical HID controller to an emulator (X360 or keyboard).
    """

    # A small fixed deadzone prevents sensor noise and tiny involuntary stick
    # movements from moving the desktop cursor. The output is rescaled so the
    # usable stick range still reaches full speed.
    MOUSE_DEADZONE = 0.10

    def __init__(
        self,
        controller,
        controller_type,
        emulate_to,
        settings,
        controllers_page,
        hotkey_page,
        debug: bool = False,
        lightbar_output=None,
        raw_hid_report_callback=None,
    ):
        self.controller = controller
        self.controller_type = controller_type
        self._connected = False
        self.debug = bool(debug)
        self.settings = settings
        self.controllers_page = controllers_page
        self.raw_hid_report_callback = raw_hid_report_callback
        self._last_raw_report_log_at = 0.0
        self._last_raw_hid_stream_at = 0.0
        self._last_debug_state_log_at = 0.0

        self.mouse_mode = False
        self.mouse_mode_hotkey = False
        self._mouse_active = False
        self._mouse_motion = MouseMotion(smoothing_ms=4.0)

        self._prev_back = False
        self._prev_r3 = False
        self._prev_a = False
        self._prev_b = False
        self._last_battery = None
        self._battery_state = None
        self.lightbar_output = lightbar_output
        self.gyro_steering = None
        self.touchpad_mouse = None
        self.wiimote_parser = WiiRemoteParser() if controller_type == "WiiRemote" else None
        self.wiimote_state = None
        self.wiimote_settings = {}
        self._wiimote_last_report_at = None
        self._wiimote_accel_filtered: dict[str, float] | None = None
        self._wiimote_ir_position = None
        self._wiimote_prev_ir_a = False
        self._wiimote_prev_ir_b = False
        if self.wiimote_parser is not None:
            getter = getattr(settings, "get_controller_wiimote_settings", None)
            if callable(getter):
                try:
                    self.wiimote_settings = getter(controller.stable_id)
                except Exception:
                    logger.debug("Could not load Wii Remote settings", exc_info=True)
            self.wiimote_parser.configure_settings(self.wiimote_settings)
        if is_dualsense(controller.vendor_id, controller.product_id):
            try:
                touchpad_settings = settings.get_controller_touchpad_settings(
                    controller.stable_id
                )
            except (AttributeError, TypeError):
                touchpad_settings = {}
            self.touchpad_mouse = DualSenseTouchpadMouse(**touchpad_settings)
        try:
            self.lightbar_settings = settings.get_controller_lightbar_settings(
                controller.stable_id
            )
        except (AttributeError, TypeError):
            self.lightbar_settings = {
                "enabled": False,
                "color": "#8B5CF6",
                "battery_mode": False,
                "charging_indication": False,
            }

        if emulate_to == "x360":
            self.emulator = EmulateX360(
                controller.device_path,
                controller.name,
                hotkey_page.hotkey,
                rumble_enabled=(controller_type in ("Dualsense", "Dualshock4")),
                rumble_transport=controller.transport,
                rumble_controller_key=controller.stable_id,
                vibration_enabled=settings.get_vibration_enabled(),
                rumble_controller_type=controller_type,
                rumble_callback=(
                    (lambda enabled: controller.queue_output_report(set_rumble(enabled)))
                    if controller_type == "WiiRemote" else None
                ),
            )
            if controller_type == "WiiRemote":
                self.emulator.is_wiimote = True
                self.emulator.wiimote_state = None
                try:
                    player = max(1, min(4, int(self.wiimote_settings.get("player_led", 1))))
                    self.controller.queue_output_report(set_player_led(player))
                except (TypeError, ValueError):
                    logger.debug("Invalid Wii Remote player LED setting", exc_info=True)
            if is_dualsense(controller.vendor_id, controller.product_id) or is_dualshock4(controller.vendor_id, controller.product_id):
                try:
                    gyro_settings = settings.get_controller_gyro_settings(controller.stable_id)
                except (AttributeError, TypeError):
                    gyro_settings = {}
                gyro_class = DualShock4GyroSteering if controller_type == "Dualshock4" else DualSenseGyroSteering
                self.gyro_steering = gyro_class(
                    enabled=gyro_settings.get("enabled", False),
                    sensitivity=gyro_settings.get("sensitivity", 0.4),
                    deadzone_degrees=gyro_settings.get("deadzone_degrees", 0.0),
                    center_gravity=gyro_settings.get("center_gravity"),
                    factory_calibration=getattr(controller, "sensor_calibration", None),
                )
                self.emulator.gyro_steering = self.gyro_steering
                self.emulator.gyro_controller_id = controller.stable_id
            controllers_page.add_x360_instance(self.emulator)
            hotkey_page.add_x360_instance(self.emulator)
        elif emulate_to == "keyboard":
            self.emulator = EmulateKeyboard()
        else:
            raise ValueError(f"Invalid emulate_to target: {emulate_to}")

        self.controller_config = self._load_json(f"{controller_type}.json")
        try:
            saved_layout = settings.get_controller_layout_settings(
                controller.stable_id
            )
        except (AttributeError, TypeError):
            saved_layout = {}
        try:
            legacy_joystick_inversion = settings.get_joystick_invertion()
        except (AttributeError, TypeError):
            legacy_joystick_inversion = ((False, False), (False, False))
        saved_layout = merge_legacy_joystick_inversion(
            saved_layout, legacy_joystick_inversion
        )
        self.controller_layout = normalize_controller_layout(
            saved_layout, self.controller_config
        )
        self.input_action_dispatcher = InputActionDispatcher()
        if self.lightbar_output is not None:
            self._apply_lightbar()

    # -------------------------------------------------------------------------
    # Lifecycle
    # -------------------------------------------------------------------------

    def _load_json(self, filename: str) -> dict:
        """
        Load controller profile from the profiles directory.
        """
        try:
            with resource_path("profiles", filename).open("r", encoding="utf-8") as config:
                return json.load(config)
        except FileNotFoundError:
            logger.warning("Controller profile '%s' not found.", filename)
            return {}
        except json.JSONDecodeError:
            logger.error("Controller profile '%s' contains invalid JSON.", filename)
            return {}

    def start(self) -> None:
        """Begin processing HID reports for this controller."""
        if not self._connected:
            self._connected = True
            logger.info("Started mapping for %s (%s)", self.controller.name, self.controller_type)
            if self._debug_enabled():
                logger.debug("Mapping profile loaded for %s: %s", self.controller.name, self.controller_config.keys())

    def stop(self) -> None:
        """
        Stop processing HID reports and shut down the emulator if supported.
        """
        if self._connected:
            logger.info("Stopped mapping for %s", self.controller.name)
        self._connected = False
        self._mouse_motion.reset()
        touchpad_mouse = getattr(self, "touchpad_mouse", None)
        if touchpad_mouse is not None:
            touchpad_mouse.reset()
        try:
            self.input_action_dispatcher.release_all()
        except Exception:
            logger.debug("Could not release mapped keyboard/mouse inputs", exc_info=True)
        if self.gyro_steering is not None:
            self.gyro_steering.reset()
        if self.wiimote_parser is not None:
            try:
                self.controller.queue_output_report(set_rumble(False))
            except Exception:
                pass

        emulator = getattr(self, "emulator", None)
        if emulator is not None:
            shutdown = getattr(emulator, "shutdown", None)
            if callable(shutdown):
                try:
                    shutdown()
                except Exception:
                    logger.exception(
                        "Failed to shut down emulator for %s", self.controller.name
                    )
            # Keep the lightweight emulator wrapper for existing Mapper
            # consumers. EmulateX360.shutdown() has already dropped its
            # v_x360 reference, so no ViGEm target remains while this Mapper
            # continues as a battery-only HID monitor.

    # -------------------------------------------------------------------------
    # HID entry points
    # -------------------------------------------------------------------------

    def handle_hid_data(self, data: bytes) -> None:
        """Dispatch raw HID report to the appropriate handler."""
        if self.wiimote_parser is None:
            self._handle_battery_report(data)
        elif not self._connected or self.emulator is None:
            self._handle_wiimote_battery_report(data)
            return

        if not self._connected or self.emulator is None:
            return

        # Raw report capture is opt-in. File logging stays capped at 10 Hz,
        # while the live terminal callback is rate-limited separately so it can
        # show responsive updates without flooding the Qt event queue.
        try:
            raw_debug = bool(self.settings.get_raw_hid_debug())
        except Exception:
            raw_debug = False
        now = time.monotonic()
        if raw_debug:
            report = bytes(data)
            callback = self.raw_hid_report_callback
            if callback is not None and now - self._last_raw_hid_stream_at >= (1.0 / 30.0):
                try:
                    callback(self.controller.name, report)
                except Exception:
                    logger.debug("Could not publish a raw HID report to the live terminal", exc_info=True)
                self._last_raw_hid_stream_at = now

            if now - self._last_raw_report_log_at >= 0.1:
                preview = report[:64].hex(" ")
                suffix = " …" if len(report) > 64 else ""
                logger.debug(
                    "RAW HID controller=%s length=%d bytes=%s%s",
                    self.controller.name, len(report), preview, suffix,
                )
                self._last_raw_report_log_at = now

        touchpad_mouse = getattr(self, "touchpad_mouse", None)
        if touchpad_mouse is not None:
            try:
                touchpad_mouse.process(data)
            except Exception:
                logger.debug("DualSense touchpad processing failed", exc_info=True)

        if self.wiimote_parser is not None:
            self._handle_wiimote_input(data)
            return

        if isinstance(self.emulator, EmulateX360):
            self._handle_x360_input(data)
        else:
            self._handle_keyboard_input(data)

    def _handle_wiimote_battery_report(self, data: bytes) -> None:
        """Keep Wii Remote status/battery polling active while XInput is paused."""
        parser = self.wiimote_parser
        if parser is None:
            return
        state, commands = parser.handle_report(data)
        for packet in commands:
            try:
                self.controller.queue_output_report(packet)
            except Exception:
                logger.debug("Could not queue Wii Remote status response", exc_info=True)
        if state.battery_percent is not None:
            self._publish_battery(state.battery_percent, False)

    def _handle_battery_report(self, data: bytes) -> None:
        """Decode battery telemetry independently from virtual controller output."""
        report = list(data)
        if len(report) < 10:
            return
        battery_cfg = self.controller_config.get("battery_status", {})
        percent_cfg = battery_cfg.get("percent", {})
        if percent_cfg.get("byte") is None:
            return
        battery_index = self._battery_report_index(
            percent_cfg.get("byte"), report=report
        )
        battery_available = (
            self.controller_type != "Dualshock4"
            or battery_index is None
            or battery_index < len(report)
        )
        if not battery_available or battery_index is None:
            return

        raw_battery = self._read_byte_safe(report, battery_index)
        percent, charging = self._interpret_battery(raw_battery)
        if percent is None:
            return
        self._publish_battery(percent, charging)
        state = (int(percent), bool(charging))
        if state != self._battery_state:
            self._battery_state = state
            self._apply_lightbar()

    def _handle_wiimote_input(self, data: bytes) -> None:
        """Decode Wii Remote reports and feed the established XInput mapper."""
        parser = self.wiimote_parser
        if parser is None:
            return
        state, commands = parser.handle_report(data)
        self.wiimote_state = state
        self.emulator.wiimote_state = state
        for packet in commands:
            try:
                self.controller.queue_output_report(packet)
            except Exception:
                logger.debug("Could not queue Wii Remote output report", exc_info=True)

        if state.battery_percent is not None:
            self._publish_battery(state.battery_percent, False)
        if state.report_id in (0x20, 0x21):
            return
        if state.report_id not in (0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37):
            return

        now = time.monotonic()
        dt = 0.008 if self._wiimote_last_report_at is None else max(
            0.0005, min(0.05, now - self._wiimote_last_report_at)
        )
        self._wiimote_last_report_at = now
        options = self.wiimote_settings if isinstance(self.wiimote_settings, dict) else {}

        if options.get("tilt_to_right_stick", False) and state.accelerometer:
            accel_g = state.accelerometer_g or {
                "x": (float(state.accelerometer["x"]) - 512.0) / 104.0,
                "y": (float(state.accelerometer["y"]) - 512.0) / 104.0,
                "z": (float(state.accelerometer["z"]) - 512.0) / 104.0,
            }
            smoothing = 0.055
            alpha = 1.0 - math.exp(-dt / smoothing)
            if self._wiimote_accel_filtered is None:
                self._wiimote_accel_filtered = dict(accel_g)
            else:
                for axis in ("x", "y", "z"):
                    previous = self._wiimote_accel_filtered.get(axis, accel_g[axis])
                    self._wiimote_accel_filtered[axis] = (
                        previous + (float(accel_g[axis]) - previous) * alpha
                    )
            state.right_stick = accelerometer_tilt_to_stick(
                self._wiimote_accel_filtered
            )
        elif not options.get("tilt_to_right_stick", False):
            self._wiimote_accel_filtered = None

        if options.get("ir_pointer_enabled", False):
            ir_a = bool(state.buttons.get("a") or state.buttons.get("classic_a"))
            ir_b = bool(state.buttons.get("b") or state.buttons.get("classic_b"))
            try:
                if ir_a and not self._wiimote_prev_ir_a:
                    Mouse.leftClick()
                if ir_b and not self._wiimote_prev_ir_b:
                    Mouse.rightClick()
            except Exception:
                logger.debug("Wii Remote IR mouse button update failed", exc_info=True)
            self._wiimote_prev_ir_a = ir_a
            self._wiimote_prev_ir_b = ir_b

        if options.get("ir_pointer_enabled", False) and len(state.ir_points) >= 2:
            points = state.ir_points
            target_x = sum(point[0] for point in points) / len(points)
            target_y = sum(point[1] for point in points) / len(points)
            smoothing = max(0.0, min(0.5, float(options.get("ir_smoothing", 0.04))))
            alpha = 1.0 if smoothing <= 0 else 1.0 - math.exp(-dt / smoothing)
            if self._wiimote_ir_position is None:
                self._wiimote_ir_position = (target_x, target_y)
            else:
                old_x, old_y = self._wiimote_ir_position
                self._wiimote_ir_position = (
                    old_x + (target_x - old_x) * alpha,
                    old_y + (target_y - old_y) * alpha,
                )
            screen_width, screen_height = Mouse.size()
            sensitivity = max(0.25, min(2.0, float(options.get("ir_sensitivity", 1.0))))
            x_min = int(options.get("ir_x_min", 0))
            x_max = max(x_min + 1, int(options.get("ir_x_max", 1023)))
            y_min = int(options.get("ir_y_min", 0))
            y_max = max(y_min + 1, int(options.get("ir_y_max", 767)))
            x_normalized = (self._wiimote_ir_position[0] - x_min) / (x_max - x_min)
            y_normalized = (self._wiimote_ir_position[1] - y_min) / (y_max - y_min)
            x = 0.5 + (x_normalized - 0.5) * sensitivity
            y = 0.5 + (y_normalized - 0.5) * sensitivity
            if options.get("ir_invert_y", False):
                y = 1.0 - y
            try:
                Mouse.move(
                    max(0, min(screen_width - 1, int(round(x * (screen_width - 1))))),
                    max(0, min(screen_height - 1, int(round(y * (screen_height - 1))))),
                    duration=0,
                )
            except Exception:
                logger.debug("Wii Remote IR pointer update failed", exc_info=True)

        self._handle_x360_input(build_generic_report(state))

    def configure_wiimote(self, settings: dict) -> None:
        """Apply Wii Remote options without reopening its Bluetooth HID device."""
        if self.wiimote_parser is None:
            return
        self.wiimote_settings = dict(settings or {})
        self.wiimote_parser.configure_settings(self.wiimote_settings)
        try:
            player = max(1, min(4, int(self.wiimote_settings.get("player_led", 1))))
            self.controller.queue_output_report(set_player_led(player))
        except (TypeError, ValueError):
            logger.debug("Invalid Wii Remote player LED setting", exc_info=True)

    def calibrate_wiimote_nunchuk(self) -> tuple[int, int] | None:
        return self.wiimote_parser.calibrate_nunchuk_center() if self.wiimote_parser else None

    def handle_error(self, msg: str) -> None:
        """Handle device-level errors."""
        logger.error("Device error from %s: %s", self.controller.name, msg)
        self.stop()

    def configure_touchpad(self, settings: dict) -> None:
        """Apply per-controller touchpad preferences without restarting HID."""
        if self.touchpad_mouse is not None:
            self.touchpad_mouse.configure(settings)

    def configure_gyro(self, settings: dict) -> None:
        """Apply persisted per-controller gyro settings without restarting HID."""
        if self.gyro_steering is not None:
            self.gyro_steering.configure(
                enabled=bool(settings.get("enabled", False)),
                sensitivity=settings.get("sensitivity", 0.4),
                deadzone_degrees=settings.get("deadzone_degrees", 0.0),
                center_gravity=settings.get("center_gravity"),
            )

    def set_gyro_factory_calibration(self, report: bytes) -> None:
        if self.gyro_steering is not None:
            self.gyro_steering.set_factory_calibration(report)

    def _debug_enabled(self) -> bool:
        try:
            return bool(self.settings.get_developer_debug())
        except Exception:
            return self.debug

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    @staticmethod
    def _clamp(v: int, lo: int, hi: int) -> int:
        return max(lo, min(hi, v))

    @staticmethod
    def _scale_stick_0_255_to_x360(val: int, invert_y: bool) -> int:
        """
        Convert 0–255 axis value to XInput signed 16‑bit range.
        """
        centered = float(val) - 128.0
        normalized = -centered / 127.0 if invert_y else centered / 127.0
        scaled = int(round(normalized * 32767.0))
        return int(Mapper._clamp(scaled, -32768, 32767))

    def _steering_x_input(self, analog_x: int, report: bytes) -> int:
        """Use gyro only for DualSense left-stick X when the feature is enabled."""
        steering = self.gyro_steering
        if steering is None or not steering.enabled:
            # Preserve the original stick path exactly and skip sensor work
            # entirely while this optional feature is disabled.
            return analog_x
        if self.controller_type == "Dualshock4":
            motion = decode_dualshock4_motion(report)
            if motion is None:
                # Bluetooth minimal report 0x01 has buttons but no sensor data.
                return analog_x
        else:
            motion = decode_dualsense_motion(report)
            if motion is None:
                return 0
        return steering.update(motion)

    @staticmethod
    def _mouse_response(value: float) -> float:
        """Give fine stick movement precision while retaining full-speed travel."""
        value = max(-1.0, min(1.0, float(value)))
        return math.copysign(abs(value) ** 1.35, value)

    @staticmethod
    def _mouse_deadzone(value: float, deadzone: float = MOUSE_DEADZONE) -> float:
        """Remove a fixed center deadzone and preserve the full output range."""
        value = max(-1.0, min(1.0, float(value)))
        deadzone = max(0.0, min(0.99, float(deadzone)))
        magnitude = abs(value)
        if magnitude <= deadzone:
            return 0.0

        remapped = (magnitude - deadzone) / (1.0 - deadzone)
        return math.copysign(remapped, value)

    def _read_byte_safe(self, report: list[int], idx: int | None) -> int:
        """
        Safely read a byte from a HID report by index.
        """
        if idx is None or idx < 0 or idx >= len(report):
            return 0
        return report[idx]

    def _get_button_from_cfg(self, report: list[int], cfg: dict | None) -> bool:
        """
        Decode a digital button state from the report using a mapping entry.
        """
        if cfg is None:
            return False

        byte_idx = cfg.get("index", cfg.get("byte"))
        byte_idx = self._input_report_index(byte_idx, report)
        val = self._read_byte_safe(report, byte_idx)

        mask = cfg.get("mask")
        if mask is not None:
            mask_int = int(mask, 16) if isinstance(mask, str) else int(mask)
            val &= mask_int

        if "value" in cfg:
            return val == cfg["value"]
        return val != 0

    def _get_dpad_from_hat(self, report: list[int], cfg: dict | None) -> Tuple[bool, bool, bool, bool]:
        """
        Decode a hat‑switch style D‑Pad into individual directions.
        """
        if cfg is None:
            return False, False, False, False

        byte_idx = cfg.get("byte")
        byte_idx = self._input_report_index(byte_idx, report)
        raw_val = self._read_byte_safe(report, byte_idx)

        mask = cfg.get("mask", 0x0F)
        if isinstance(mask, str):
            mask = int(mask, 16)

        hat_val = raw_val & mask

        up = hat_val in (0, 1, 7)
        down = hat_val in (3, 4, 5)
        right = hat_val in (1, 2, 3)
        left = hat_val in (5, 6, 7)

        return up, down, left, right

    def _apply_deadzone(
        self,
        raw_x: int,
        raw_y: int,
        deadzone: float,
        invertion: Tuple[bool, bool],
    ) -> Tuple[int, int]:
        """
        Apply radial deadzone and axis inversion, then scale to XInput space.
        """
        invert_x, invert_y = invertion

        cx = raw_x - 128
        cy = raw_y - 128

        if abs(cx) < deadzone * 127:
            cx = 0
        if abs(cy) < deadzone * 127:
            cy = 0

        x_scaled = self._scale_stick_0_255_to_x360(cx + 128, invert_x)
        y_scaled = self._scale_stick_0_255_to_x360(cy + 128, invert_y)

        return x_scaled, y_scaled

    def _apply_button_invertion(self, button: bool, invert: bool) -> bool:
        """
        Optionally invert a digital button state.
        """
        return not button if invert else button

    # -------------------------------------------------------------------------
    # X360 mapping (physical HID)
    # -------------------------------------------------------------------------
    def _interpret_battery(self, battery_byte):
        battery_level = battery_byte & 0x0F  # Lower 4 bits
        charging_state = (battery_byte >> 4) & 0x0F  # Upper 4 bits

        if self.controller_type == "Dualsense":
            if charging_state == 0x02:
                return 100, False
            if charging_state in (0x00, 0x01):
                return min(100, battery_level * 10 + 5), charging_state == 0x01
            return 0, False
        if self.controller_type == "Dualshock4":
            return interpret_dualshock4_battery(battery_byte)

        is_charging = (charging_state == 0x02)

        if battery_level == 0x0A:
            percent = 100
        elif battery_level <= 0x09:
            percent = battery_level * 10
        else:
            percent = 100

        # If charging and level shows 9, might actually be full
        if is_charging and battery_level == 0x09:
            percent = 100

        return percent, is_charging

    def _input_report_index(self, configured_index, report=None):
        """Resolve a profile index against this controller's actual input report."""
        return resolve_sony_input_report_index(
            self.controller_type,
            configured_index,
            report,
            getattr(self.controller, "transport", None),
        )

    def _battery_report_index(self, configured_index, report=None):
        """Resolve the battery byte using the same transport-aware layout as input."""
        return self._input_report_index(configured_index, report)

    def configure_lightbar(self, settings: dict) -> None:
        """Apply updated per-controller Lightbar preferences from the UI."""
        self.lightbar_settings = dict(settings)
        self._apply_lightbar()

    def _apply_lightbar(self) -> None:
        if self.lightbar_output is None:
            return
        color, enabled = resolve_lightbar_color(
            self.lightbar_settings, self._battery_state
        )
        self.lightbar_output.set_color(color, enabled=enabled)

    def configure_layout(self, layout: dict) -> None:
        """Apply a newly saved layout without restarting HID polling."""
        try:
            legacy_joystick_inversion = self.settings.get_joystick_invertion()
        except (AttributeError, TypeError):
            legacy_joystick_inversion = ((False, False), (False, False))
        layout = merge_legacy_joystick_inversion(
            layout, legacy_joystick_inversion
        )
        updated = normalize_controller_layout(layout, self.controller_config)
        self.input_action_dispatcher.release_all()
        self.controller_layout = updated

    def _resolve_x360_button_states(
        self, source_states: dict[str, bool]
    ) -> dict[str, bool]:
        return resolve_x360_button_states(
            source_states, self.controller_layout
        )

    def _handle_x360_input(self, data: bytes) -> None:
        """
        Decode a HID report and forward it to the X360 emulator.
        """
        report = list(data)
        if len(report) < 10:
            return

        axes_cfg = self.controller_config.get("axes", {})
        buttons_cfg = self.controller_config.get("buttons", {})
        dpad_cfg = self.controller_config.get("dpad_hat", {})
        battery_cfg = self.controller_config.get("battery_status", {})

        raw_ljx = self._read_byte_safe(report, self._input_report_index(axes_cfg.get("left_stick_x", {}).get("byte"), report))
        raw_ljy = self._read_byte_safe(report, self._input_report_index(axes_cfg.get("left_stick_y", {}).get("byte"), report))
        raw_rjx = self._read_byte_safe(report, self._input_report_index(axes_cfg.get("right_stick_x", {}).get("byte"), report))
        raw_rjy = self._read_byte_safe(report, self._input_report_index(axes_cfg.get("right_stick_y", {}).get("byte"), report))
        raw_lt = self._read_byte_safe(report, self._input_report_index(axes_cfg.get("left_trigger", {}).get("byte"), report))
        raw_rt = self._read_byte_safe(report, self._input_report_index(axes_cfg.get("right_trigger", {}).get("byte"), report))
        left_deadzone, right_deadzone = self.settings.get_deadzones()
        axis_layout = dict(self.controller_layout.get("axes", {}))
        try:
            legacy_inversion = self.settings.get_joystick_invertion()
        except (AttributeError, TypeError):
            legacy_inversion = ((False, False), (False, False))
        axis_layout.update(
            resolve_stick_inversion_settings(axis_layout, legacy_inversion)
        )
        button_inv = self.settings.get_button_invertion()

        # Keep deadzone processing separate from inversion. Applying inversion
        # afterwards also reverses gyro-steered left X when that option is set.
        ljx, ljy = self._apply_deadzone(
            raw_ljx, raw_ljy, left_deadzone, (False, False)
        )
        rjx, rjy = self._apply_deadzone(
            raw_rjx, raw_rjy, right_deadzone, (False, False)
        )
        # Gyro steering remains associated with the physical left stick. The
        # per-controller layout is applied afterwards so swapped output sticks
        # carry the complete physical source (including gyro steering).
        ljx = self._steering_x_input(ljx, data)

        left_stick, right_stick = apply_stick_inversion(
            (ljx, ljy), (rjx, rjy), axis_layout
        )
        left_stick, right_stick, lt, rt = apply_analog_layout(
            left_stick,
            right_stick,
            int(raw_lt),
            int(raw_rt),
            axis_layout,
        )
        (ljx, ljy), (rjx, rjy) = left_stick, right_stick

        source_states: dict[str, bool] = {}
        for source, button_config in buttons_cfg.items():
            raw_pressed = self._get_button_from_cfg(report, button_config)
            polarity = self.controller_layout["buttons"].get(source, {}).get(
                "normally", "open"
            )
            pressed = decode_button_polarity(raw_pressed, polarity)
            source_states[source] = self._apply_button_invertion(
                pressed, button_inv
            )

        dpu, dpd, dpl, dpr = self._get_dpad_from_hat(report, dpad_cfg)
        source_states = resolve_digital_source_states(
            source_states,
            {
                "dpad_up": dpu,
                "dpad_down": dpd,
                "dpad_left": dpl,
                "dpad_right": dpr,
            },
            self.controller_layout.get("digital", {}),
        )

        # Keyboard and mouse routes are independent from the virtual XInput
        # routes and remain active while the controller's mouse mode is enabled.
        self.input_action_dispatcher.update(
            source_states, self.controller_layout
        )
        mapped_buttons = self._resolve_x360_button_states(source_states)
        a = mapped_buttons["a"]
        b = mapped_buttons["b"]
        x_ = mapped_buttons["x"]
        y_ = mapped_buttons["y"]
        lb = mapped_buttons["lb"]
        rb = mapped_buttons["rb"]
        back = mapped_buttons["back"]
        start = mapped_buttons["start"]
        l3 = mapped_buttons["l3"]
        r3 = mapped_buttons["r3"]
        dpu = mapped_buttons["dpad_up"]
        dpd = mapped_buttons["dpad_down"]
        dpl = mapped_buttons["dpad_left"]
        dpr = mapped_buttons["dpad_right"]

        # Preserve the existing mouse-mode toggle even when Back or R3 is
        # redirected to a keyboard or mouse output in the custom layout.
        mode_back = source_states.get("share", False)
        mode_r3 = source_states.get("r3", False)

        # Keep detailed decoded-state diagnostics useful without writing one
        # record for every HID report; full raw reports have their own toggle.
        now = time.monotonic()
        if now - self._last_debug_state_log_at >= 0.5:
            self._last_debug_state_log_at = now
            if self._debug_enabled():
                pressed = [
                    name for name, active in (
                        ("A", a), ("B", b), ("X", x_), ("Y", y_),
                        ("LB", lb), ("RB", rb), ("BACK", back), ("START", start),
                        ("L3", l3), ("R3", r3), ("D-UP", dpu), ("D-DOWN", dpd),
                        ("D-LEFT", dpl), ("D-RIGHT", dpr),
                    ) if active
                ]
                logger.debug(
                    "Decoded controller=%s sticks=(%d,%d;%d,%d) triggers=(%d,%d) pressed=%s",
                    self.controller.name, raw_ljx, raw_ljy, raw_rjx, raw_rjy,
                    raw_lt, raw_rt, ",".join(pressed) or "none",
                )

        if mode_back and mode_r3 and not (self._prev_back and self._prev_r3):
            self.mouse_mode_hotkey = not self.mouse_mode_hotkey

        self.mouse_mode = self.settings.get_mouse_mode()

        mouse_active = bool(self.mouse_mode or self.mouse_mode_hotkey)
        if mouse_active != self._mouse_active:
            self._mouse_active = mouse_active
            if self._debug_enabled():
                logger.debug(
                    "Mouse output %s for %s",
                    "enabled" if mouse_active else "disabled",
                    self.controller.name,
                )
            self._mouse_motion.reset()
            if mouse_active:
                self.emulator.reset_output()
                # Do not turn the mode-switch button press into an accidental
                # mouse click.
                self._prev_a = a
                self._prev_b = b

        if mouse_active:
            sensitivity = max(0.1, float(self.settings.get_mouse_sensitivity()))
            mouse_deadzone = self.settings.get_mouse_deadzone()
            nx = self._mouse_response(
                self._mouse_deadzone(ljx / 32767.0, mouse_deadzone)
            )
            ny = self._mouse_response(
                self._mouse_deadzone(ljy / 32767.0, mouse_deadzone)
            )

            # Pixels per second. The time-based motion integrator below makes
            # this independent of the HID report frequency.
            speed = 850.0 * sensitivity
            target_dx = nx * speed
            target_dy = -ny * speed

            if self.settings.get_dpad_as_mouse():
                dpad_x = int(bool(dpr)) - int(bool(dpl))
                dpad_y = int(bool(dpd)) - int(bool(dpu))
                dpad_length = math.hypot(dpad_x, dpad_y)
                if dpad_length:
                    dpad_speed = 650.0 * sensitivity
                    target_dx += dpad_x / dpad_length * dpad_speed
                    target_dy += dpad_y / dpad_length * dpad_speed

            dx, dy = self._mouse_motion.update(target_dx, target_dy)

            try:
                if dx or dy:
                    Mouse.moveRel(dx, dy, duration=0)
                if a and not self._prev_a:
                    Mouse.leftClick()
                if b and not self._prev_b:
                    Mouse.rightClick()
            except Exception:
                pass

            self._prev_a = a
            self._prev_b = b
        else:
            self.emulator.update(
                ljx, ljy, rjx, rjy,
                a, x_, b, y_,
                rb, rt, lb, lt,
                dpu, dpd, dpr, dpl,
                back, start, l3, r3,
            )

        self._prev_back = mode_back
        self._prev_r3 = mode_r3

    def _publish_battery(self, percent: int, is_charging: bool) -> None:
        """Publish battery changes without touching Qt widgets from HID threads."""
        state = (int(percent), bool(is_charging))
        if state == self._last_battery:
            return
        self._last_battery = state
        publisher = getattr(self.controllers_page, "battery_updated", None)
        if publisher is not None:
            try:
                publisher.emit(self.controller.device_path, *state)
            except Exception:
                pass

    def _handle_keyboard_input(self, data: bytes) -> None:
        """
        Placeholder for keyboard emulation mapping.
        """
        pass


class Phone_mapper:
    """
    Maps input from an authenticated remote client to an emulator.
    """

    def __init__(
        self,
        uuid: str,
        emulate_to: str,
        controllers_page,
        hotkey_page,
        settings,
        debug: bool = False,
        display_name: str | None = None,
    ):
        self.uuid = uuid
        self.controller_name = str(display_name or uuid)
        self.settings = settings
        self.debug = debug
        self._connected = True
        self.controllers_page = controllers_page
        self.hotkey = hotkey_page.hotkey
        self.hotkey_commander = HotkeyCommander(media_functions, custom_commands)
        self._last_hotkey_func = None
        self._last_hotkey_time = 0.0
        self._hotkey_interval = 0.1
        self._mouse_buttons = {"left": False, "right": False, "middle": False}

        if emulate_to == "x360":
            self.emulator = EmulateX360(
                self.uuid, self.controller_name, hotkey_page.hotkey
            )
        elif emulate_to == "keyboard":
            self.emulator = EmulateKeyboard()
        elif emulate_to == "none":
            # Keep secure browser pairing, touch mouse and PC Remote usable
            # when this PC cannot create a virtual XInput device.
            self.emulator = None
        else:
            raise ValueError(f"Invalid emulate_to target: {emulate_to}")

    # -------------------------------------------------------------------------
    # HID entry points
    # -------------------------------------------------------------------------

    def handle_hid_data(self, data: dict) -> None:
        """
        Dispatch normalized remote gamepad state to the appropriate handler.
        """
        if not self._connected:
            return

        if isinstance(self.emulator, EmulateX360):
            self._handle_x360_input(data)
        else:
            self._handle_keyboard_input(data)

    def handle_mouse_data(self, data: dict) -> None:
        """Apply remote touchpad motion and mouse button state to Windows."""
        if not self._connected:
            return

        dx = int(data.get("dx", 0))
        dy = int(data.get("dy", 0))
        scroll = int(data.get("scroll", 0))
        try:
            if dx or dy:
                Mouse.moveRel(dx, dy, duration=0)
        except Exception:
            pass
        try:
            if scroll:
                Mouse.scroll(scroll)
        except Exception:
            pass

        for name in self._mouse_buttons:
            pressed = bool(data.get(name, False))
            if pressed == self._mouse_buttons[name]:
                continue
            try:
                if pressed:
                    Mouse.buttonDown(name)
                else:
                    Mouse.buttonUp(name)
            except Exception:
                pass
            self._mouse_buttons[name] = pressed

    def handle_keyboard_data(self, data: dict) -> None:
        """Apply a bounded text/key event received from a remote client."""
        if not self._connected or not isinstance(data, dict) or _keyboard is None:
            return
        action = data.get("action", "text")
        text = data.get("text", "")
        key = data.get("key", "")
        try:
            if action == "text" and isinstance(text, str) and text:
                _keyboard.write(text, interval=0)
            elif action == "key_down" and isinstance(key, str) and key:
                _keyboard.press(key)
            elif action == "key_up" and isinstance(key, str) and key:
                _keyboard.release(key)
        except Exception:
            # A disconnected desktop session or unsupported key should not
            # tear down the remote connection.
            return

    def release_mouse_buttons(self) -> None:
        """Release remote mouse buttons when changing output mode or disconnecting."""
        for name, pressed in self._mouse_buttons.items():
            if pressed:
                try:
                    Mouse.buttonUp(name)
                except Exception:
                    pass
            self._mouse_buttons[name] = False

    def reset_gamepad(self) -> None:
        """Return the virtual gamepad to neutral before switching to mouse output."""
        if isinstance(self.emulator, EmulateX360):
            self.emulator.reset_output()

    def _handle_keyboard_input(self, data: dict) -> None:
        """
        Placeholder for keyboard emulation mapping from controller input.
        """
        pass

    # -------------------------------------------------------------------------
    # Helpers (kept separate from Mapper for loose coupling)
    # -------------------------------------------------------------------------

    @staticmethod
    def _clamp(v: int, lo: int, hi: int) -> int:
        return max(lo, min(hi, v))

    @staticmethod
    def _scale_stick_0_255_to_x360(val: int, invert_y: bool) -> int:
        centered = float(val) - 128.0
        normalized = -centered / 127.0 if invert_y else centered / 127.0
        scaled = int(round(normalized * 32767.0))
        return int(Phone_mapper._clamp(scaled, -32768, 32767))

    def _apply_deadzone(
        self,
        raw_x: int,
        raw_y: int,
        deadzone: float,
        invertion: Tuple[bool, bool],
    ) -> Tuple[int, int]:
        """
        Apply deadzone and inversion for remote joystick input (0–255).
        """
        invert_x, invert_y = invertion

        cx = raw_x - 128
        cy = raw_y - 128

        if abs(cx) < deadzone * 127:
            cx = 0
        if abs(cy) < deadzone * 127:
            cy = 0

        x_scaled = self._scale_stick_0_255_to_x360(cx + 128, invert_x)
        y_scaled = self._scale_stick_0_255_to_x360(cy + 128, invert_y)

        return x_scaled, y_scaled

    def _apply_button_invertion(self, button: bool, invert: bool) -> bool:
        """
        Optionally invert a digital button state.
        """
        return not button if invert else button

    def _maybe_do_hotkey(self, ok: bool, func: str | None) -> None:
        if not ok or func is None:
            self._last_hotkey_func = None
            return

        now = time.monotonic()
        if func != self._last_hotkey_func:
            self._last_hotkey_func = func
            self._last_hotkey_time = now
            self.hotkey_commander.do(func, False)
            return

        if now - self._last_hotkey_time >= self._hotkey_interval:
            self._last_hotkey_time = now
            self.hotkey_commander.do(func, False)

    # -------------------------------------------------------------------------
    # X360 mapping (remote-controller JSON)
    # -------------------------------------------------------------------------

    def _handle_x360_input(self, data: dict) -> None:
        """
        Decode JSON controller state and forward it to the X360 emulator.
        """
        buttons = data.get("buttons", {})
        analog = data.get("analog", {})
        joystick = data.get("joystick", {})

        left_deadzone, right_deadzone = self.settings.get_deadzones()
        left_inv, right_inv = self.settings.get_joystick_invertion()
        button_inv = self.settings.get_button_invertion()

        lx_val = joystick.get("left_x", 128)
        ly_val = joystick.get("left_y", 128)
        rx_val = joystick.get("right_x", 128)
        ry_val = joystick.get("right_y", 128)

        ljx, ljy = self._apply_deadzone(lx_val, ly_val, left_deadzone, left_inv)
        rjx, rjy = self._apply_deadzone(rx_val, ry_val, right_deadzone, right_inv)

        a = buttons.get("A", False)
        b = buttons.get("B", False)
        x_ = buttons.get("X", False)
        y_ = buttons.get("Y", False)
        lb = buttons.get("LB", False)
        rb = buttons.get("RB", False)
        back = buttons.get("BACK", False)
        start = buttons.get("START", False)
        l3 = buttons.get("L3", False)
        r3 = buttons.get("R3", False)
        dpu = buttons.get("DPAD_UP", False)
        dpd = buttons.get("DPAD_DOWN", False)
        dpr = buttons.get("DPAD_RIGHT", False)
        dpl = buttons.get("DPAD_LEFT", False)

        rt = analog.get("R2", 0)
        lt = analog.get("L2", 0)

        a = self._apply_button_invertion(a, button_inv)
        b = self._apply_button_invertion(b, button_inv)
        x_ = self._apply_button_invertion(x_, button_inv)
        y_ = self._apply_button_invertion(y_, button_inv)
        lb = self._apply_button_invertion(lb, button_inv)
        rb = self._apply_button_invertion(rb, button_inv)
        back = self._apply_button_invertion(back, button_inv)
        start = self._apply_button_invertion(start, button_inv)
        l3 = self._apply_button_invertion(l3, button_inv)
        r3 = self._apply_button_invertion(r3, button_inv)

        binary, _, _, _, _, _, _ = controllerMonitor.monitor(
            a, b, y_, x_, start, back,
            r3, l3, dpu, dpd, dpr, dpl, rb, lb,
            rt, lt, ljx, ljy, rjx, rjy,
        )
        ok, func, _ = self.hotkey.get_hotkey(binary)
        self._maybe_do_hotkey(ok, func)

        self.emulator.update(
            ljx, ljy, rjx, rjy,
            a, x_, b, y_,
            rb, rt, lb, lt,
            dpu, dpd, dpr, dpl,
            back, start, l3, r3,
        )

    def shutdown(self) -> None:
        self.release_mouse_buttons()
        self._connected = False
        emulator = self.emulator
        if emulator is not None:
            shutdown = getattr(emulator, "shutdown", None)
            if callable(shutdown):
                try:
                    shutdown()
                except Exception:
                    logger.exception(
                        "Failed to shut down Web Companion emulator for %s", self.uuid
                    )
        self.emulator = None
