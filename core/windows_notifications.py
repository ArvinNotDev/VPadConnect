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
    _ALLOWED_TITLES = frozenset({
        "controller disconnected",
        "controller reconnected",
        "low controller battery",
    })
    _FALLBACK_MESSAGES = {
        "controller disconnected": "The controller connection was lost. Reconnect it to continue.",
        "controller reconnected": "The controller is connected again and ready to use.",
        "low controller battery": "A connected controller has reached a low battery level. Connect it to a charger.",
    }
    _GENERIC_FALLBACK_MESSAGE = "VPadConnect reported a status update."

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple | None] = queue.Queue()
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._closing = False
        self._initialization_failed = False
        self._activation_handler = None
        self._toast_handlers = []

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
        toast = toast_notification_type(document)
        notifier.show(toast)

    def set_activation_handler(self, handler) -> None:
        self._activation_handler = handler

    @staticmethod
    def build_transfer_toast_xml(title: str, message: str, request_id: str) -> str:
        request_id = escape(request_id)
        return (
            f'<toast launch="transfer:{request_id}"><visual><binding template="ToastGeneric">'
            f'<text>{escape(title)}</text><text>{escape(message)}</text>'
            '</binding></visual><actions>'
            f'<action content="Accept" arguments="transfer:{request_id}:accept" activationType="foreground" />'
            f'<action content="Decline" arguments="transfer:{request_id}:decline" activationType="foreground" />'
            '</actions></toast>'
        )

    def _send_transfer_toast(self, notifier, xml_document_type, toast_notification_type, payload):
        title, message, _kind, request_id = payload
        document = xml_document_type()
        document.load_xml(self.build_transfer_toast_xml(title, message, request_id))
        toast = toast_notification_type(document)
        if self._activation_handler is not None:
            callback = lambda _sender, args: self._activation_handler(
                str(getattr(args, "arguments", ""))
            )
            try:
                toast.add_activated(callback)
                self._toast_handlers.append((toast, callback))
            except Exception:
                logger.exception("Could not attach a handler to the file request notification")
        notifier.show(toast)

    def notify(self, title: str | None, message: str | None, kind: str = "success") -> bool:
        """Queue a Windows notification. No in-app or tray-balloon fallback is used."""
        payload = self.normalize_payload(title, message, kind)
        if (
            payload is None
            or payload[0].casefold() not in self._ALLOWED_TITLES
            or not sys.platform.startswith("win")
        ):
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

    def notify_mobile_notification(self, title: str, message: str) -> bool:
        """Queue a notification received from an explicitly trusted mobile companion."""
        clean_title = self._clean_text(title)[:100] or "Phone notification"
        clean_message = self._clean_text(message)[:500] or "New notification"
        if not sys.platform.startswith("win"):
            return False
        payload = (clean_title, clean_message, "info")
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

    def notify_transfer_request(self, request_id: str, title: str, message: str) -> bool:
        """Queue a native file request notification with Accept and Decline actions."""
        if not sys.platform.startswith("win") or not request_id:
            return False
        payload = (self._clean_text(title)[:100], self._clean_text(message)[:500], "info", request_id)
        with self._lock:
            if self._closing or self._initialization_failed:
                return False
            self._queue.put(payload)
            if self._worker is None:
                self._worker = threading.Thread(target=self._run, name="VPadConnect-WindowsNotifications", daemon=True)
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
                    if len(payload) == 4:
                        self._send_transfer_toast(notifier, xml_document_type, toast_notification_type, payload)
                    else:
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
