import logging
import time

try:
    import vgamepad as vg
except ImportError:
    # Input parsing and battery reporting do not require the Windows-only ViGEm backend.
    vg = None
import threading
from core.utils.controller_monitor import controllerMonitor
from core.utils.hotkeys import Hotkey
from core.utils.hotkey_commander import HotkeyCommander
from core.dualsense_rumble import DualSenseRumble
from core.dualshock4_rumble import DualShock4Rumble

logger = logging.getLogger("vpadconnect.emulator")


media_functions = {
                    "volume up": "volume up",
                    "volume down": "volume down",
                    "play/pause media": "play/pause media",
                    "next track": "next track",
                    "previous track": "previous track",
                    "volume mute": "volume mute",
                  }
custom_commands = {}

class ListOfAllControllers:
    controllers_path = []
    controllers_name = []
    lock = threading.RLock()

class EmulateX360:
    def __init__(self, device_path, controller_name, hotkey, rumble_enabled=False,
                 rumble_transport=None, vibration_enabled=True,
                 rumble_controller_key=None, rumble_controller_type="Dualsense",
                 rumble_callback=None):
        self.device_path = device_path
        self.controller_name = controller_name
        self._shutdown = False
        self.hotkey = hotkey
        self.hotkey_commander = HotkeyCommander(media_functions, custom_commands)
        self.is_monitoring = False
        self.could_instantiate = False
        self.rumble = None
        self._external_rumble_callback = rumble_callback
        if rumble_enabled:
            rumble_class = DualShock4Rumble if rumble_controller_type == "Dualshock4" else DualSenseRumble
            self.rumble = rumble_class(
                device_path,
                transport=rumble_transport,
                controller_key=rumble_controller_key,
            )
        self._vibration_enabled = bool(vibration_enabled)

        # debounce state for hotkeys
        self._last_hotkey_func = None
        self._last_hotkey_time = 0.0
        self._hotkey_interval = 0.1  # 200 ms

        if not self.instantiate_vg():
            if self.rumble is not None:
                self.rumble.stop()
            raise RuntimeError(
                "ViGEmBus is unavailable. Install/start the ViGEmBus driver "
                "before starting XInput emulation."
            )

        with ListOfAllControllers.lock:
            ListOfAllControllers.controllers_path.append(device_path)
            ListOfAllControllers.controllers_name.append(controller_name)

    def instantiate_vg(self):
        if vg is None:
            self.could_instantiate = False
            logger.info("ViGEm is unavailable; XInput emulation cannot start on this platform.")
            return False
        try:
            self.v_x360 = vg.VX360Gamepad()
            if self.rumble is not None or self._external_rumble_callback is not None:
                try:
                    self.v_x360.register_notification(self._on_xinput_vibration)
                except Exception as exc:
                    print(f"[EmulateX360] Vibration callback unavailable: {exc}")
            self.could_instantiate = True
            return True
        except Exception as exc:
            print(f"[EmulateX360] Could not create virtual Xbox controller: {exc}")
            self.could_instantiate = False
            return False

    @property
    def supports_rumble(self):
        return (
            not self._shutdown
            and (self.rumble is not None or self._external_rumble_callback is not None)
        )

    @property
    def vibration_enabled(self):
        return self.supports_rumble and self._vibration_enabled

    def set_vibration_enabled(self, enabled):
        if self._shutdown:
            return
        self._vibration_enabled = bool(enabled)
        if not self._vibration_enabled:
            if self.rumble is not None:
                self.rumble.set_xinput_vibration(0, 0)
            if self._external_rumble_callback is not None:
                self._external_rumble_callback(False)

    def set_xinput_vibration(self, left_motor, right_motor):
        """Forward XInput rumble to the physical device without blocking input."""
        if self._shutdown or not self.vibration_enabled:
            return
        if self._external_rumble_callback is not None:
            self._external_rumble_callback(bool(left_motor or right_motor))
        elif self.rumble is not None:
            self.rumble.set_xinput_vibration(left_motor, right_motor)

    def reset_output(self) -> None:
        """Release every virtual control when switching output modes."""
        virtual = getattr(self, "v_x360", None)
        if self._shutdown or virtual is None:
            return
        try:
            virtual.reset()
            virtual.update()
        except Exception as exc:
            print(f"[EmulateX360] Could not reset virtual controller: {exc}")

    def _on_xinput_vibration(self, client, target, large_motor, small_motor, led_number, user_data):
        # vgamepad exposes the ViGEm motor bytes (0..255).  Convert them to
        # the equivalent XInput 16-bit values before applying the common
        # scaling path, preserving both channels and their intensities.
        self.set_xinput_vibration(int(large_motor) * 257, int(small_motor) * 257)

    def _maybe_do_hotkey(self, ok, func):
        """
        Debounce / repeat logic:
        - Execute immediately on first detection of a hotkey.
        - If held (same func), re-execute every _hotkey_interval seconds.
        """
        if not ok or func is None:
            # reset if no valid hotkey
            self._last_hotkey_func = None
            return

        now = time.time()

        # new hotkey -> execute immediately and reset timer
        if func != self._last_hotkey_func:
            self._last_hotkey_func = func
            self._last_hotkey_time = now
            if func in media_functions.keys():
                self.hotkey_commander.do(func, False)
            return

        # same hotkey as last time -> check debounce timer
        if now - self._last_hotkey_time >= self._hotkey_interval:
            self._last_hotkey_time = now
            if func in media_functions.keys():
                self.hotkey_commander.do(func, False)

    def update(self, ljx, ljy, rjx, rjy, a=False, x=False, b=False, y=False,
               rb=False, rt=0, lb=False, lt=0, dpu=False, dpd=False, dpr=False, dpl=False,
               back=False, start=False, l3=False, r3=False):
        
        if self._shutdown or getattr(self, "v_x360", None) is None:
            return None

        if self.is_monitoring:
            data = controllerMonitor.monitor(
                a, b, y, x,
                start, back,
                r3, l3,
                dpu, dpd, dpr, dpl,
                rb, lb,
                rt, lt,
                ljx, ljy,
                rjx, rjy
            )
            self._last_monitor = data
            return data
        
        data = controllerMonitor.monitor(
            a, b, y, x,
            start, back,
            r3, l3,
            dpu, dpd, dpr, dpl,
            rb, lb,
            rt, lt,
            ljx, ljy,
            rjx, rjy
        )
        self._last_monitor = data
        binary, rt, lt, jlx, jly, jrx, jry = data

        ok, func, msg = self.hotkey.get_hotkey(binary)

        # debounced hotkey execution
        self._maybe_do_hotkey(ok, func)

        # Joysticks
        self.v_x360.left_joystick(x_value=int(ljx), y_value=int(ljy))
        self.v_x360.right_joystick(x_value=int(rjx), y_value=int(rjy))

        # Triggers
        self.v_x360.left_trigger(value=int(lt))
        self.v_x360.right_trigger(value=int(rt))

        # Face Buttons
        self._press_release(a, vg.XUSB_BUTTON.XUSB_GAMEPAD_A)
        self._press_release(b, vg.XUSB_BUTTON.XUSB_GAMEPAD_B)
        self._press_release(x, vg.XUSB_BUTTON.XUSB_GAMEPAD_X)
        self._press_release(y, vg.XUSB_BUTTON.XUSB_GAMEPAD_Y)
        
        # Shoulders
        self._press_release(lb, vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER)
        self._press_release(rb, vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER)

        # Menu / Stick Clicks
        self._press_release(back, vg.XUSB_BUTTON.XUSB_GAMEPAD_BACK)
        self._press_release(start, vg.XUSB_BUTTON.XUSB_GAMEPAD_START)
        self._press_release(l3, vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_THUMB)
        self._press_release(r3, vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_THUMB)

        # DPad simulation
        self._set_dpad(dpu, dpd, dpl, dpr)

        self.v_x360.update()

    def _press_release(self, pressed, button):
        if pressed:
            self.v_x360.press_button(button=button)
        else:
            self.v_x360.release_button(button=button)

    def _set_dpad(self, up, down, left, right):
        # Reset all D-pad buttons first
        self.v_x360.release_button(vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP)
        self.v_x360.release_button(vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN)
        self.v_x360.release_button(vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT)
        self.v_x360.release_button(vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT)

        # Press based on state (allowing diagonals)
        if up:
            self.v_x360.press_button(vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP)
        if down:
            self.v_x360.press_button(vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN)
        if left:
            self.v_x360.press_button(vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT)
        if right:
            self.v_x360.press_button(vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT)

    def shutdown(self):
        """Release the ViGEm target immediately and make shutdown idempotent."""
        if getattr(self, "_shutdown", False):
            return
        self._shutdown = True

        callback = getattr(self, "_external_rumble_callback", None)
        if callback is not None:
            try:
                callback(False)
            except Exception:
                logger.exception(
                    "Could not stop external controller rumble for %s",
                    getattr(self, "controller_name", "controller"),
                )

        rumble = getattr(self, "rumble", None)
        if rumble is not None:
            try:
                rumble.stop()
            except Exception:
                logger.exception(
                    "Could not stop rumble output for %s",
                    getattr(self, "controller_name", "controller"),
                )

        # vgamepad removes/frees the ViGEm target from VX360Gamepad.__del__.
        # Merely resetting the report leaves the device connected. Drop our
        # owning reference now, rather than waiting for the Mapper (which may
        # remain alive as a battery-only monitor) to be garbage-collected.
        virtual = getattr(self, "v_x360", None)
        self.v_x360 = None
        if virtual is not None:
            try:
                virtual.reset()
                virtual.update()
            except Exception:
                logger.exception(
                    "Could not neutralize virtual controller %s before unplugging",
                    getattr(self, "controller_name", "controller"),
                )
            finally:
                # The local is intentionally released here. The vgamepad
                # object's destructor unregisters callbacks and removes/frees
                # the native ViGEm target synchronously in CPython.
                del virtual

        device_path = getattr(self, "device_path", None)
        if device_path is not None:
            try:
                with ListOfAllControllers.lock:
                    idx = ListOfAllControllers.controllers_path.index(device_path)
                    ListOfAllControllers.controllers_path.pop(idx)
                    if idx < len(ListOfAllControllers.controllers_name):
                        ListOfAllControllers.controllers_name.pop(idx)
            except ValueError:
                pass

class EmulateKeyboard:
    pass
