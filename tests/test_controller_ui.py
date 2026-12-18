"""Headless regressions for controller UI behavior and theme palettes."""

from __future__ import annotations

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import importlib
import sys
import types
from unittest.mock import patch

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem, QWidget
from ui.pages.raw_hid_terminal import RawHidTerminalDialog

from ui.pages.modal.add_controller import AddControllerDialog
from pathlib import Path
import threading
import xml.etree.ElementTree as ET

from core.windows_notifications import WindowsNotificationService


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app





def test_native_notification_payloads_have_non_empty_controller_messages():
    disconnected = WindowsNotificationService.normalize_payload(
        "Controller disconnected", " \x00\u200b ", "warning"
    )
    reconnected = WindowsNotificationService.normalize_payload(
        "Controller reconnected", None, "success"
    )
    assert disconnected == (
        "Controller disconnected",
        "The controller connection was lost. Reconnect it to continue.",
        "warning",
    )
    assert reconnected == (
        "Controller reconnected",
        "The controller is connected again and ready to use.",
        "success",
    )


def test_known_status_notifications_have_fallback_body_text():
    for title, kind in (
        ("Low controller battery", "battery"),
        ("Controller disconnected", "warning"),
        ("Controller reconnected", "success"),
    ):
        payload = WindowsNotificationService.normalize_payload(title, None, kind)
        assert payload is not None and payload[0] == title and payload[1]


def test_empty_native_notification_is_ignored():
    assert WindowsNotificationService.normalize_payload(" \x00 ", " \u200b ", "info") is None


def test_native_notification_xml_uses_toast_generic_and_escapes_text():
    xml = WindowsNotificationService.build_toast_xml(
        "Controller <disconnected>", "DualSense & controller is ready."
    )
    root = ET.fromstring(xml)
    binding = root.find("./visual/binding")
    assert root.tag == "toast"
    assert binding is not None and binding.attrib["template"] == "ToastGeneric"
    assert [node.text for node in binding.findall("text")] == [
        "Controller <disconnected>", "DualSense & controller is ready."
    ]


def test_native_notification_dispatches_using_winrt_notifier(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    delivered = threading.Event()

    class FakeXmlDocument:
        def load_xml(self, value):
            self.xml = value

    class FakeToastNotification:
        def __init__(self, document):
            self.document = document

    class FakeNotifier:
        def __init__(self):
            self.notifications = []
        def show(self, notification):
            self.notifications.append(notification)
            delivered.set()

    service = WindowsNotificationService()
    notifier = FakeNotifier()
    service._load_backend = lambda: (FakeXmlDocument, FakeToastNotification, notifier)
    assert service.notify("Controller disconnected", "DualSense lost connection.", "warning")
    assert delivered.wait(2.0)
    service.shutdown()
    assert len(notifier.notifications) == 1


def test_native_notification_service_is_disabled_off_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    service = WindowsNotificationService()
    assert not service.notify("Controller disconnected", "Device lost.", "warning")
    assert service._worker is None
    service.shutdown()


def test_installer_registers_the_notification_app_user_model_id():
    installer_path = Path(__file__).resolve().parents[1] / "installer" / "VPadConnect.iss"
    installer = installer_path.read_text(encoding="utf-8")
    assert f'#define AppUserModelId "{WindowsNotificationService.APP_USER_MODEL_ID}"' in installer
    assert installer.count('AppUserModelID: "{#AppUserModelId}"') == 2


def _native_input_stubs():
    pyautogui = types.ModuleType("pyautogui")
    pyautogui.PAUSE = 0.0
    pyautogui.FAILSAFE = True
    pyautogui.FailSafeException = type("FailSafeException", (Exception,), {})
    return {
        "vgamepad": types.ModuleType("vgamepad"),
        "keyboard": types.ModuleType("keyboard"),
        "pyautogui": pyautogui,
    }


def _flush_deferred_deletes(qapp):
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


def test_add_controller_refresh_action_and_empty_state(qapp):
    dialog = AddControllerDialog()
    refresh_calls = []
    dialog.refresh_requested.connect(lambda: refresh_calls.append(True))

    dialog.emu_list.addItem("Emulate Xbox")
    dialog.emu_list.setCurrentRow(0)
    dialog.set_hid_devices(["DualSense", "DualShock 4"])
    assert dialog.hid_list.count() == 2
    assert dialog.hid_list.currentRow() == 0
    assert dialog._accept_button.isEnabled()

    dialog.refresh_button.click()
    assert refresh_calls == [True]

    dialog.set_hid_devices([])
    assert dialog.hid_list.count() == 1
    assert dialog.hid_list.currentRow() == -1
    assert not dialog._accept_button.isEnabled()
    assert dialog.get_selections()[0] is None

    dialog.deleteLater()
    _flush_deferred_deletes(qapp)


class _FakeXInputInstance:
    def __init__(self, device_path):
        self.device_path = device_path
        self.supports_rumble = True
        self._last_monitor = None

    def set_xinput_vibration(self, _left, _right):
        pass


def test_input_test_uses_light_palette_and_hides_web_only_fields(qapp):
    with patch.dict(sys.modules, _native_input_stubs()):
        page_module = importlib.import_module("ui.pages.controllers")
        web_card = page_module.X360TestCard(
            _FakeXInputInstance("web-session-123"), "Phone", True
        )
        assert web_card.battery_icon.width() == 22
        assert web_card.battery_info.isHidden()
        assert web_card.vibration_button.isHidden()
        web_card.apply_theme("light")
        assert "#ffffff" in web_card.styleSheet()
        assert "#edf3fc" in web_card.surface.styleSheet()
        web_card.view_timer.stop()
        web_card.deleteLater()

        physical_card = page_module.X360TestCard(
            _FakeXInputInstance("physical-controller"), "DualSense", True
        )
        assert physical_card.battery_icon.width() == 22
        assert not physical_card.battery_info.isHidden()
        assert not physical_card.vibration_button.isHidden()
        physical_card.apply_theme("light")
        assert "#ffffff" in physical_card.styleSheet()
        physical_card.view_timer.stop()
        physical_card.deleteLater()

        page = page_module.ControllersPage(None, vigem_available=False)
        page.apply_theme("dark")
        assert "#172b46" in page.cards_container.styleSheet()
        assert "#101a2b" not in page.cards_container.styleSheet()
        page.apply_theme("light")
        assert "#eaf1fb" in page.cards_container.styleSheet()
        page.refresh_timer.stop()
        page.deleteLater()

        _flush_deferred_deletes(qapp)


def test_raw_hid_terminal_uses_light_palette(qapp):
    terminal = RawHidTerminalDialog()
    terminal.apply_theme("light")
    assert "#f3f6fc" in terminal.styleSheet()
    assert "#ffffff" in terminal.styleSheet()
    terminal._metrics_timer.stop()
    terminal.deleteLater()
    _flush_deferred_deletes(qapp)


def test_hotkey_dialogs_support_light_theme(qapp):
    from types import SimpleNamespace

    with patch.dict(sys.modules, _native_input_stubs()):
        hotkey_module = importlib.import_module("ui.pages.hotkey")
        instance = SimpleNamespace(is_monitoring=False, _last_monitor=None)

        capture = hotkey_module.PressTwoButtonsAtTheSameTime(instance)
        capture.apply_theme("light")
        assert "#f3f6fc" in capture.styleSheet()
        assert "#e6edf7" in capture.lbl_a.styleSheet()
        capture.timer.stop()
        capture.deleteLater()

        instance.is_monitoring = False
        manager = SimpleNamespace(list_hotkeys=lambda: [])
        dialog = hotkey_module.HotkeyDialog(instance, "DualSense", manager)
        dialog.apply_theme("light")
        assert "#f2f6fc" in dialog.styleSheet()
        assert "#ffffff" in dialog.hotkey_list.styleSheet() or "#ffffff" in dialog.styleSheet()
        dialog.deleteLater()
        _flush_deferred_deletes(qapp)


def test_new_controller_mapping_starts_emulation_immediately(qapp):
    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.controller_emulation")
        calls = []

        class _FakePage:
            def __init__(self):
                self.emu_list = QListWidget()

            def _on_emulate_requested(self, hid, emu, widget):
                calls.append((hid, emu, widget.is_running()))

            def _on_delete_requested(self, *_args):
                pass

            def _on_lightbar_requested(self, *_args):
                pass

        page = _FakePage()
        assert module.ControllerEmulation.add_emulated_mapping(
            page,
            "DualSense",
            "Emulate Xbox",
            {"path": "test-hid-path"},
        )
        item = page.emu_list.item(0)
        widget = page.emu_list.itemWidget(item)
        assert widget.is_running()
        assert widget.btn_emulate.text() == "Stop"
        assert not widget.device_icon.pixmap().isNull()
        assert calls == [("DualSense", "Emulate Xbox", True)]

        widget.btn_emulate.click()
        assert not widget.is_running()
        assert widget.btn_emulate.text() == "Emulate"
        assert calls[-1] == ("DualSense", "Emulate Xbox", False)



def test_add_controller_succeeds_with_remote_companion_row_present(qapp):
    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.controller_emulation")
        calls = []

        class _FakePage:
            def __init__(self):
                self.emu_list = QListWidget()

            def _on_emulate_requested(self, hid, emu, widget):
                calls.append((hid, emu, widget.is_running()))

            def _on_delete_requested(self, *_args):
                pass

            def _on_lightbar_requested(self, *_args):
                pass

        page = _FakePage()
        remote_item = QListWidgetItem()
        remote_item.setData(
            Qt.ItemDataRole.UserRole,
            {"source": "remote", "session_id": "paired-phone"},
        )
        page.emu_list.addItem(remote_item)

        assert module.ControllerEmulation.add_emulated_mapping(
            page,
            "DualSense",
            "Emulate Xbox",
            {"path": "physical-hid-path"},
        )

        assert page.emu_list.count() == 2
        assert page.emu_list.item(0) is remote_item
        physical_item = page.emu_list.item(1)
        physical_data = physical_item.data(Qt.ItemDataRole.UserRole)
        assert physical_data[1:] == ("DualSense", "Emulate Xbox")
        assert calls == [("DualSense", "Emulate Xbox", True)]

        page.emu_list.deleteLater()
        _flush_deferred_deletes(qapp)



def test_mapper_publishes_battery_while_virtual_emulation_is_stopped():
    from types import SimpleNamespace

    from core.mapper import Mapper

    class _Signal:
        def __init__(self):
            self.events = []

        def emit(self, *args):
            self.events.append(args)

    mapper = Mapper.__new__(Mapper)
    mapper.wiimote_parser = None
    mapper._connected = False
    mapper.emulator = None
    mapper.controller_type = "Generic"
    mapper.controller = SimpleNamespace(
        device_path="idle-hid-device",
        transport="USB",
    )
    mapper.controller_config = {
        "battery_status": {"percent": {"byte": 5}}
    }
    mapper._last_battery = None
    mapper._battery_state = None
    mapper.lightbar_output = None
    mapper.controllers_page = SimpleNamespace(battery_updated=_Signal())
    mapper._battery_report_index = lambda configured, report=None: configured

    report = bytes([0, 0, 0, 0, 0, 0x22, 0, 0, 0, 0])
    mapper.handle_hid_data(report)

    assert mapper.controllers_page.battery_updated.events == [
        ("idle-hid-device", 20, True)
    ]


def test_mapper_publishes_wii_remote_battery_while_emulation_is_stopped():
    from types import SimpleNamespace

    from core.mapper import Mapper

    class _Signal:
        def __init__(self):
            self.events = []

        def emit(self, *args):
            self.events.append(args)

    class _Parser:
        def handle_report(self, _data):
            return SimpleNamespace(battery_percent=72), []

    mapper = Mapper.__new__(Mapper)
    mapper.wiimote_parser = _Parser()
    mapper._connected = False
    mapper.emulator = None
    mapper.controller = SimpleNamespace(
        device_path="idle-wiimote",
        queue_output_report=lambda _packet: None,
    )
    mapper._last_battery = None
    mapper.controllers_page = SimpleNamespace(battery_updated=_Signal())

    mapper.handle_hid_data(b"status")

    assert mapper.controllers_page.battery_updated.events == [
        ("idle-wiimote", 72, False)
    ]


def test_remote_companion_row_uses_a_handheld_icon_for_ps_vita(qapp):
    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.controller_emulation")
        vita = module.RemoteDeviceRow({
            "session_id": "vita-session",
            "name": "PlayStation Vita",
            "platform": "PlayStation Vita",
        })
        phone = module.RemoteDeviceRow({
            "session_id": "phone-session",
            "name": "Android phone",
            "platform": "Android",
        })

        assert vita._is_vita is True
        assert phone._is_vita is False
        assert not vita.device_icon.pixmap().isNull()
        assert not phone.device_icon.pixmap().isNull()

        vita.deleteLater()
        phone.deleteLater()
        _flush_deferred_deletes(qapp)


def test_custom_hotkey_commands_hide_console_windows(monkeypatch):
    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("core.utils.hotkey_commander")
        completed = types.SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch.object(module.subprocess, "run", return_value=completed) as run:
            commander = module.HotkeyCommander(
                media_functions={},
                custom_commands={"diagnostic": "echo ready"},
            )
            ok, _message = commander.do("diagnostic", is_custom_command=True)

        assert ok is True
        assert run.call_args.kwargs["creationflags"] == getattr(
            module.subprocess, "CREATE_NO_WINDOW", 0
        )


def test_controller_emulation_restores_cached_battery_when_page_is_shown(qapp):
    from types import SimpleNamespace

    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.controller_emulation")
        device = {"vendor_id": 0x054C, "product_id": 0x0CE6}
        widget = module.EmuListItemWidget("DualSense", "Emulate Xbox", device)
        widget.set_battery(None)

        page = SimpleNamespace(
            controllers_page=SimpleNamespace(
                battery_states={"dual-sense-path": (72, True)}
            ),
            _mapping_records={
                1: {
                    "path": "dual-sense-path",
                    "widget": widget,
                    "waiting": False,
                    "last_device": device,
                }
            },
            mappers={},
            _battery_monitors={},
            _controller_type=lambda _device: "Dualsense",
        )

        module.ControllerEmulation._restore_battery_indicators(page)

        assert widget._battery == (72, True)
        assert "72%" in widget.lbl_battery.text()

        widget.deleteLater()
        _flush_deferred_deletes(qapp)


def test_controller_connection_refresh_does_not_erase_valid_battery(qapp):
    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.controller_emulation")
        widget = module.EmuListItemWidget(
            "DualSense",
            "Emulate Xbox",
            {"vendor_id": 0x054C, "product_id": 0x0CE6},
        )
        widget.set_battery(64, True)

        widget.set_connection_state(False)

        assert widget._battery == (64, True)
        assert "64%" in widget.lbl_battery.text()

        widget.deleteLater()
        _flush_deferred_deletes(qapp)


def test_hotkey_empty_states_are_larger_and_lists_do_not_take_focus(qapp):
    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.hotkey")

        class _FakeHotkey:
            def list_hotkeys(self):
                return []

        page = module.HotkeyPage(_FakeHotkey())
        assert page.controller_combo.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert page.controller_combo.view().focusPolicy() == Qt.FocusPolicy.NoFocus
        assert page.summary_list.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert page.empty_label.wordWrap()
        assert page.empty_label.maximumWidth() >= 300
        assert page.empty_label.sizePolicy().horizontalPolicy().name == "Expanding"
        assert page.empty_label.minimumHeight() >= 100
        assert page.summary_empty.wordWrap()
        assert page.summary_empty.maximumWidth() >= 400
        assert page.summary_empty.sizePolicy().horizontalPolicy().name == "Expanding"
        assert page.summary_empty.minimumHeight() >= 100

        page.refresh_timer.stop()
        page.deleteLater()
        _flush_deferred_deletes(qapp)


def test_hotkey_library_keeps_empty_state_in_list_area_and_updates_count(qapp):
    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.hotkey")

        class _FakeHotkey:
            mappings = {}

            def list_hotkeys(self):
                return self.mappings

        manager = _FakeHotkey()
        page = module.HotkeyPage(manager)
        assert page.summary_area.currentWidget() is page.summary_empty
        assert "0 shortcuts" in page.mapping_count_label.text()

        manager.mappings = {
            "10000000000000": {
                "function": "volume up",
                "pressed": ["a"],
            }
        }
        page._refresh_summary(force=True)

        assert page.summary_area.currentWidget() is page.summary_list
        assert page.summary_list.count() == 1
        assert "1 shortcuts" in page.mapping_count_label.text()

        page.refresh_timer.stop()
        page.deleteLater()
        _flush_deferred_deletes(qapp)


def test_hotkey_library_inline_remove_button_clears_assignment(qapp):
    from PySide6.QtWidgets import QPushButton

    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.hotkey")

        class _FakeHotkey:
            mappings = {
                "10000000000000": {
                    "function": "volume up",
                    "pressed": ["a"],
                }
            }

            def list_hotkeys(self):
                return self.mappings

            def clear_hotkey(self, pattern):
                self.mappings.pop(pattern, None)
                return True, "removed"

        manager = _FakeHotkey()
        page = module.HotkeyPage(manager)
        row = page.summary_list.itemWidget(page.summary_list.item(0))
        remove_button = row.findChild(QPushButton, "hotkeyInlineRemoveButton")

        assert remove_button is not None
        remove_button.click()

        assert manager.mappings == {}
        assert page.summary_area.currentWidget() is page.summary_empty
        assert "0 shortcuts" in page.mapping_count_label.text()

        page.refresh_timer.stop()
        page.deleteLater()
        _flush_deferred_deletes(qapp)


def test_page_focus_policy_disables_focus_without_disabling_mouse_controls(qapp):
    from PySide6.QtWidgets import QPushButton

    with patch.dict(sys.modules, _native_input_stubs()):
        container = QWidget()
        button = QPushButton("Add Controller", container)
        clicked = []
        button.clicked.connect(lambda: clicked.append(True))
        module = importlib.import_module("ui.pages.controller_emulation")

        module.ControllerEmulation._disable_widget_focus(container)

        assert container.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert button.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert button.isEnabled()
        button.click()
        assert clicked == [True]

        container.deleteLater()
        _flush_deferred_deletes(qapp)


def test_notification_service_rejects_routine_status_messages(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    service = WindowsNotificationService()
    for title in (
        "Charging started",
        "Touchpad settings saved",
        "Controller layout saved",
        "Controller emulation started",
        "Controller emulation stopped",
        "Web Companion is ready",
        "Mobile companion connected",
        "VPadConnect is still running",
    ):
        assert not service.notify(title, "Routine status update.", "info")
    assert service._worker is None
    service.shutdown()


def test_low_battery_notification_uses_twenty_percent_threshold_and_hysteresis(qapp):
    from types import SimpleNamespace

    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.controller_emulation")
        page = module.ControllerEmulation.__new__(module.ControllerEmulation)
        QWidget.__init__(page)
        notifications = []
        record = {
            "waiting": False,
            "last_device": {"vendor_id": 0x054C, "product_id": 0x0CE6},
            "widget": SimpleNamespace(set_battery=lambda *_args: None),
            "hid_choice": "DualSense",
            "battery_state": None,
            "low_battery_notified": False,
        }
        page._path_records = {"battery-device": 1}
        page._mapping_records = {1: record}
        page._controller_type = lambda _device: "Dualsense"
        page.notification_requested.connect(
            lambda *payload: notifications.append(payload)
        )

        page._on_battery_updated("battery-device", 21, False)
        assert notifications == []
        page._on_battery_updated("battery-device", 20, False)
        assert len(notifications) == 1
        assert notifications[0][0] == "Low controller battery"
        assert "20% battery remaining" in notifications[0][1]
        page._on_battery_updated("battery-device", 15, False)
        assert len(notifications) == 1

        # Charging clears the active warning; it does not create its own toast.
        page._on_battery_updated("battery-device", 15, True)
        assert len(notifications) == 1
        assert record["low_battery_notified"] is False

        # Re-arm only after recovering to at least 25%.
        page._on_battery_updated("battery-device", 24, False)
        assert record["low_battery_notified"] is False
        page._on_battery_updated("battery-device", 25, False)
        page._on_battery_updated("battery-device", 19, False)
        assert len(notifications) == 2

        page.deleteLater()
        _flush_deferred_deletes(qapp)


def test_wii_remote_low_battery_is_reported(qapp):
    from types import SimpleNamespace

    with patch.dict(sys.modules, _native_input_stubs()):
        module = importlib.import_module("ui.pages.controller_emulation")
        page = module.ControllerEmulation.__new__(module.ControllerEmulation)
        QWidget.__init__(page)
        record = {
            "waiting": False,
            "last_device": {"product_string": "Nintendo Wii Remote"},
            "widget": SimpleNamespace(set_battery=lambda *_args: None),
            "hid_choice": "Wii Remote",
            "battery_state": None,
            "low_battery_notified": False,
        }
        notifications = []
        page._path_records = {"wii-battery": 1}
        page._mapping_records = {1: record}
        page._controller_type = lambda _device: "WiiRemote"
        page.notification_requested.connect(
            lambda *payload: notifications.append(payload)
        )

        page._on_battery_updated("wii-battery", 18, False)
        assert len(notifications) == 1
        assert notifications[0][0] == "Low controller battery"
        # This test constructs a partial QWidget solely to exercise battery events;
        # it does not initialize the controller-emulation shutdown timers.
        page.deleteLater()
        _flush_deferred_deletes(qapp)



def test_mobile_notification_with_empty_body_uses_a_visible_fallback(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    delivered = threading.Event()

    class FakeXmlDocument:
        def load_xml(self, value):
            self.xml = value

    class FakeToastNotification:
        def __init__(self, document):
            self.document = document

    class FakeNotifier:
        def __init__(self):
            self.notifications = []

        def show(self, notification):
            self.notifications.append(notification)
            delivered.set()

    service = WindowsNotificationService()
    notifier = FakeNotifier()
    service._load_backend = lambda: (FakeXmlDocument, FakeToastNotification, notifier)

    assert service.notify_mobile_notification("New message", "")
    assert delivered.wait(2.0)
    service.shutdown()

    assert len(notifier.notifications) == 1
    xml = notifier.notifications[0].document.xml
    assert "New message" in xml
    assert "New notification" in xml
