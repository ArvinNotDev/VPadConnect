"""DualSense touchpad decoding and native Windows mouse gestures.

The report layout follows the public DualSense HID format documented by the
Linux hid-playstation driver. This is an independent Python implementation.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time

from core.mouse import Mouse


TOUCH_POINT_INACTIVE = 0x80
TOUCHPAD_CLICK_MASK = 0x02


@dataclass(frozen=True)
class TouchPoint:
    contact_id: int
    x: int
    y: int


@dataclass(frozen=True)
class TouchpadFrame:
    points: tuple[TouchPoint, ...]
    click_pressed: bool


@dataclass
class _Contact:
    point: TouchPoint
    start_x: int
    start_y: int
    started_at: float
    last_x: int
    last_y: int
    moved: bool = False
    ended_at: float | None = None


def _decode_touch_point(report: bytes, offset: int) -> TouchPoint | None:
    if offset < 0 or offset + 4 > len(report):
        return None
    contact, x_low, packed, y_high = report[offset:offset + 4]
    if contact & TOUCH_POINT_INACTIVE:
        return None
    x = x_low | ((packed & 0x0F) << 8)
    y = ((packed >> 4) & 0x0F) | (y_high << 4)
    return TouchPoint(contact & 0x7F, x, y)


def decode_dualsense_touchpad_report(report: bytes) -> TouchpadFrame | None:
    """Decode active contacts and the physical touchpad click from HID input."""
    report = bytes(report)
    if not report:
        return None
    if report[0] == 0x01:
        if len(report) < 64:
            return None
        payload_offset = 1
    elif report[0] == 0x31:
        if len(report) < 78:
            return None
        payload_offset = 2
    else:
        return None

    # buttons[2] is at payload byte 9; the two four-byte touch points start
    # at payload byte 32 in the shared USB/Bluetooth input-report structure.
    click_pressed = bool(report[payload_offset + 9] & TOUCHPAD_CLICK_MASK)
    points_offset = payload_offset + 32
    points = tuple(
        point
        for point in (
            _decode_touch_point(report, points_offset),
            _decode_touch_point(report, points_offset + 4),
        )
        if point is not None
    )
    return TouchpadFrame(points=points, click_pressed=click_pressed)


class DualSenseTouchpadMouse:
    """Convert the DualSense capacitive surface into native mouse gestures."""

    MOVE_THRESHOLD = 48
    DOUBLE_TAP_DISTANCE = 240
    TWO_FINGER_JOIN_SECONDS = 0.150
    TAP_MAX_SECONDS = 0.280
    DOUBLE_TAP_HOLD_SECONDS = 0.150
    CLICK_RELEASE_SECONDS = 0.100

    def __init__(
        self,
        *,
        enabled: bool = True,
        sensitivity: float = 1.7,
        scroll_sensitivity: float = 2.0,
        reverse_scroll: bool = False,
        tap_to_click: bool = True,
        tap_delay_ms: int = 450,
        mouse=None,
    ):
        self.mouse = mouse or Mouse
        self.configure({
            "enabled": enabled,
            "sensitivity": sensitivity,
            "scroll_sensitivity": scroll_sensitivity,
            "reverse_scroll": reverse_scroll,
            "tap_to_click": tap_to_click,
            "tap_delay_ms": tap_delay_ms,
        })
        self.reset()

    def configure(self, settings: dict) -> None:
        self.enabled = bool(settings.get("enabled", True))
        self.sensitivity = self._clamp(settings.get("sensitivity", 1.7), 0.25, 4.0, 1.7)
        self.scroll_sensitivity = self._clamp(
            settings.get("scroll_sensitivity", 2.0), 0.25, 6.0, 2.0
        )
        self.reverse_scroll = bool(settings.get("reverse_scroll", False))
        self.tap_to_click = bool(settings.get("tap_to_click", True))
        try:
            delay = int(settings.get("tap_delay_ms", 450))
        except (TypeError, ValueError):
            delay = 450
        self.tap_delay_seconds = max(100, min(500, delay)) / 1000.0
        if not self.enabled:
            self.reset()

    @staticmethod
    def _clamp(value, lower: float, upper: float, fallback: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = fallback
        if not math.isfinite(number):
            number = fallback
        return max(lower, min(upper, number))

    def reset(self) -> None:
        """Cancel gesture state and release every mouse button owned by us."""
        for button, sources in getattr(self, "_button_sources", {}).items():
            if sources:
                try:
                    self.mouse.buttonUp(button)
                except Exception:
                    pass
        self._button_sources: dict[str, set[str]] = {}
        self._pending_releases: list[tuple[float, str, str]] = []
        self._click_sequence = 0
        self._contacts: dict[int, _Contact] = {}
        self._gesture_contacts: list[_Contact] = []
        self._multi_gesture = False
        self._two_finger_tap_candidate = False
        self._double_tap_candidate_id: int | None = None
        self._double_tap_deadline: float | None = None
        self._dragging = False
        self._pending_tap: tuple[float, int, int] | None = None
        self._scroll_remainder = 0.0
        self._pointer_remainder_x = 0.0
        self._pointer_remainder_y = 0.0
        self._hardware_click = False

    def _set_button_source(self, button: str, source: str, pressed: bool) -> None:
        sources = self._button_sources.setdefault(button, set())
        if pressed:
            if source in sources:
                return
            was_up = not sources
            sources.add(source)
            if was_up:
                try:
                    self.mouse.buttonDown(button)
                except Exception:
                    sources.discard(source)
        else:
            if source not in sources:
                return
            sources.remove(source)
            if not sources:
                self._button_sources.pop(button, None)
                try:
                    self.mouse.buttonUp(button)
                except Exception:
                    pass

    def _click(self, button: str, now: float) -> None:
        # Unique sources prevent an earlier click's release deadline from
        # releasing a later click of the same mouse button.
        self._click_sequence += 1
        source = f"click:{button}:{self._click_sequence}"
        self._set_button_source(button, source, True)
        self._pending_releases.append(
            (now + self.CLICK_RELEASE_SECONDS, button, source)
        )

    def _release_due_buttons(self, now: float) -> None:
        pending = []
        for deadline, button, source in self._pending_releases:
            if now >= deadline:
                self._set_button_source(button, source, False)
            else:
                pending.append((deadline, button, source))
        self._pending_releases = pending

    def _flush_pending_tap(self, now: float) -> None:
        pending = self._pending_tap
        if pending is None:
            return
        tap_at, _x, _y = pending
        if now - tap_at >= self.tap_delay_seconds:
            self._pending_tap = None
            self._click("left", now)

    def _begin_gesture(self, points: tuple[TouchPoint, ...], now: float) -> None:
        self._gesture_contacts = []
        self._multi_gesture = len(points) > 1
        self._two_finger_tap_candidate = len(points) == 2
        self._dragging = False
        self._double_tap_candidate_id = None
        self._double_tap_deadline = None

        if len(points) == 1 and self._pending_tap is not None:
            tap_at, tap_x, tap_y = self._pending_tap
            point = points[0]
            near_previous = math.hypot(
                point.x - tap_x, point.y - tap_y
            ) <= self.DOUBLE_TAP_DISTANCE
            if now - tap_at <= self.tap_delay_seconds and near_previous:
                self._pending_tap = None
                self._double_tap_candidate_id = point.contact_id
                self._double_tap_deadline = now + self.DOUBLE_TAP_HOLD_SECONDS
            elif now - tap_at > self.tap_delay_seconds:
                self._flush_pending_tap(now)
            else:
                self._pending_tap = None
                self._click("left", now)

        self._contacts = {}
        for point in points:
            contact = _Contact(
                point=point,
                start_x=point.x,
                start_y=point.y,
                started_at=now,
                last_x=point.x,
                last_y=point.y,
            )
            self._contacts[point.contact_id] = contact
            self._gesture_contacts.append(contact)

    def _finish_gesture(self, now: float) -> None:
        contacts = self._gesture_contacts
        if not contacts:
            self._clear_gesture()
            return

        if self._dragging:
            self._set_button_source("left", "drag", False)

        if self._multi_gesture:
            if (
                self._two_finger_tap_candidate
                and len(contacts) == 2
                and all(not contact.moved for contact in contacts)
                and max(contact.started_at for contact in contacts)
                    - min(contact.started_at for contact in contacts)
                    <= self.TWO_FINGER_JOIN_SECONDS
                and now - min(contact.started_at for contact in contacts)
                    <= self.TAP_MAX_SECONDS
                and all(contact.ended_at is not None for contact in contacts)
                and abs(contacts[0].ended_at - contacts[1].ended_at) <= 0.180
            ):
                self._click("right", now)
            self._pending_tap = None
        else:
            contact = contacts[0]
            duration = now - contact.started_at
            if not self._dragging and not contact.moved and duration <= self.TAP_MAX_SECONDS and self.tap_to_click:
                if self._double_tap_candidate_id is not None:
                    try:
                        self.mouse.leftClick()
                        self.mouse.leftClick()
                    except Exception:
                        pass
                else:
                    self._pending_tap = (now, contact.start_x, contact.start_y)

        self._clear_gesture()

    def _clear_gesture(self) -> None:
        self._contacts = {}
        self._gesture_contacts = []
        self._multi_gesture = False
        self._two_finger_tap_candidate = False
        self._double_tap_candidate_id = None
        self._double_tap_deadline = None
        self._dragging = False
        self._scroll_remainder = 0.0

    def process(self, report: bytes, now: float | None = None) -> bool:
        """Consume one DualSense input report; return whether it was decoded."""
        frame = decode_dualsense_touchpad_report(report)
        if frame is None:
            return False
        if not self.enabled:
            return True

        now = time.monotonic() if now is None else float(now)
        self._release_due_buttons(now)
        self._flush_pending_tap(now)

        if frame.click_pressed != self._hardware_click:
            self._hardware_click = frame.click_pressed
            self._set_button_source("left", "hardware", self._hardware_click)

        current = {point.contact_id: point for point in frame.points}
        if not self._contacts and current:
            self._begin_gesture(frame.points, now)
            return True

        if self._contacts and not current:
            for contact in self._contacts.values():
                contact.ended_at = now
            self._finish_gesture(now)
            return True
        if not current:
            return True

        removed_ids = set(self._contacts) - set(current)
        for contact_id in removed_ids:
            self._contacts[contact_id].ended_at = now
            self._contacts.pop(contact_id, None)

        new_ids = set(current) - set(self._contacts)
        if new_ids:
            entering_multi = not self._multi_gesture
            self._multi_gesture = True
            if entering_multi and self._dragging:
                self._set_button_source("left", "drag", False)
                self._dragging = False
            if len(current) == 2 and len(self._gesture_contacts) == 1:
                first = self._gesture_contacts[0]
                self._two_finger_tap_candidate = (
                    not first.moved
                    and now - first.started_at <= self.TWO_FINGER_JOIN_SECONDS
                )
            else:
                self._two_finger_tap_candidate = False
            for point in frame.points:
                if point.contact_id in new_ids:
                    contact = _Contact(
                        point=point,
                        start_x=point.x,
                        start_y=point.y,
                        started_at=now,
                        last_x=point.x,
                        last_y=point.y,
                    )
                    self._contacts[point.contact_id] = contact
                    self._gesture_contacts.append(contact)

        deltas = []
        for contact_id, point in current.items():
            contact = self._contacts.get(contact_id)
            if contact is None:
                continue
            dx = point.x - contact.last_x
            dy = point.y - contact.last_y
            if math.hypot(
                point.x - contact.start_x, point.y - contact.start_y
            ) > self.MOVE_THRESHOLD:
                contact.moved = True
                self._two_finger_tap_candidate = False
            contact.point = point
            contact.last_x = point.x
            contact.last_y = point.y
            deltas.append((dx, dy))

        if len(current) >= 2 or self._multi_gesture:
            if deltas and not self._two_finger_tap_candidate:
                average_dy = sum(delta[1] for delta in deltas) / max(1, len(deltas))
                direction = 1.0 if self.reverse_scroll else -1.0
                self._scroll_remainder += (
                    average_dy * direction * self.scroll_sensitivity / 30.0
                )
                steps = math.trunc(self._scroll_remainder)
                if steps:
                    self._scroll_remainder -= steps
                    try:
                        self.mouse.scroll(max(-20, min(20, steps)))
                    except Exception:
                        pass
        elif len(current) == 1 and deltas:
            contact = next(iter(self._contacts.values()))
            dx, dy = deltas[0]
            if self._double_tap_candidate_id == contact.point.contact_id:
                hold_reached = (
                    self._double_tap_deadline is not None
                    and now >= self._double_tap_deadline
                )
                if (contact.moved or hold_reached) and not self._dragging:
                    self._dragging = True
                    self._set_button_source("left", "drag", True)
                if self._dragging and (dx or dy):
                    self._move_pointer(dx, dy)
            elif dx or dy:
                self._move_pointer(dx, dy)

        if (
            len(current) == 1
            and self._double_tap_candidate_id is not None
            and not self._dragging
            and self._double_tap_deadline is not None
            and now >= self._double_tap_deadline
        ):
            self._dragging = True
            self._set_button_source("left", "drag", True)

        return True

    def _move_pointer(self, dx: int, dy: int) -> None:
        self._pointer_remainder_x += dx * self.sensitivity
        self._pointer_remainder_y += dy * self.sensitivity
        move_x = int(round(self._pointer_remainder_x))
        move_y = int(round(self._pointer_remainder_y))
        self._pointer_remainder_x -= move_x
        self._pointer_remainder_y -= move_y
        if not move_x and not move_y:
            return
        try:
            self.mouse.moveRel(move_x, move_y, duration=0)
        except Exception:
            pass
