from __future__ import annotations

import math
import time

try:
    import pyautogui
except ImportError:
    pyautogui = None


def _mouse_backend():
    if pyautogui is None:
        raise RuntimeError(
            "Desktop mouse control is unavailable because PyAutoGUI is not installed."
        )
    return pyautogui


# PyAutoGUI otherwise inserts its global PAUSE after every operation. That
# default is useful for scripts but makes a high-frequency gamepad mouse feel
# delayed and sticky.
if pyautogui is not None:
    pyautogui.PAUSE = 0.0


class MouseMotion:
    """Frame-rate independent, fractional and smoothly filtered mouse motion."""

    def __init__(self, smoothing_ms: float = 10.0):
        self.smoothing_seconds = max(0.001, float(smoothing_ms) / 1000.0)
        self.reset()

    def reset(self) -> None:
        self._last_time: float | None = None
        self._velocity_x = 0.0
        self._velocity_y = 0.0
        self._remainder_x = 0.0
        self._remainder_y = 0.0

    def update(
        self,
        target_x: float,
        target_y: float,
        now: float | None = None,
    ) -> tuple[int, int]:
        now = time.monotonic() if now is None else float(now)
        if self._last_time is None:
            dt = 1.0 / 120.0
        else:
            dt = max(0.0005, min(0.05, now - self._last_time))
        self._last_time = now

        alpha = 1.0 - math.exp(-dt / self.smoothing_seconds)
        self._velocity_x += (float(target_x) - self._velocity_x) * alpha
        self._velocity_y += (float(target_y) - self._velocity_y) * alpha

        self._remainder_x += self._velocity_x * dt
        self._remainder_y += self._velocity_y * dt

        dx = math.trunc(self._remainder_x)
        dy = math.trunc(self._remainder_y)
        self._remainder_x -= dx
        self._remainder_y -= dy
        return dx, dy


class Mouse:
    @staticmethod
    def size() -> tuple[int, int]:
        backend = _mouse_backend()
        width, height = backend.size()
        return int(width), int(height)

    @staticmethod
    def move(x: int, y: int, duration: float = 0.0) -> None:
        _mouse_backend().moveTo(x, y, duration=duration)

    @staticmethod
    def moveRel(dx: int, dy: int, duration: float = 0.0) -> None:
        backend = _mouse_backend()
        dx, dy = int(dx), int(dy)
        if not dx and not dy:
            return

        # Use PyAutoGUI's own fail-safe check as the fast path. Reading the
        # cursor position separately before every remote mouse event duplicates
        # that OS query and adds latency to high-frequency touchpad movement.
        # Only bypass the safeguard for the single move that is rejected at a
        # fail-safe corner, then restore it even if the retry fails.
        try:
            backend.moveRel(dx, dy, duration=duration)
        except Exception as exc:
            failsafe_exception = getattr(backend, "FailSafeException", None)
            if (
                failsafe_exception is None
                or not isinstance(exc, failsafe_exception)
                or not bool(backend.FAILSAFE)
            ):
                raise

            failsafe_enabled = bool(backend.FAILSAFE)
            try:
                backend.FAILSAFE = False
                backend.moveRel(dx, dy, duration=duration)
            finally:
                backend.FAILSAFE = failsafe_enabled

    @staticmethod
    def leftClick() -> None:
        _mouse_backend().click(button="left")

    @staticmethod
    def rightClick() -> None:
        _mouse_backend().click(button="right")

    @staticmethod
    def buttonDown(button: str) -> None:
        _mouse_backend().mouseDown(button=button)

    @staticmethod
    def buttonUp(button: str) -> None:
        _mouse_backend().mouseUp(button=button)

    @staticmethod
    def scroll(amount: int) -> None:
        _mouse_backend().scroll(int(amount))
