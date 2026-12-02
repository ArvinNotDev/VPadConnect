import configparser

from core.dualsense_touchpad import (
    DualSenseTouchpadMouse,
    decode_dualsense_touchpad_report,
)
from core.settings import SettingsManager


class FakeMouse:
    def __init__(self):
        self.events = []

    def moveRel(self, dx, dy, duration=0):
        self.events.append(("move", dx, dy))

    def buttonDown(self, button):
        self.events.append(("down", button))

    def buttonUp(self, button):
        self.events.append(("up", button))

    def leftClick(self):
        self.events.append(("click", "left"))

    def rightClick(self):
        self.events.append(("click", "right"))

    def scroll(self, amount):
        self.events.append(("scroll", amount))


def _encode_point(contact_id, x, y):
    return bytes((
        contact_id & 0x7F,
        x & 0xFF,
        ((y & 0x0F) << 4) | ((x >> 8) & 0x0F),
        (y >> 4) & 0xFF,
    ))


def _report(points=(), *, report_id=0x01, click=False):
    report = bytearray(64 if report_id == 0x01 else 78)
    report[0] = report_id
    payload = 1 if report_id == 0x01 else 2
    report[payload + 9] = 0x02 if click else 0x00
    offset = payload + 32
    report[offset:offset + 8] = bytes((0x80, 0, 0, 0, 0x80, 0, 0, 0))
    for index, (contact_id, x, y) in enumerate(points[:2]):
        start = offset + index * 4
        report[start:start + 4] = _encode_point(contact_id, x, y)
    return bytes(report)


def test_decodes_dualsense_touch_points_for_usb_and_bluetooth():
    for report_id in (0x01, 0x31):
        frame = decode_dualsense_touchpad_report(
            _report([(4, 0xABC, 0x789)], report_id=report_id, click=True)
        )
        assert frame is not None
        assert frame.click_pressed is True
        assert len(frame.points) == 1
        assert (frame.points[0].contact_id, frame.points[0].x, frame.points[0].y) == (
            4, 0xABC, 0x789
        )


def test_rejects_unknown_and_truncated_hid_reports():
    assert decode_dualsense_touchpad_report(b"") is None
    assert decode_dualsense_touchpad_report(bytes([0x02]) + bytes(64)) is None
    assert decode_dualsense_touchpad_report(bytes([0x01]) + bytes(20)) is None
    assert decode_dualsense_touchpad_report(bytes([0x31]) + bytes(50)) is None


def test_one_finger_motion_is_sent_to_the_desktop_pointer():
    mouse = FakeMouse()
    touchpad = DualSenseTouchpadMouse(mouse=mouse)
    touchpad.process(_report([(1, 1000, 500)]), now=1.00)
    touchpad.process(_report([(1, 1020, 510)]), now=1.02)
    assert ("move", 34, 17) in mouse.events


def test_single_tap_is_delayed_and_then_released():
    mouse = FakeMouse()
    touchpad = DualSenseTouchpadMouse(mouse=mouse, tap_delay_ms=200)
    touchpad.process(_report([(1, 900, 500)]), now=1.00)
    touchpad.process(_report(), now=1.05)
    assert ("down", "left") not in mouse.events
    touchpad.process(_report(), now=1.26)
    assert ("down", "left") in mouse.events
    touchpad.process(_report(), now=1.37)
    assert ("up", "left") in mouse.events


def test_two_finger_swipe_scrolls_and_reverse_option_flips_direction():
    mouse = FakeMouse()
    touchpad = DualSenseTouchpadMouse(mouse=mouse, scroll_sensitivity=2.0)
    touchpad.process(_report([(1, 800, 400), (2, 1100, 400)]), now=1.00)
    touchpad.process(_report([(1, 800, 500), (2, 1100, 500)]), now=1.05)
    assert ("scroll", -6) in mouse.events

    reversed_mouse = FakeMouse()
    reversed_touchpad = DualSenseTouchpadMouse(
        mouse=reversed_mouse, scroll_sensitivity=2.0, reverse_scroll=True
    )
    reversed_touchpad.process(_report([(1, 800, 400), (2, 1100, 400)]), now=1.00)
    reversed_touchpad.process(_report([(1, 800, 500), (2, 1100, 500)]), now=1.05)
    assert ("scroll", 6) in reversed_mouse.events


def test_two_finger_tap_performs_right_click():
    mouse = FakeMouse()
    touchpad = DualSenseTouchpadMouse(mouse=mouse)
    touchpad.process(_report([(1, 800, 400), (2, 1100, 400)]), now=1.00)
    touchpad.process(_report(), now=1.10)
    assert ("down", "right") in mouse.events
    touchpad.process(_report(), now=1.21)
    assert ("up", "right") in mouse.events


def test_two_finger_tap_requires_near_simultaneous_lift():
    mouse = FakeMouse()
    touchpad = DualSenseTouchpadMouse(mouse=mouse)
    touchpad.process(_report([(1, 800, 400), (2, 1100, 400)]), now=1.00)
    touchpad.process(_report([(2, 1100, 400)]), now=1.05)
    touchpad.process(_report(), now=1.25)
    assert ("down", "right") not in mouse.events


def test_double_tap_hold_starts_drag_and_releases_on_lift():
    mouse = FakeMouse()
    touchpad = DualSenseTouchpadMouse(mouse=mouse)
    touchpad.process(_report([(1, 900, 500)]), now=1.00)
    touchpad.process(_report(), now=1.05)
    touchpad.process(_report([(1, 910, 500)]), now=1.20)
    touchpad.process(_report([(1, 910, 500)]), now=1.36)
    assert ("down", "left") in mouse.events
    touchpad.process(_report([(1, 960, 500)]), now=1.37)
    assert ("move", 85, 0) in mouse.events
    touchpad.process(_report(), now=1.40)
    assert ("up", "left") in mouse.events


def test_physical_touchpad_click_is_forwarded_and_released():
    mouse = FakeMouse()
    touchpad = DualSenseTouchpadMouse(mouse=mouse)
    touchpad.process(_report(click=True), now=1.00)
    touchpad.process(_report(click=False), now=1.10)
    assert mouse.events[:2] == [("down", "left"), ("up", "left")]


def test_disable_and_reset_release_a_held_drag_button():
    mouse = FakeMouse()
    touchpad = DualSenseTouchpadMouse(mouse=mouse)
    touchpad._set_button_source("left", "drag", True)
    touchpad.configure({"enabled": False})
    assert mouse.events == [("down", "left"), ("up", "left")]


def test_touchpad_settings_use_requested_defaults():
    settings = object.__new__(SettingsManager)
    settings.config = configparser.ConfigParser()
    defaults = settings.get_controller_touchpad_settings("new-controller")
    assert defaults == {
        "enabled": True,
        "sensitivity": 0.4,
        "scroll_sensitivity": 9.0,
        "reverse_scroll": True,
        "tap_to_click": True,
        "tap_delay_ms": 100,
    }

    touchpad = DualSenseTouchpadMouse(mouse=FakeMouse())
    assert touchpad.sensitivity == 0.4
    assert touchpad.scroll_sensitivity == 9.0
    assert touchpad.reverse_scroll is True
    assert touchpad.tap_delay_seconds == 0.1


def test_scroll_sensitivity_can_be_configured_above_nine():
    settings = object.__new__(SettingsManager)
    settings.config = configparser.ConfigParser()
    settings.set_controller_touchpad_settings(
        "high-scroll", {"scroll_sensitivity": 15.0}
    )
    assert settings.get_controller_touchpad_settings("high-scroll")[
        "scroll_sensitivity"
    ] == 15.0


def test_touchpad_settings_are_per_controller_and_clamped():
    settings = object.__new__(SettingsManager)
    settings.config = configparser.ConfigParser()
    settings.set_controller_touchpad_settings("controller-a", {
        "enabled": False,
        "sensitivity": 9.0,
        "scroll_sensitivity": 0.1,
        "reverse_scroll": True,
        "tap_to_click": False,
        "tap_delay_ms": 900,
    })
    settings.set_controller_touchpad_settings("controller-b", {
        "enabled": True,
        "sensitivity": 0.75,
        "scroll_sensitivity": 3.0,
        "reverse_scroll": False,
        "tap_to_click": True,
        "tap_delay_ms": 250,
    })

    first = settings.get_controller_touchpad_settings("controller-a")
    second = settings.get_controller_touchpad_settings("controller-b")
    assert first == {
        "enabled": False,
        "sensitivity": 4.0,
        "scroll_sensitivity": 0.25,
        "reverse_scroll": True,
        "tap_to_click": False,
        "tap_delay_ms": 500,
    }
    assert second["enabled"] is True
    assert second["sensitivity"] == 0.75
    assert second["tap_delay_ms"] == 250
