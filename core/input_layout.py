"""Reusable per-controller digital input mapping rules."""

from __future__ import annotations

import re
from typing import Any

from core.utils.paths import resource_path


X360_BUTTON_NAMES = (
    "a", "b", "x", "y",
    "lb", "rb",
    "back", "start",
    "l3", "r3",
    "dpad_up", "dpad_down", "dpad_left", "dpad_right",
)

DEFAULT_X360_TARGETS = {
    "cross": "x360:a",
    "circle": "x360:b",
    "square": "x360:x",
    "triangle": "x360:y",
    "l1": "x360:lb",
    "r1": "x360:rb",
    "share": "x360:back",
    "option": "x360:start",
    "l3": "x360:l3",
    "r3": "x360:r3",
    "minus": "x360:back",
    "plus": "x360:start",
    "home": "x360:back",
    "nunchuk_c": "x360:lb",
    "nunchuk_z": "x360:rb",
    "classic_l": "x360:lb",
    "classic_r": "x360:rb",
    "zl": "x360:l3",
    "zr": "x360:r3",
    "dpad_up": "x360:dpad_up",
    "dpad_down": "x360:dpad_down",
    "dpad_left": "x360:dpad_left",
    "dpad_right": "x360:dpad_right",
}

_KEY_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9 _-]{1,32}$")
_ALLOWED_TARGETS = {
    "disabled",
    "keyboard",
    *(f"x360:{name}" for name in X360_BUTTON_NAMES),
    "mouse:left",
    "mouse:right",
    "mouse:middle",
}
_DPAD_SOURCES = {"dpad_up", "dpad_down", "dpad_left", "dpad_right"}


DEFAULT_ANALOG_LAYOUT = {
    "left_stick_enabled": True,
    "right_stick_enabled": True,
    "left_stick_invert_x": False,
    "left_stick_invert_y": False,
    "right_stick_invert_x": False,
    "right_stick_invert_y": False,
    "stick_inversion_overrides": False,
    "swap_sticks": False,
    "left_trigger_enabled": True,
    "right_trigger_enabled": True,
    "invert_left_trigger": False,
    "invert_right_trigger": False,
    "swap_triggers": False,
}
DEFAULT_DIGITAL_LAYOUT = {
    "buttons_enabled": True,
    "dpad_enabled": True,
}


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    return bool(default)


def normalize_digital_layout(value: Any) -> dict[str, bool]:
    """Validate the master enable switches for digital controller inputs."""
    stored = value if isinstance(value, dict) else {}
    return {
        name: _as_bool(stored.get(name, default), default)
        for name, default in DEFAULT_DIGITAL_LAYOUT.items()
    }


def resolve_digital_source_states(
    button_states: dict[str, bool],
    dpad_states: dict[str, bool],
    layout: Any,
) -> dict[str, bool]:
    """Apply global physical-button and D-Pad enable switches."""
    settings = normalize_digital_layout(layout)
    result = {
        name: bool(value) if settings["buttons_enabled"] else False
        for name, value in button_states.items()
    }
    result.update({
        name: bool(value) if settings["dpad_enabled"] else False
        for name, value in dpad_states.items()
    })
    return result


def normalize_analog_layout(value: Any) -> dict[str, bool]:
    """Validate per-controller stick/trigger enables, inversions, and swaps."""
    stored = value if isinstance(value, dict) else {}
    return {
        name: _as_bool(stored.get(name, default), default)
        for name, default in DEFAULT_ANALOG_LAYOUT.items()
    }


def merge_legacy_joystick_inversion(
    layout: Any,
    legacy_inversion: Any,
) -> dict[str, Any]:
    """Seed missing per-stick inversion flags from legacy global settings."""
    result = dict(layout) if isinstance(layout, dict) else {}
    stored_axes = result.get("axes", {})
    axes = dict(stored_axes) if isinstance(stored_axes, dict) else {}

    try:
        left, right = legacy_inversion
        legacy_values = {
            "left_stick_invert_x": left[0],
            "left_stick_invert_y": left[1],
            "right_stick_invert_x": right[0],
            "right_stick_invert_y": right[1],
        }
    except (TypeError, IndexError, KeyError):
        legacy_values = {}

    for key, value in legacy_values.items():
        axes.setdefault(key, _as_bool(value, False))

    result["axes"] = axes
    return result


def resolve_stick_inversion_settings(
    layout: Any,
    legacy_inversion: Any,
) -> dict[str, bool]:
    """Resolve per-controller overrides or fall back to legacy global defaults."""
    settings = normalize_analog_layout(layout)
    keys = (
        "left_stick_invert_x",
        "left_stick_invert_y",
        "right_stick_invert_x",
        "right_stick_invert_y",
    )
    if settings["stick_inversion_overrides"]:
        return {key: settings[key] for key in keys}

    try:
        left, right = legacy_inversion
        values = {
            "left_stick_invert_x": left[0],
            "left_stick_invert_y": left[1],
            "right_stick_invert_x": right[0],
            "right_stick_invert_y": right[1],
        }
    except (TypeError, IndexError, KeyError):
        values = {}

    return {
        key: _as_bool(values.get(key, settings[key]), settings[key])
        for key in keys
    }


def apply_stick_inversion(
    left_stick: tuple[int, int],
    right_stick: tuple[int, int],
    layout: Any,
) -> tuple[tuple[int, int], tuple[int, int]]:
    """Invert selected physical stick axes while preserving XInput limits."""
    settings = normalize_analog_layout(layout)

    def invert(value: int) -> int:
        return max(-32768, min(32767, -int(value)))

    left_x, left_y = left_stick
    right_x, right_y = right_stick

    if settings["left_stick_invert_x"]:
        left_x = invert(left_x)
    if settings["left_stick_invert_y"]:
        left_y = invert(left_y)
    if settings["right_stick_invert_x"]:
        right_x = invert(right_x)
    if settings["right_stick_invert_y"]:
        right_y = invert(right_y)

    return (left_x, left_y), (right_x, right_y)


def apply_analog_layout(
    left_stick: tuple[int, int],
    right_stick: tuple[int, int],
    left_trigger: int,
    right_trigger: int,
    layout: Any,
) -> tuple[tuple[int, int], tuple[int, int], int, int]:
    """Apply physical stick/trigger enables and source-to-output swaps."""
    settings = normalize_analog_layout(layout)

    physical_left = (
        tuple(left_stick) if settings["left_stick_enabled"] else (0, 0)
    )
    physical_right = (
        tuple(right_stick) if settings["right_stick_enabled"] else (0, 0)
    )
    physical_left_trigger = (
        max(0, min(255, int(left_trigger)))
        if settings["left_trigger_enabled"] else 0
    )
    physical_right_trigger = (
        max(0, min(255, int(right_trigger)))
        if settings["right_trigger_enabled"] else 0
    )

    # Invert only enabled physical triggers so a disabled trigger remains
    # neutral instead of becoming fully pressed (255).
    if settings["left_trigger_enabled"] and settings["invert_left_trigger"]:
        physical_left_trigger = 255 - physical_left_trigger
    if settings["right_trigger_enabled"] and settings["invert_right_trigger"]:
        physical_right_trigger = 255 - physical_right_trigger

    if settings["swap_sticks"]:
        physical_left, physical_right = physical_right, physical_left
    if settings["swap_triggers"]:
        physical_left_trigger, physical_right_trigger = (
            physical_right_trigger, physical_left_trigger
        )

    return (
        physical_left,
        physical_right,
        physical_left_trigger,
        physical_right_trigger,
    )


def load_controller_profile(controller_type: str) -> dict[str, Any]:
    """Load a built-in HID profile without exposing mutable shared state."""
    try:
        with resource_path("profiles", f"{controller_type}.json").open(
            "r", encoding="utf-8"
        ) as config:
            import json

            value = json.load(config)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def profile_button_sources(profile: dict[str, Any]) -> list[str]:
    """Return the digital controls described by a static HID profile."""
    buttons = profile.get("buttons", {})
    sources = [
        str(name)
        for name, config in buttons.items()
        if isinstance(name, str) and isinstance(config, dict)
    ] if isinstance(buttons, dict) else []

    if isinstance(profile.get("dpad_hat"), dict):
        sources.extend(sorted(_DPAD_SOURCES))

    return list(dict.fromkeys(sources))


def default_controller_layout(profile: dict[str, Any]) -> dict[str, Any]:
    """Build a backwards-compatible layout that preserves existing X360 mappings."""
    buttons: dict[str, dict[str, str]] = {}
    for source in profile_button_sources(profile):
        buttons[source] = {
            "target": DEFAULT_X360_TARGETS.get(source, "disabled"),
            "key": "",
            "normally": "open",
        }
    return {
        "version": 3,
        "buttons": buttons,
        "axes": dict(DEFAULT_ANALOG_LAYOUT),
        "digital": dict(DEFAULT_DIGITAL_LAYOUT),
    }


def is_valid_keyboard_key(value: Any) -> bool:
    """Return whether a value is a single key name accepted by the backend."""
    return bool(_KEY_NAME_PATTERN.fullmatch(str(value).strip()))


def normalize_controller_layout(
    layout: Any,
    profile: dict[str, Any],
) -> dict[str, Any]:
    """Validate a saved layout and fill newly introduced profile controls."""
    defaults = default_controller_layout(profile)
    stored_buttons = layout.get("buttons", {}) if isinstance(layout, dict) else {}
    if not isinstance(stored_buttons, dict):
        stored_buttons = {}

    normalized: dict[str, dict[str, str]] = {}
    for source, default in defaults["buttons"].items():
        configured = stored_buttons.get(source, {})
        if not isinstance(configured, dict):
            configured = {}

        target = str(configured.get("target", default["target"])).strip().lower()
        if target not in _ALLOWED_TARGETS:
            target = "disabled"

        key = str(configured.get("key", "")).strip().lower()
        if not is_valid_keyboard_key(key):
            key = ""

        polarity = str(
            configured.get("normally", configured.get("polarity", "open"))
        ).strip().lower().replace("-", "_").replace(" ", "_")
        if polarity in {"closed", "nc", "normally_closed"}:
            polarity = "closed"
        else:
            polarity = "open"

        # Hat-switch directions are mutually encoded positions, not independent
        # electrical contacts. Inverting a neutral hat would falsely press all
        # four directions, so NO/NC is not applicable to those sources.
        if source in _DPAD_SOURCES:
            polarity = "open"

        normalized[source] = {
            "target": target,
            "key": key if target == "keyboard" else "",
            "normally": polarity,
        }

    stored_axes = layout.get("axes", {}) if isinstance(layout, dict) else {}
    stored_digital = layout.get("digital", {}) if isinstance(layout, dict) else {}
    return {
        "version": 3,
        "buttons": normalized,
        "axes": normalize_analog_layout(stored_axes),
        "digital": normalize_digital_layout(stored_digital),
    }


def resolve_x360_button_states(
    source_states: dict[str, bool],
    layout: dict[str, Any],
) -> dict[str, bool]:
    """Combine all physical inputs routed to each virtual Xbox 360 control."""
    mapped = {name: False for name in X360_BUTTON_NAMES}
    button_layout = layout.get("buttons", {}) if isinstance(layout, dict) else {}
    if not isinstance(button_layout, dict):
        return mapped

    for source, entry in button_layout.items():
        if not source_states.get(source, False) or not isinstance(entry, dict):
            continue
        target = str(entry.get("target", "disabled"))
        if target.startswith("x360:"):
            output_name = target.partition(":")[2]
            if output_name in mapped:
                mapped[output_name] = True
    return mapped


def decode_button_polarity(raw_pressed: bool, normally: str = "open") -> bool:
    """Convert an active-high or active-low raw switch state to pressed=True."""
    is_pressed = bool(raw_pressed)
    return not is_pressed if str(normally).strip().lower() in {
        "closed", "nc", "normally_closed", "normally closed"
    } else is_pressed
