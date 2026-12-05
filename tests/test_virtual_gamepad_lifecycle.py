"""Regression tests for immediate ViGEm target teardown."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path


def _load_isolated_emulator_module():
    module_name = "_vpadconnect_emulator_lifecycle_test"
    if module_name in sys.modules:
        return sys.modules[module_name]

    fake_vgamepad = types.ModuleType("vgamepad")
    package_root = Path(__file__).resolve().parents[1]
    module_path = package_root / "core" / "emulator.py"
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    previous = sys.modules.get("vgamepad")
    previous_keyboard = sys.modules.get("keyboard")
    sys.modules["vgamepad"] = fake_vgamepad
    # The lifecycle test never emits keyboard input. Stub the optional runtime
    # dependency so this test remains isolated on minimal CI runners.
    sys.modules["keyboard"] = types.ModuleType("keyboard")
    try:
        spec.loader.exec_module(module)
    finally:
        if previous is None:
            sys.modules.pop("vgamepad", None)
        else:
            sys.modules["vgamepad"] = previous
        if previous_keyboard is None:
            sys.modules.pop("keyboard", None)
        else:
            sys.modules["keyboard"] = previous_keyboard
    return module


def test_x360_shutdown_unplugs_target_immediately_and_only_once():
    emulator_module = _load_isolated_emulator_module()
    events = []
    device_path = "test-hid-device-path"

    class FakeVGamepad:
        def __init__(self, callback):
            self.callback = callback

        def reset(self):
            events.append("reset")

        def update(self):
            events.append("neutral-report")

        def __del__(self):
            events.append("unplug-and-free-target")

    instance = emulator_module.EmulateX360.__new__(emulator_module.EmulateX360)
    instance.device_path = device_path
    instance.controller_name = "Test Controller"
    instance._shutdown = False
    instance._external_rumble_callback = None
    instance.rumble = None
    instance._vibration_enabled = True
    instance.v_x360 = FakeVGamepad(instance._on_xinput_vibration)

    with emulator_module.ListOfAllControllers.lock:
        emulator_module.ListOfAllControllers.controllers_path.append(device_path)
        emulator_module.ListOfAllControllers.controllers_name.append("Test Controller")

    instance.shutdown()

    assert instance.v_x360 is None
    assert events == ["reset", "neutral-report", "unplug-and-free-target"]
    assert device_path not in emulator_module.ListOfAllControllers.controllers_path
    assert "Test Controller" not in emulator_module.ListOfAllControllers.controllers_name

    instance.shutdown()
    assert events == ["reset", "neutral-report", "unplug-and-free-target"]


def test_shutdown_stops_rumble_even_when_rumble_cleanup_raises():
    emulator_module = _load_isolated_emulator_module()
    events = []

    class BrokenRumble:
        def stop(self):
            events.append("rumble-stop")
            raise RuntimeError("simulated rumble cleanup error")

    class FakeVGamepad:
        def reset(self):
            events.append("reset")

        def update(self):
            events.append("update")

        def __del__(self):
            events.append("unplug")

    instance = emulator_module.EmulateX360.__new__(emulator_module.EmulateX360)
    instance.device_path = "test-rumble-error"
    instance.controller_name = "Test Controller"
    instance._shutdown = False
    instance._external_rumble_callback = None
    instance.rumble = BrokenRumble()
    instance._vibration_enabled = True
    instance.v_x360 = FakeVGamepad()

    instance.shutdown()

    assert instance.v_x360 is None
    assert events == ["rumble-stop", "reset", "update", "unplug"]
