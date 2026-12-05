"""Native Windows Notification Center notifications for VPadConnect."""

from __future__ import annotations

import logging
import queue
import sys
import threading
from xml.sax.saxutils import escape

from core.windows_app_identity import APP_USER_MODEL_ID

logger = logging.getLogger("vpadconnect.windows_notifications")


class WindowsNotificationService:
    """Send native Windows 10/11 notifications without app-owned toast widgets."""

    APP_USER_MODEL_ID = APP_USER_MODEL_ID

    _FALLBACK_TITLES = {
        "warning": "Attention required",
        "success": "VPadConnect",
        "battery": "Low controller battery",
        "charging": "Charging started",
        "error": "Something went wrong",
        "info": "VPadConnect",
    }
    _FALLBACK_MESSAGES = {
        "controller disconnected": "The controller connection was lost. Reconnect it to continue.",
        "controller reconnected": "The controller is connected again and ready to use.",
        "low controller battery": "A connected controller has reached a critically low battery level.",
        "charging started": "A connected controller is now charging.",
        "touchpad settings saved": "The touchpad settings have been saved.",
        "controller layout saved": "The controller input layout has been saved.",
        "layout saved to settings": "The controller layout was saved to application settings.",
        "controller emulation started": "The physical controller is now mapped to a virtual Xbox controller.",
        "controller emulation stopped": "The virtual Xbox controller has been disconnected.",
        "controller mapping removed": "The controller mapping has been removed from VPadConnect.",
        "controller emulation unavailable": "Could not start emulation. Check the controller connection and ViGEmBus driver.",
        "web companion is ready": "The secure Web Companion server is running and ready for connections.",
        "web companion stopped": "The Web Companion server has stopped accepting connections.",
        "web companion could not start": "The Web Companion server could not be started. Check the port and network settings.",
        "mobile companion connected": "A paired mobile companion is connected and ready to use.",
        "mobile companion disconnected": "A paired mobile companion has disconnected.",
        "controller emulation started": "The physical controller is now mapped to a virtual Xbox controller.",
        "controller emulation stopped": "The virtual Xbox controller has been disconnected.",
        "controller mapping removed": "The controller mapping has been removed from VPadConnect.",
        "controller emulation unavailable": "Could not start emulation. Check the controller connection and ViGEmBus driver.",
        "web companion is ready": "The secure Web Companion server is running and ready for connections.",
        "web companion stopped": "The Web Companion server has stopped accepting connections.",
        "web companion could not start": "The Web Companion server could not be started. Check the port and network settings.",
        "mobile companion connected": "A paired mobile companion is connected and ready to use.",
        "mobile companion disconnected": "A paired mobile companion has disconnected.",
    }
    _GENERIC_FALLBACK_MESSAGE = "VPadConnect reported a status update."

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple[str, str, str] | None] = queue.Queue()
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._closing = False
        self._initialization_failed = False

    @staticmethod
    def _clean_text(value: str | None) -> str:
        """Remove XML-invalid and invisible characters from notification text."""
        visible: list[str] = []
        for character in str(value or ""):
            codepoint = ord(character)
            if character in ("\t", "\n", "\r") or (
                0x20 <= codepoint <= 0xD7FF
                or 0xE000 <= codepoint <= 0xFFFD
                or 0x10000 <= codepoint <= 0x10FFFF
            ):
                if character not in ("\u200b", "\ufeff"):
                    visible.append(character)
        return " ".join("".join(visible).split())

    @classmethod
    def normalize_payload(
        cls, title: str | None, message: str | None, kind: str | None = "success"
    ) -> tuple[str, str, str] | None:
        """Return clean, non-empty title/body text for a native notification."""
        clean_title = cls._clean_text(title)
        clean_message = cls._clean_text(message)
        clean_kind = cls._clean_text(kind).lower() or "success"
        if not clean_title and not clean_message:
            return None
        if not clean_title:
            clean_title = cls._FALLBACK_TITLES.get(clean_kind, "VPadConnect")
        if not clean_message:
            clean_message = cls._FALLBACK_MESSAGES.get(
                clean_title.casefold(), cls._GENERIC_FALLBACK_MESSAGE
            )
        return clean_title, clean_message, clean_kind

    @staticmethod
    def build_toast_xml(title: str, message: str) -> str:
        """Build a ToastGeneric XML document with properly escaped user text."""
        return (
            "<toast><visual><binding template=\"ToastGeneric\">"
            f"<text>{escape(title)}</text><text>{escape(message)}</text>"
            "</binding></visual></toast>"
        )

    @staticmethod
    def _load_backend():
        """Load WinRT on the notification worker and bind it to the installed app."""
        from winrt.windows.data.xml.dom import XmlDocument
        from winrt.windows.ui.notifications import ToastNotification, ToastNotificationManager

        notifier = ToastNotificationManager.create_toast_notifier(
            WindowsNotificationService.APP_USER_MODEL_ID
        )
        return XmlDocument, ToastNotification, notifier

    @staticmethod
    def _send_toast(notifier, xml_document_type, toast_notification_type, payload):
        title, message, _kind = payload
        document = xml_document_type()
        document.load_xml(WindowsNotificationService.build_toast_xml(title, message))
        notifier.show(toast_notification_type(document))

    def notify(self, title: str | None, message: str | None, kind: str = "success") -> bool:
        """Queue a Windows notification. No in-app or tray-balloon fallback is used."""
        payload = self.normalize_payload(title, message, kind)
        if payload is None or not sys.platform.startswith("win"):
            return False
        with self._lock:
            if self._closing or self._initialization_failed:
                return False
            self._queue.put(payload)
            if self._worker is None:
                self._worker = threading.Thread(
                    target=self._run,
                    name="VPadConnect-WindowsNotifications",
                    daemon=True,
                )
                self._worker.start()
        return True

    def _run(self) -> None:
        try:
            xml_document_type, toast_notification_type, notifier = self._load_backend()
        except Exception:
            with self._lock:
                self._initialization_failed = True
            logger.exception(
                "Native Windows notifications could not be initialized. "
                "Check the installed VPadConnect Start Menu shortcut's AppUserModelID "
                "and Windows notification settings."
            )
            return
        while True:
            payload = self._queue.get()
            try:
                if payload is None:
                    return
                try:
                    self._send_toast(notifier, xml_document_type, toast_notification_type, payload)
                except Exception:
                    logger.exception("Windows Notification Center rejected a VPadConnect notification")
            finally:
                self._queue.task_done()

    def shutdown(self) -> None:
        """Stop the worker after queued notifications have been submitted."""
        with self._lock:
            if self._closing:
                return
            self._closing = True
            worker = self._worker
            if worker is not None and worker.is_alive():
                self._queue.put(None)
        if worker is not None and worker.is_alive():
            worker.join(timeout=2.0)
