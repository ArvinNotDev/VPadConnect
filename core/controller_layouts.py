"""Versioned shared JSON layouts for the desktop and Flutter controller editors."""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

from core.utils.paths import config_path

SCHEMA_VERSION = 1
CONTROL_TYPES = {"button", "joystick", "touchpad", "slider"}
ORIENTATIONS = {"auto", "portrait", "landscape"}
CONTROL_ACTIONS = {
    "A", "B", "X", "Y", "LB", "RB", "BACK", "START", "GUIDE", "L3", "R3",
    "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT", "left", "right", "L2", "R2",
}
_CONTROL_ACTIONS = {
    "button": CONTROL_ACTIONS - {"left", "right", "L2", "R2"},
    "joystick": {"left", "right"},
    "touchpad": {"left", "right"},
    "slider": {"L2", "R2"},
}
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_LAYOUT_PATH = config_path("controller_layouts.json")


class ControllerLayoutError(ValueError):
    pass


def _new_id() -> str:
    return uuid.uuid4().hex


def default_controller_layout(name: str = "My Controller") -> dict[str, Any]:
    layout_id = _new_id()
    controls = [
        {"id": _new_id(), "type": "joystick", "x": .07, "y": .60, "width": .25, "height": .32,
         "label": "LEFT STICK", "action": "left", "visual": {"background": "#263C59", "foreground": "#EAF1FF", "opacity": .78},
         "config": {"deadzone": .12, "sensitivity": 1.0}},
        {"id": _new_id(), "type": "joystick", "x": .68, "y": .60, "width": .25, "height": .32,
         "label": "RIGHT STICK", "action": "right", "visual": {"background": "#263C59", "foreground": "#EAF1FF", "opacity": .78},
         "config": {"deadzone": .12, "sensitivity": 1.0}},
        {"id": _new_id(), "type": "button", "x": .75, "y": .26, "width": .12, "height": .13,
         "label": "A", "action": "A", "visual": {"background": "#263C59", "foreground": "#FFFFFF", "opacity": .88}, "config": {}},
        {"id": _new_id(), "type": "button", "x": .62, "y": .13, "width": .12, "height": .13,
         "label": "X", "action": "X", "visual": {"background": "#263C59", "foreground": "#FFFFFF", "opacity": .88}, "config": {}},
        {"id": _new_id(), "type": "button", "x": .88, "y": .13, "width": .12, "height": .13,
         "label": "B", "action": "B", "visual": {"background": "#263C59", "foreground": "#FFFFFF", "opacity": .88}, "config": {}},
        {"id": _new_id(), "type": "button", "x": .75, "y": .00, "width": .12, "height": .13,
         "label": "Y", "action": "Y", "visual": {"background": "#263C59", "foreground": "#FFFFFF", "opacity": .88}, "config": {}},
    ]
    return {"schema_version": SCHEMA_VERSION, "id": layout_id, "name": str(name)[:48],
            "orientation": "auto", "canvas": {"width": 1.0, "height": 1.0}, "controls": controls}


def validate_controller_layout(value: Any) -> dict[str, Any]:
    if (not isinstance(value, dict)
            or type(value.get("schema_version")) is not int
            or value.get("schema_version") != SCHEMA_VERSION):
        raise ControllerLayoutError("Unsupported controller layout schema.")
    allowed_layout_fields = {
        "schema_version", "id", "name", "orientation", "canvas", "controls",
    }
    if set(value) - allowed_layout_fields:
        raise ControllerLayoutError(
            "This layout contains unsupported fields; importing it would discard data."
        )
    layout_id, name, orientation, controls = (
        value.get("id"), value.get("name"), value.get("orientation"), value.get("controls")
    )
    if (not isinstance(layout_id, str) or not _ID.fullmatch(layout_id)
            or not isinstance(name, str) or not name.strip() or len(name) > 48
            or not isinstance(orientation, str) or orientation not in ORIENTATIONS
            or not isinstance(controls, list) or len(controls) > 32):
        raise ControllerLayoutError("Controller layout metadata is invalid.")
    canvas = value.get("canvas", {"width": 1.0, "height": 1.0})
    if (not isinstance(canvas, dict)
            or set(canvas) - {"width", "height"}
            or any(isinstance(canvas.get(key), bool)
                   or not isinstance(canvas.get(key), (int, float))
                   or not math.isclose(float(canvas[key]), 1.0, abs_tol=1e-6)
                   for key in ("width", "height"))):
        raise ControllerLayoutError(
            "Only the normalized 1 × 1 layout canvas is supported; importing this file would change its coordinates."
        )
    normalized_controls = []
    ids: set[str] = set()
    for control in controls:
        if not isinstance(control, dict):
            raise ControllerLayoutError("Each control must be a JSON object.")
        allowed_control_fields = {
            "id", "type", "x", "y", "width", "height", "label", "action",
            "visual", "config",
        }
        if set(control) - allowed_control_fields:
            raise ControllerLayoutError(
                "A control contains unsupported fields; importing it would discard data."
            )
        control_id, kind, label, action = (
            control.get("id"), control.get("type"), control.get("label"), control.get("action")
        )
        visual, config = control.get("visual"), control.get("config")
        if (not isinstance(control_id, str) or not _ID.fullmatch(control_id) or control_id in ids
                or not isinstance(kind, str) or kind not in CONTROL_TYPES
                or not isinstance(label, str) or len(label) > 24
                or not isinstance(action, str) or action not in _CONTROL_ACTIONS.get(kind, set())
                or not isinstance(visual, dict) or not isinstance(config, dict)):
            raise ControllerLayoutError("A controller control has invalid identity or mapping fields.")
        ids.add(control_id)
        coords = {}
        for field, lower, upper in (("x", 0.0, 1.0), ("y", 0.0, 1.0),
                                    ("width", .06, 1.0), ("height", .06, 1.0)):
            number = control.get(field)
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not lower <= number <= upper:
                raise ControllerLayoutError(f"Control {field} must be normalized between {lower:g} and {upper:g}.")
            coords[field] = float(number)
        if coords["x"] + coords["width"] > 1.00001 or coords["y"] + coords["height"] > 1.00001:
            raise ControllerLayoutError("A controller control extends outside the normalized canvas.")
        background, foreground, opacity = (
            visual.get("background"), visual.get("foreground"), visual.get("opacity")
        )
        if set(visual) - {"background", "foreground", "opacity"}:
            raise ControllerLayoutError(
                "Control visuals contain unsupported fields; importing them would discard data."
            )
        if (not isinstance(background, str) or not _COLOR.fullmatch(background)
                or not isinstance(foreground, str) or not _COLOR.fullmatch(foreground)
                or isinstance(opacity, bool) or not isinstance(opacity, (int, float)) or not 0 <= opacity <= 1):
            raise ControllerLayoutError("Control visual properties are invalid.")
        if kind == "joystick":
            if set(config) - {"deadzone", "sensitivity"}:
                raise ControllerLayoutError("Joystick configuration contains unsupported fields.")
            for key, default, low, high in (("deadzone", .12, 0, .8), ("sensitivity", 1.0, .1, 3.0)):
                number = config.get(key, default)
                if isinstance(number, bool) or not isinstance(number, (int, float)) or not low <= number <= high:
                    raise ControllerLayoutError("Joystick sensitivity settings are invalid.")
        elif kind == "touchpad":
            if set(config) - {"sensitivity", "tap_to_click"}:
                raise ControllerLayoutError("Touchpad configuration contains unsupported fields.")
            number = config.get("sensitivity", 1.0)
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not .1 <= number <= 5.0:
                raise ControllerLayoutError("Touchpad sensitivity is invalid.")
            if type(config.get("tap_to_click", True)) is not bool:
                raise ControllerLayoutError("Touchpad tap-to-click setting is invalid.")
        elif kind == "slider":
            if set(config) - {"orientation", "min", "max"}:
                raise ControllerLayoutError("Slider configuration contains unsupported fields.")
            slider_orientation = config.get("orientation", "vertical")
            minimum, maximum = config.get("min", 0), config.get("max", 255)
            if (not isinstance(slider_orientation, str)
                    or slider_orientation not in {"vertical", "horizontal"}
                    or type(minimum) is not int or type(maximum) is not int
                    or not 0 <= minimum < maximum <= 255):
                raise ControllerLayoutError("Slider range or orientation is invalid.")
        elif config:
            raise ControllerLayoutError("Button configuration must be empty.")
        normalized_controls.append({
            "id": control_id, "type": kind, **coords, "label": label,
            "action": action,
            "visual": {"background": background.upper(), "foreground": foreground.upper(), "opacity": float(opacity)},
            "config": dict(config),
        })
    return {
        "schema_version": SCHEMA_VERSION, "id": layout_id, "name": name.strip(),
        "orientation": orientation, "canvas": {"width": 1.0, "height": 1.0},
        "controls": normalized_controls,
    }


def load_controller_layouts(path: str | Path | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path is not None else DEFAULT_LAYOUT_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        values = raw.get("layouts") if isinstance(raw, dict) else None
        if isinstance(values, list):
            return [validate_controller_layout(item) for item in values]
    except (OSError, ValueError, TypeError):
        pass
    return [default_controller_layout()]


def reset_controller_layouts(path: str | Path | None = None) -> None:
    """Remove saved custom layouts so the built-in controller layout is used."""
    target = Path(path) if path is not None else DEFAULT_LAYOUT_PATH
    target.unlink(missing_ok=True)


def save_controller_layouts(layouts: list[dict[str, Any]], path: str | Path | None = None) -> None:
    target = Path(path) if path is not None else DEFAULT_LAYOUT_PATH
    validated = [validate_controller_layout(item) for item in layouts]
    if len({item["id"] for item in validated}) != len(validated):
        raise ControllerLayoutError("Layout IDs must be unique.")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=target.parent,
            prefix=target.name + ".", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            json.dump({"schema_version": SCHEMA_VERSION, "layouts": validated}, stream,
                      ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def save_controller_layout(layout: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    validated = validate_controller_layout(layout)
    target = Path(path) if path is not None else DEFAULT_LAYOUT_PATH
    # A missing library should start empty for persistence. The UI layer can
    # still present its built-in starter layout without saving it implicitly.
    layouts = load_controller_layouts(target) if target.exists() else []
    layouts = [item for item in layouts if item["id"] != validated["id"]]
    layouts.append(validated)
    save_controller_layouts(layouts, target)
    return validated
