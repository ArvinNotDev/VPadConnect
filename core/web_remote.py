"""HTTPS browser companion: multiple independent virtual gamepads plus permission-gated PC actions."""
from __future__ import annotations

import ipaddress
import hashlib
import hmac
import json
import os
import logging
import platform
import queue
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from flask import Flask, jsonify, render_template, request, send_file
from simple_websocket import ConnectionClosed, Server as WebSocketServer
from werkzeug.serving import make_server

from core.remote_actions import (
    DEFAULT_REMOTE_PERMISSIONS,
    RemoteActionSession,
    load_device_remote_permissions,
    save_device_remote_permissions,
)
from core.remote_protocol import (
    MAX_FRAME_BYTES, MAX_REMOTE_TEXT_CHARS, PROTOCOL_CAPABILITIES,
    PROTOCOL_VERSION, SUPPORTED_PROTOCOL_VERSIONS,
)
from core.remote_security import create_web_server_ssl_context
from core.controller_layouts import (
    ControllerLayoutError, load_controller_layouts, save_controller_layout,
    validate_controller_layout,
)
from core.utils.paths import data_path
from core.vigem import is_vigem_installed

BUTTON_KEYS = {"A", "B", "X", "Y", "LB", "RB", "BACK", "START", "GUIDE", "L3", "R3",
               "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"}
ANALOG_KEYS = {"L2", "R2"}
JOYSTICK_KEYS = {"left_x", "left_y", "right_x", "right_y"}
MOUSE_BUTTON_KEYS = {"left", "right", "middle"}
SESSION_IDLE_SECONDS = 300.0
STREAM_RECONNECT_GRACE_SECONDS = 90.0
STREAM_NORMAL_CLOSE_GRACE_SECONDS = 20.0
PAIRING_LIFETIME_SECONDS = 300.0
MAX_WEB_SESSIONS = 8
DISCOVERY_PORT = 8766
DISCOVERY_SERVICE = "vpadconnect-discovery-v1"
MAX_FILE_TRANSFER_BYTES = 100 * 1024 * 1024
MAX_SYNC_CLIPBOARD_CHARS = 4096


def _read_or_create_pc_id() -> str:
    path = data_path("remote_security", "device_id")
    try:
        value = path.read_text(encoding="ascii").strip().lower()
        if len(value) == 32 and all(char in "0123456789abcdef" for char in value):
            return value
    except OSError:
        pass
    value = uuid.uuid4().hex
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(value, encoding="ascii")
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return value


def _stream_reconnect_grace(session: dict[str, Any]) -> float:
    """Short cleanup window for a deliberate close; longer for transport loss."""
    try:
        close_reason = int(session.get("stream_close_reason"))
    except (TypeError, ValueError):
        close_reason = None
    if close_reason in (1000, 1001):
        return STREAM_NORMAL_CLOSE_GRACE_SECONDS
    return STREAM_RECONNECT_GRACE_SECONDS


def _bounded_map(value: Any, allowed: set[str], low: int, high: int, *, booleans: bool = False) -> dict[str, int] | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, int] = {}
    for key, item in value.items():
        if key not in allowed:
            return None
        if booleans and isinstance(item, bool):
            result[key] = int(item)
        elif type(item) is int and low <= item <= high:
            result[key] = item
        else:
            return None
    return result


def validate_web_controller_state(candidate: Any) -> dict[str, Any] | None:
    """Bound browser input before it reaches the Windows mapper."""
    if not isinstance(candidate, dict) or set(candidate) - {"mode", "buttons", "analog", "joystick", "mouse"}:
        return None
    mode = candidate.get("mode", "gamepad")
    if mode not in ("gamepad", "mouse", "combined"):
        return None
    buttons = _bounded_map(candidate.get("buttons", {}), BUTTON_KEYS, 0, 1, booleans=True)
    analog = _bounded_map(candidate.get("analog", {}), ANALOG_KEYS, 0, 255)
    joystick = _bounded_map(candidate.get("joystick", {}), JOYSTICK_KEYS, 0, 255)
    mouse_raw = candidate.get("mouse", {})
    if buttons is None or analog is None or joystick is None or not isinstance(mouse_raw, dict):
        return None
    if set(mouse_raw) - ({"dx", "dy", "scroll"} | MOUSE_BUTTON_KEYS):
        return None
    mouse = {"dx": 0, "dy": 0, "scroll": 0, "left": 0, "right": 0, "middle": 0}
    for key in ("dx", "dy"):
        value = mouse_raw.get(key, 0)
        if type(value) is not int or abs(value) > 2048:
            return None
        mouse[key] = value
    scroll = mouse_raw.get("scroll", 0)
    if type(scroll) is not int or not -20 <= scroll <= 20:
        return None
    mouse["scroll"] = scroll
    for key in MOUSE_BUTTON_KEYS:
        value = mouse_raw.get(key, 0)
        if isinstance(value, bool):
            mouse[key] = int(value)
        elif type(value) is int and value in (0, 1):
            mouse[key] = value
        else:
            return None
    full_buttons = {key: 0 for key in BUTTON_KEYS}
    full_buttons.update(buttons)
    full_analog = {key: 0 for key in ANALOG_KEYS}
    full_analog.update(analog)
    full_sticks = {key: 128 for key in JOYSTICK_KEYS}
    full_sticks.update(joystick)
    return {"mode": mode, "buttons": full_buttons, "analog": full_analog,
            "joystick": full_sticks, "mouse": mouse}


def _ensure_windows_firewall_rule(port: int, *, allow_prompt: bool = False) -> None:
    """Request a narrowly scoped private-network rule when Windows Firewall lacks one."""
    if os.name != "nt":
        return
    rule_name = "VPadConnect Web Companion"
    # Hide the console host, not the UAC prompt. The PowerShell launch below
    # also hides its elevated netsh child independently of this flag.
    no_console = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        check = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={rule_name}"],
            capture_output=True, text=True, timeout=5, check=False,
            creationflags=no_console,
        )
        details = (check.stdout + check.stderr).lower()
        if rule_name.lower() in details and "no rules match" not in details:
            return
        if not allow_prompt:
            return
        rule_args = (
            "advfirewall firewall add rule "
            f'name="{rule_name}" dir=in action=allow protocol=TCP '
            f"localport={port} profile=private enable=yes"
        )
        if hasattr(__import__("ctypes").windll.shell32, "IsUserAnAdmin") and __import__("ctypes").windll.shell32.IsUserAnAdmin():
            subprocess.run(
                ["netsh", "advfirewall", "firewall", "add", "rule",
                 f"name={rule_name}", "dir=in", "action=allow", "protocol=TCP",
                 f"localport={port}", "profile=private", "enable=yes"],
                capture_output=True, text=True, timeout=10, check=False,
                creationflags=no_console,
            )
        else:
            # Windows displays the standard UAC prompt; no elevation is requested without consent.
            command = (
                "Start-Process -FilePath 'netsh.exe' "
                f"-ArgumentList 'advfirewall firewall add rule name=\"{rule_name}\" "
                f"dir=in action=allow protocol=TCP localport={port} profile=private enable=yes' "
                "-Verb RunAs -WindowStyle Hidden -Wait"
            )
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", command],
                capture_output=True, text=True, timeout=60, check=False,
                creationflags=no_console,
            )
    except (OSError, subprocess.SubprocessError, AttributeError):
        # The listener can still be used locally if the optional firewall change is unavailable.
        return


def get_lan_ip() -> str:
    """Resolve the preferred LAN IPv4 address without sending application data."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stream:
            stream.connect(("192.0.2.1", 80))
            address = stream.getsockname()[0]
            ipaddress.ip_address(address)
            return address
    except (OSError, ValueError):
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                address = info[4][0]
                if not address.startswith("127."):
                    return address
        except OSError:
            pass
    return "127.0.0.1"


class WebRemoteServer:
    """Embedded threaded HTTPS server; each paired browser gets its own XInput device."""

    def __init__(
        self, settings, controllers_page, hotkey_page,
        mapper_added: Callable[[Any], None] | None = None,
        session_added: Callable[[dict[str, Any]], None] | None = None,
        session_removed: Callable[[dict[str, Any]], None] | None = None,
        *, host: str = "0.0.0.0", port: int = 8765,
    ):
        self.settings = settings
        self.controllers_page = controllers_page
        self.hotkey_page = hotkey_page
        self.mapper_added = mapper_added
        self.session_added = session_added
        self.session_removed = session_removed
        self.host = host
        self.port = int(port)
        self.device_id = _read_or_create_pc_id()
        self.device_name = platform.node().strip()[:64] or "VPadConnect PC"
        self._trusted_devices_path = data_path("remote_security", "paired_devices.json")
        self.fingerprint = ""
        self._advertised_host = ""
        self.pairing_code = ""
        self.pairing_deadline = 0.0
        self._lock = threading.RLock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self._pending_pairs = 0
        self._pair_failures: dict[str, list[float]] = {}
        self._monitor_consumers: set[str] = set()
        self._monitor_thread: threading.Thread | None = None
        self._monitor_sequence = 0
        self._monitor_snapshot: dict[str, Any] | None = None
        self._clipboard_consumers: set[str] = set()
        self._clipboard_thread: threading.Thread | None = None
        self._clipboard_digest: str | None = None
        self._mobile_notification_service = None
        self._server = None
        self._thread: threading.Thread | None = None
        self._watchdog: threading.Thread | None = None
        self._discovery_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        root = Path(__file__).resolve().parent.parent / "ui" / "web"
        self.app = Flask("vpadconnect_web_remote", template_folder=str(root / "templates"),
                         static_folder=str(root / "static"), static_url_path="/static")
        self.app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_TRANSFER_BYTES + 16 * 1024
        self._register_routes()

    def _trusted_devices(self) -> dict[str, dict[str, str]]:
        """Read persistent resume-token hashes without exposing credentials."""
        try:
            raw = json.loads(self._trusted_devices_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {}
        devices = raw.get("devices") if isinstance(raw, dict) else None
        if not isinstance(devices, dict):
            return {}
        valid: dict[str, dict[str, str]] = {}
        for key, value in devices.items():
            if (isinstance(key, str) and len(key) == 32
                    and all(char in "0123456789abcdef" for char in key.lower())
                    and isinstance(value, dict)
                    and isinstance(value.get("token_hash"), str)
                    and len(value["token_hash"]) == 64
                    and isinstance(value.get("name"), str)):
                valid[key.lower()] = {
                    "token_hash": value["token_hash"].lower(),
                    "name": value["name"][:64],
                }
        return valid

    def _write_trusted_devices(self, devices: dict[str, dict[str, str]]) -> None:
        self._trusted_devices_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"version": 1, "devices": devices}, ensure_ascii=False, indent=2)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self._trusted_devices_path.parent,
                prefix=self._trusted_devices_path.name + ".", suffix=".tmp", delete=False,
            ) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._trusted_devices_path)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def _save_trusted_device(self, device_id: str, resume_token: str, name: str) -> None:
        with self._lock:
            devices = self._trusted_devices()
            devices[device_id] = {
                "token_hash": hashlib.sha256(resume_token.encode("utf-8")).hexdigest(),
                "name": name[:64],
            }
            self._write_trusted_devices(devices)

    def _forget_trusted_device(self, device_id: str) -> bool:
        with self._lock:
            devices = self._trusted_devices()
            if device_id not in devices:
                return False
            del devices[device_id]
            self._write_trusted_devices(devices)
        with self._lock:
            tokens = [token for token, item in self._sessions.items()
                      if item.get("device_id") == device_id]
        for token in tokens:
            self._remove_session_token(token)
        return True

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    @property
    def connected_clients(self) -> list[str]:
        """Return stable, display-safe names for the currently paired browsers."""
        with self._lock:
            return sorted(
                session["name"] for session in self._sessions.values()
                if isinstance(session.get("name"), str)
            )

    def sessions_snapshot(self) -> list[dict[str, Any]]:
        """Return display-safe metadata for currently paired browser sessions."""
        with self._lock:
            return [
                self._session_event_payload(session)
                for session in self._sessions.values()
            ]

    def controller_layouts(self) -> list[dict[str, Any]]:
        return load_controller_layouts()

    def trusted_devices_snapshot(self) -> list[dict[str, Any]]:
        """Return safe trust metadata for the local desktop management UI."""
        with self._lock:
            trusted = self._trusted_devices()
            active = {
                str(session.get("device_id"))
                for session in self._sessions.values()
                if session.get("device_id")
            }
        return [
            {"device_id": device_id, "name": value["name"], "connected": device_id in active}
            for device_id, value in sorted(
                trusted.items(), key=lambda item: (item[1]["name"].casefold(), item[0])
            )
        ]

    def revoke_trusted_device(self, device_id: str) -> bool:
        """Revoke one device from the desktop without needing its mobile token."""
        if (not isinstance(device_id, str) or len(device_id) != 32
                or any(char not in "0123456789abcdef" for char in device_id.lower())):
            return False
        return self._forget_trusted_device(device_id.lower())

    def send_layout_preview(self, session_id: str, layout: dict[str, Any]) -> bool:
        try:
            validated = validate_controller_layout(layout)
        except ControllerLayoutError:
            return False
        with self._lock:
            session = next((item for item in self._sessions.values()
                            if item.get("uuid") == session_id), None)
            if session is None or session.get("closed", False) or session.get("stream_ws") is None:
                return False
            outbound = session.get("outbound")
        if outbound is None:
            return False
        packet = {"type": "layout_preview", "layout": validated}
        try:
            outbound.put_nowait(packet)
        except queue.Full:
            try:
                outbound.get_nowait()
            except queue.Empty:
                pass
            try:
                outbound.put_nowait(packet)
            except queue.Full:
                return False
        return True

    def stop_layout_preview(self, session_id: str) -> bool:
        with self._lock:
            session = next((item for item in self._sessions.values()
                            if item.get("uuid") == session_id), None)
            if session is None or session.get("closed", False):
                return False
            outbound = session.get("outbound")
        if outbound is None:
            return False
        try:
            outbound.put_nowait({"type": "layout_preview_stop"})
        except queue.Full:
            try:
                outbound.get_nowait()
            except queue.Empty:
                pass
            try:
                outbound.put_nowait({"type": "layout_preview_stop"})
            except queue.Full:
                return False
        return True

    def get_layout_preview(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            session = next((item for item in self._sessions.values()
                            if item.get("uuid") == session_id), None)
            value = session.get("layout_preview") if session else None
        try:
            return validate_controller_layout(value) if value is not None else None
        except ControllerLayoutError:
            return None

    @staticmethod
    def _session_event_payload(session: dict[str, Any]) -> dict[str, Any]:
        gamepad_available = bool(session.get("gamepad_available", False))
        capabilities = ["Touch mouse", "Keyboard / PC Remote"]
        if gamepad_available:
            capabilities.insert(0, "Gamepad")
        permissions = session.get("permissions") or {}
        return {
            "session_id": str(session.get("uuid") or ""),
            "device_id": str(session.get("device_id") or ""),
            "name": str(session.get("name") or "Mobile Device"),
            "gamepad_available": gamepad_available,
            "capabilities": capabilities,
            "phone_battery_percent": (
                session.get("phone_battery_percent")
                if isinstance(session.get("phone_status_updated_at"), (int, float))
                and time.monotonic() - session["phone_status_updated_at"] <= 180
                else None
            ),
            "phone_charging": (
                session.get("phone_charging")
                if isinstance(session.get("phone_status_updated_at"), (int, float))
                and time.monotonic() - session["phone_status_updated_at"] <= 180
                else None
            ),
        }

    def get_session_permissions(self, session_id: str) -> dict[str, bool] | None:
        """Return a copy of one connected browser's PC-action permissions."""
        session_id = str(session_id or "")
        with self._lock:
            session = next(
                (item for item in self._sessions.values() if item.get("uuid") == session_id),
                None,
            )
            if session is None or session.get("closed", False):
                return None
            permissions = session.get("permissions") or DEFAULT_REMOTE_PERMISSIONS
            return {
                name: bool(permissions.get(name, default))
                for name, default in DEFAULT_REMOTE_PERMISSIONS.items()
            }

    def reset_session_permissions(self) -> None:
        """Apply factory remote-action permissions to every live session."""
        with self._lock:
            for session in self._sessions.values():
                if not session.get("closed", False):
                    session["permissions"] = dict(DEFAULT_REMOTE_PERMISSIONS)

    def set_session_permissions(
        self, session_id: str, permissions: dict[str, Any]
    ) -> bool:
        """Replace only the selected live session's permission snapshot."""
        if not isinstance(permissions, dict):
            return False
        session_id = str(session_id or "")
        with self._lock:
            token = next(
                (
                    key for key, item in self._sessions.items()
                    if item.get("uuid") == session_id
                ),
                None,
            )
            session = self._sessions.get(token) if token is not None else None
            if session is None or session.get("closed", False):
                return False
            device_id = str(session.get("device_id") or "")
            normalized = dict(DEFAULT_REMOTE_PERMISSIONS)
            for name in normalized:
                value = permissions.get(name)
                if type(value) is bool:
                    normalized[name] = value

        try:
            save_device_remote_permissions(device_id, normalized)
        except (OSError, ValueError):
            self.app.logger.exception("Could not persist remote permissions for %s", device_id)
            return False

        with self._lock:
            # A completed save updates only this live session. A concurrent
            # action already holding its copy finishes normally; the next
            # action sees the replacement without touching the input stream.
            if self._sessions.get(token) is not session or session.get("closed", False):
                return False
            session["permissions"] = normalized
        return True

    def _notify_session_added(self, session: dict[str, Any]) -> None:
        callback = self.session_added
        if callback is None:
            return
        try:
            callback(self._session_event_payload(session))
        except Exception:
            self.app.logger.exception("Could not publish a newly paired mobile session")

    def _notify_session_removed(self, session: dict[str, Any]) -> None:
        callback = self.session_removed
        if callback is None:
            return
        try:
            callback(self._session_event_payload(session))
        except Exception:
            self.app.logger.exception("Could not publish a disconnected mobile session")

    def _remove_session_token(self, token: str) -> bool:
        with self._lock:
            session = self._sessions.pop(token, None)
        if session is None:
            return False
        self._close_session(session)
        self._notify_session_removed(session)
        return True

    def disconnect_session(self, session_id: str) -> bool:
        """Disconnect exactly one paired browser session by its stable session ID."""
        with self._lock:
            token = next(
                (
                    key for key, session in self._sessions.items()
                    if session.get("uuid") == session_id
                ),
                None,
            )
        return self._remove_session_token(token) if token is not None else False

    @property
    def local_url(self) -> str:
        host = self._advertised_host or get_lan_ip()
        return "https://" + host + ":" + str(self.port) + "/"

    def pairing_url(self) -> str:
        # Pairing data is in the URL fragment, so the code is not sent in HTTP requests or logs.
        return self.local_url + "#pair=" + self.pairing_code + "&fp=" + self.fingerprint if self.pairing_code else self.local_url

    def rotate_pairing_code(self) -> str:
        with self._lock:
            self.pairing_code = str(secrets.randbelow(900000) + 100000)
            self.pairing_deadline = time.monotonic() + PAIRING_LIFETIME_SECONDS
            self._pair_failures.clear()
            return self.pairing_code

    @staticmethod
    def _discovery_reply_host(client_address: tuple[str, int], fallback: str) -> str:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
                route.connect(client_address)
                return route.getsockname()[0]
        except OSError:
            return fallback

    def _serve_discovery(self) -> None:
        """Answer small LAN discovery broadcasts; trust is still decided by pinned HTTPS."""
        try:
            listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("0.0.0.0", DISCOVERY_PORT))
            listener.settimeout(0.5)
        except OSError:
            self.app.logger.warning("LAN discovery could not bind UDP port %s", DISCOVERY_PORT)
            return
        with listener:
            while not self._stop_event.is_set():
                try:
                    packet, address = listener.recvfrom(512)
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    request = json.loads(packet.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    continue
                nonce = request.get("nonce") if isinstance(request, dict) else None
                if (not isinstance(request, dict)
                        or request.get("service") != DISCOVERY_SERVICE
                        or not isinstance(nonce, str) or len(nonce) > 64):
                    continue
                response = {
                    "service": DISCOVERY_SERVICE,
                    "nonce": nonce,
                    "pc_id": self.device_id,
                    "name": self.device_name,
                    "host": self._discovery_reply_host(address, self._advertised_host),
                    "port": self.port,
                    "fingerprint": "".join(char for char in self.fingerprint.lower() if char in "0123456789abcdef"),
                }
                try:
                    listener.sendto(json.dumps(response, separators=(",", ":")).encode("utf-8"), address)
                except OSError:
                    continue

    def start(self, port: int | None = None, *, request_firewall_consent: bool = False) -> None:
        if self.running:
            return
        if port is not None:
            if type(port) is not int or not 1024 <= port <= 65535:
                raise ValueError("The HTTPS port must be between 1024 and 65535.")
            self.port = port
        self._advertised_host = get_lan_ip()
        _ensure_windows_firewall_rule(self.port, allow_prompt=request_firewall_consent)
        tls_context, self.fingerprint = create_web_server_ssl_context([self._advertised_host])
        self._stop_event.clear()
        self.rotate_pairing_code()
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        # Bind synchronously so the UI can report errors immediately.
        self._server = make_server(self.host, self.port, self.app, threaded=True, ssl_context=tls_context)
        self._thread = threading.Thread(target=self._server.serve_forever, name="VPadConnectWebHTTPS", daemon=True)
        self._watchdog = threading.Thread(target=self._watch_expired_sessions, name="VPadConnectWebWatchdog", daemon=True)
        self._discovery_thread = threading.Thread(
            target=self._serve_discovery, name="VPadConnectDiscovery", daemon=True
        )
        self._thread.start()
        self._watchdog.start()
        self._discovery_thread.start()

    def stop(self) -> None:
        self._notify_streams_shutdown()
        self._stop_event.set()
        server, thread, watchdog, discovery, monitor = (
            self._server, self._thread, self._watchdog, self._discovery_thread,
            self._monitor_thread,
        )
        self._server = None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
        current = threading.current_thread()
        if thread is not None and thread is not current:
            thread.join(timeout=2)
        if watchdog is not None and watchdog is not current:
            watchdog.join(timeout=1)
        if discovery is not None and discovery is not current:
            discovery.join(timeout=1)
        if monitor is not None and monitor is not current:
            monitor.join(timeout=2)
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
            self._monitor_consumers.clear()
        for session in sessions:
            self._close_session(session)
            self._notify_session_removed(session)
        self.pairing_code = ""
        self.pairing_deadline = 0

    def _notify_streams_shutdown(self) -> None:
        """Tell paired browsers that the desktop app is stopping intentionally."""
        with self._lock:
            streams = []
            seen: set[int] = set()
            for session in self._sessions.values():
                for stream in (session.get("stream_ws"),):
                    if stream is not None and id(stream) not in seen:
                        seen.add(id(stream))
                        streams.append(stream)
        for stream in streams:
            try:
                stream.send(json.dumps({"type": "error", "error": "server_shutdown"}))
            except Exception:
                pass
            try:
                stream.close(reason=1001, message="Desktop application stopped")
            except Exception:
                pass

    def _watch_expired_sessions(self) -> None:
        while not self._stop_event.wait(1):
            now = time.monotonic()
            with self._lock:
                expired = [
                    key for key, item in self._sessions.items()
                    if (
                        now - item["last_seen"] > SESSION_IDLE_SECONDS
                        or (
                            item.get("stream_ws") is None
                            and item.get("stream_disconnected_at") is not None
                            and now - item["stream_disconnected_at"] > _stream_reconnect_grace(item)
                        )
                    )
                ]
                sessions = [self._sessions.pop(key) for key in expired]
            for session in sessions:
                self._close_session(session)
                self._notify_session_removed(session)

    @staticmethod
    def _close_session(session: dict[str, Any]) -> None:
        # Serialize cleanup with any request already using this session's
        # mapper. The closed flag also makes cleanup idempotent when disconnect,
        # expiry, and server shutdown race with one another.
        lock = session.get("lock")
        if lock is None:
            lock = threading.RLock()
            session["lock"] = lock
        with lock:
            if session.get("closed", False):
                return
            session["closed"] = True
            mapper = session.get("mapper")
            if mapper is not None:
                for method_name in ("reset_gamepad", "release_mouse_buttons", "shutdown"):
                    try:
                        getattr(mapper, method_name)()
                    except Exception:
                        pass
            for stream in (session.get("stream_ws"),):
                if stream is not None:
                    try:
                        stream.close(reason=1001, message="Session disconnected")
                    except Exception:
                        pass
            try:
                session.get("remote").close()
            except Exception:
                pass

    def _authorize(self, header: str) -> tuple[str | None, dict[str, Any] | None]:
        token = header.removeprefix("Bearer ").strip()
        if not token:
            return None, None
        now = time.monotonic()
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                return None, None
            disconnected_at = session.get("stream_disconnected_at")
            reconnect_grace_expired = (
                session.get("stream_ws") is None
                and disconnected_at is not None
                and now - disconnected_at > _stream_reconnect_grace(session)
            )
            expired = now - session["last_seen"] > SESSION_IDLE_SECONDS or reconnect_grace_expired
            if expired:
                session = self._sessions.pop(token, None)
            else:
                session["last_seen"] = now
                session["stream_disconnected_at"] = None
        if expired:
            if session:
                self._close_session(session)
                self._notify_session_removed(session)
            return None, None
        return token, session

    @staticmethod
    def _apply_controller_state(session: dict[str, Any], data: dict[str, Any]) -> bool:
        """Apply one validated state snapshot without an HTTP round trip."""
        with session["lock"]:
            if session.get("closed", False):
                return False
            mapper, previous, current = session["mapper"], session.get("mode"), data["mode"]
            if previous != current:
                previous_has_gamepad = previous in ("gamepad", "combined")
                current_has_gamepad = current in ("gamepad", "combined")
                previous_has_mouse = previous in ("mouse", "combined")
                current_has_mouse = current in ("mouse", "combined")
                if previous_has_gamepad and not current_has_gamepad:
                    mapper.reset_gamepad()
                if previous_has_mouse and not current_has_mouse:
                    mapper.release_mouse_buttons()
                session["mode"] = current

            if current in ("gamepad", "combined"):
                mapper.handle_hid_data({
                    "buttons": data["buttons"],
                    "analog": data["analog"],
                    "joystick": data["joystick"],
                })
            if current in ("mouse", "combined"):
                mapper.handle_mouse_data(data["mouse"])
        return True

    def _touch_stream_session(self, token: str, session: dict[str, Any]) -> bool:
        """Keep a live WebSocket session alive without periodic HTTP heartbeats."""
        with self._lock:
            if self._sessions.get(token) is not session or session.get("closed", False):
                return False
            session["last_seen"] = time.monotonic()
            session["stream_disconnected_at"] = None
            session["stream_close_reason"] = None
            return True

    def _reconnect_remote_session(
        self, device_id: str, name: str
    ) -> tuple[str | None, dict[str, Any] | None, str | None]:
        """Resume a trusted phone's existing mapper instead of creating another one."""
        now = time.monotonic()
        retired: list[dict[str, Any]] = []
        reused: tuple[str, dict[str, Any]] | None = None
        old_stream = None

        with self._lock:
            matches = sorted(
                (
                    (token, session)
                    for token, session in self._sessions.items()
                    if session.get("device_id") == device_id
                    and not session.get("closed", False)
                ),
                key=lambda item: float(item[1].get("last_seen", 0)),
                reverse=True,
            )
            for token, session in matches:
                disconnected_at = session.get("stream_disconnected_at")
                expired = (
                    now - float(session.get("last_seen", now)) > SESSION_IDLE_SECONDS
                    or (
                        session.get("stream_ws") is None
                        and disconnected_at is not None
                        and now - disconnected_at > _stream_reconnect_grace(session)
                    )
                )
                if expired or reused is not None:
                    self._sessions.pop(token, None)
                    self._monitor_consumers.discard(token)
                    retired.append(session)
                    continue

                reused = (token, session)
                old_stream = session.get("stream_ws")
                session["stream_ws"] = None
                session["last_seen"] = now
                session["stream_disconnected_at"] = now
                session["stream_close_reason"] = "mobile_reconnect"
                session["monitor_active"] = False
                session["clipboard_sync_active"] = False
                self._clipboard_consumers.discard(token)
                session["monitor_sequence"] = self._monitor_sequence
                self._monitor_consumers.discard(token)

        for session in retired:
            self._close_session(session)
            self._notify_session_removed(session)

        if reused is None:
            return self._new_remote_session(device_id, name)

        if old_stream is not None:
            try:
                old_stream.close()
            except Exception:
                pass
        self._release_stream_inputs(reused[1])
        return reused[0], reused[1], None

    def _new_remote_session(self, device_id: str, name: str) -> tuple[str | None, dict[str, Any] | None, str | None]:
        """Create one authenticated input session through the existing mapper path."""
        with self._lock:
            if len(self._sessions) + self._pending_pairs >= MAX_WEB_SESSIONS:
                return None, None, "The web companion already has the maximum of eight active controllers."
            self._pending_pairs += 1

        session_uuid = "web-" + uuid.uuid4().hex
        gamepad_available = is_vigem_installed()
        try:
            from core.mapper import Phone_mapper
            if gamepad_available:
                try:
                    mapper = Phone_mapper(
                        session_uuid, "x360", self.controllers_page,
                        self.hotkey_page, self.settings, display_name=name,
                    )
                except Exception:
                    self.app.logger.exception(
                        "ViGEmBus was detected but XInput initialization failed; using remote-only mode"
                    )
                    gamepad_available = False
                    mapper = Phone_mapper(
                        session_uuid, "none", self.controllers_page,
                        self.hotkey_page, self.settings, display_name=name,
                    )
            else:
                mapper = Phone_mapper(
                    session_uuid, "none", self.controllers_page,
                    self.hotkey_page, self.settings, display_name=name,
                )
        except Exception:
            with self._lock:
                self._pending_pairs = max(0, self._pending_pairs - 1)
            self.app.logger.exception("Could not initialize mobile session")
            return None, None, "Could not initialize this mobile session on the PC."

        token = secrets.token_urlsafe(32)
        session = {
            "uuid": session_uuid, "device_id": device_id, "name": name,
            "mapper": mapper, "remote": RemoteActionSession(),
            "permissions": load_device_remote_permissions(device_id),
            "last_seen": time.monotonic(), "mode": "gamepad",
            "gamepad_available": gamepad_available,
            "lock": threading.RLock(), "closed": False, "stream_ws": None,
            "monitor_active": False, "monitor_sequence": 0,
            "clipboard_sync_active": False,
            "phone_battery_percent": None, "phone_charging": None,
            "phone_status_updated_at": None,
            "outbound": queue.Queue(maxsize=8),
        }
        with self._lock:
            self._pending_pairs = max(0, self._pending_pairs - 1)
            if self._stop_event.is_set() or len(self._sessions) >= MAX_WEB_SESSIONS:
                rejected = True
            else:
                self._sessions[token] = session
                rejected = False
        if rejected:
            self._close_session(session)
            return None, None, "The web server stopped or reached its controller limit. Try again."
        if self.mapper_added is not None and mapper.emulator is not None:
            try:
                self.mapper_added(mapper.emulator)
            except Exception:
                with self._lock:
                    self._sessions.pop(token, None)
                self._close_session(session)
                self.app.logger.exception("Could not register the mobile controller with the desktop UI")
                return None, None, "Could not register this controller with the desktop UI."
        self._notify_session_added(session)
        return token, session, None

    def _set_monitor_subscription(self, token: str, session: dict[str, Any], active: bool) -> None:
        with self._lock:
            if self._sessions.get(token) is not session or session.get("closed", False):
                return
            was_active = bool(session.get("monitor_active", False))
            session["monitor_active"] = bool(active)
            if active:
                if not was_active:
                    session["monitor_sequence"] = self._monitor_sequence
                self._monitor_consumers.add(token)
                if self._monitor_thread is None or not self._monitor_thread.is_alive():
                    self._monitor_thread = threading.Thread(
                        target=self._monitor_loop,
                        name="VPadConnectSystemMonitor",
                        daemon=True,
                    )
                    self._monitor_thread.start()
            else:
                self._monitor_consumers.discard(token)

    def _monitor_loop(self) -> None:
        """Sample once per 1.5 seconds while at least one authenticated consumer is active."""
        from core.system_monitor import SystemMonitor

        sampler = SystemMonitor()
        current = threading.current_thread()
        while not self._stop_event.is_set():
            with self._lock:
                if not self._monitor_consumers:
                    if self._monitor_thread is current:
                        self._monitor_thread = None
                    return
            sample_started = time.monotonic()
            try:
                snapshot = sampler.snapshot()
            except Exception:
                self.app.logger.exception("System monitor sampling failed")
                snapshot = {"error": "System metrics are temporarily unavailable."}
            with self._lock:
                if not self._monitor_consumers:
                    if self._monitor_thread is current:
                        self._monitor_thread = None
                    return
                self._monitor_snapshot = snapshot
                self._monitor_sequence += 1
            remaining = max(0.0, 1.5 - (time.monotonic() - sample_started))
            self._stop_event.wait(remaining)
        with self._lock:
            if self._monitor_thread is current:
                self._monitor_thread = None

    @staticmethod
    def _clipboard_text_digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def _queue_session_packet(session: dict[str, Any], packet: dict[str, Any]) -> None:
        outbound = session.get("outbound")
        if outbound is None:
            return
        try:
            outbound.put_nowait(packet)
        except queue.Full:
            try:
                outbound.get_nowait()
            except queue.Empty:
                pass
            try:
                outbound.put_nowait(packet)
            except queue.Full:
                pass

    def _set_clipboard_subscription(
        self, token: str, session: dict[str, Any], active: bool
    ) -> bool:
        with self._lock:
            if self._sessions.get(token) is not session or session.get("closed", False):
                return False
            permissions = session.get("permissions") or {}
            if active and not bool(permissions.get("clipboard_sync", False)):
                return False
            session["clipboard_sync_active"] = bool(active)
            if active:
                self._clipboard_consumers.add(token)
                if self._clipboard_thread is None or not self._clipboard_thread.is_alive():
                    self._clipboard_thread = threading.Thread(
                        target=self._clipboard_loop,
                        name="VPadConnectClipboardSync",
                        daemon=True,
                    )
                    self._clipboard_thread.start()
            else:
                self._clipboard_consumers.discard(token)
        return True

    def _clipboard_loop(self) -> None:
        """Poll the Windows clipboard only while an opted-in mobile session is subscribed."""
        from core.remote_actions import _clipboard_paste

        current = threading.current_thread()
        while not self._stop_event.is_set():
            with self._lock:
                consumers = [
                    (token, self._sessions.get(token))
                    for token in tuple(self._clipboard_consumers)
                ]
                consumers = [
                    (token, session) for token, session in consumers
                    if session is not None
                    and not session.get("closed", False)
                    and session.get("clipboard_sync_active", False)
                    and bool((session.get("permissions") or {}).get("clipboard_sync", False))
                ]
                self._clipboard_consumers.intersection_update(token for token, _ in consumers)
                if not consumers:
                    if self._clipboard_thread is current:
                        self._clipboard_thread = None
                    return
            try:
                value = _clipboard_paste()
                if len(value) > MAX_SYNC_CLIPBOARD_CHARS:
                    value = value[:MAX_SYNC_CLIPBOARD_CHARS]
                digest = self._clipboard_text_digest(value)
                with self._lock:
                    changed = digest != self._clipboard_digest
                    if changed:
                        self._clipboard_digest = digest
                if changed:
                    packet = {"type": "clipboard_update", "origin": "pc", "text": value}
                    for _token, session in consumers:
                        self._queue_session_packet(session, packet)
            except Exception:
                self.app.logger.debug("Clipboard sync sampling failed", exc_info=True)
            self._stop_event.wait(1.0)
        with self._lock:
            if self._clipboard_thread is current:
                self._clipboard_thread = None

    def _receive_mobile_clipboard(
        self, token: str, session: dict[str, Any], value: Any
    ) -> bool:
        if (
            not session.get("clipboard_sync_active", False)
            or not bool((session.get("permissions") or {}).get("clipboard_sync", False))
            or not isinstance(value, str)
            or len(value) > MAX_SYNC_CLIPBOARD_CHARS
            or any((ord(char) < 32 and char not in "\n\r\t") or ord(char) == 127 for char in value)
        ):
            return False
        digest = self._clipboard_text_digest(value)
        with self._lock:
            if self._clipboard_digest == digest:
                return True
            self._clipboard_digest = digest
            others = [
                other for other_token, other in self._sessions.items()
                if other_token != token
                and other.get("clipboard_sync_active", False)
                and not other.get("closed", False)
            ]
        try:
            from core.remote_actions import _clipboard_copy
            _clipboard_copy(value)
        except Exception:
            self.app.logger.debug("Could not apply a synchronized mobile clipboard update", exc_info=True)
            return False
        packet = {"type": "clipboard_update", "origin": "mobile", "text": value}
        for other in others:
            self._queue_session_packet(other, packet)
        return True

    def _transfer_directory(self, device_id: str) -> Path:
        return data_path("remote_transfers", device_id)

    @staticmethod
    def _safe_transfer_name(value: Any) -> str | None:
        if not isinstance(value, str) or not value or len(value) > 180:
            return None
        name = value.strip()
        if (
            name in {".", ".."}
            or "/" in name or "\\" in name
            or any(ord(char) < 32 or ord(char) == 127 for char in name)
        ):
            return None
        return name

    def _notify_phone_notification(self, title: str, body: str) -> bool:
        try:
            if self._mobile_notification_service is None:
                from core.windows_notifications import WindowsNotificationService
                self._mobile_notification_service = WindowsNotificationService()
            return bool(self._mobile_notification_service.notify_mobile_notification(title, body))
        except Exception:
            self.app.logger.exception("Could not display a mirrored mobile notification")
            return False

    def _send_monitor_update(self, websocket: WebSocketServer, session: dict[str, Any]) -> None:
        outbound = session.get("outbound")
        while outbound is not None:
            try:
                packet = outbound.get_nowait()
            except queue.Empty:
                break
            try:
                websocket.send(json.dumps(packet, separators=(",", ":")))
            except (ConnectionClosed, OSError, RuntimeError, ValueError):
                return
        with self._lock:
            if not session.get("monitor_active", False):
                return
            sequence = self._monitor_sequence
            snapshot = self._monitor_snapshot
            if snapshot is None or sequence <= int(session.get("monitor_sequence", 0)):
                return
            session["monitor_sequence"] = sequence
        try:
            websocket.send(json.dumps({"type": "monitor_data", "sequence": sequence,
                                      "metrics": snapshot}, separators=(",", ":")))
        except (ConnectionClosed, OSError, RuntimeError, ValueError):
            pass

    @staticmethod
    def _release_stream_inputs(session: dict[str, Any]) -> None:
        """Release any held controls if the persistent input channel closes."""
        with session["lock"]:
            if session.get("closed", False):
                return
            mapper = session.get("mapper")
            if mapper is not None:
                try:
                    mapper.reset_gamepad()
                except Exception:
                    pass
                try:
                    mapper.release_mouse_buttons()
                except Exception:
                    pass
            session["mode"] = "gamepad"

    def _register_routes(self) -> None:
        app = self.app

        @app.after_request
        def security_headers(response):
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:; base-uri 'none'; frame-ancestors 'none'"
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.get("/")
        def index():
            return render_template("index.html")

        @app.get("/api/info")
        def info():
            return jsonify({
                "app": "VPadConnect Web Companion",
                "protocol_version": PROTOCOL_VERSION,
                "supported_protocol_versions": list(SUPPORTED_PROTOCOL_VERSIONS),
                "capabilities": list(PROTOCOL_CAPABILITIES),
                "limits": {
                    "max_action_frame_bytes": MAX_FRAME_BYTES,
                    "max_remote_text_chars": MAX_REMOTE_TEXT_CHARS,
                    "max_sessions": MAX_WEB_SESSIONS,
                },
                "pc_id": self.device_id,
                "name": self.device_name,
                "port": self.port,
                "fingerprint": self.fingerprint,
                "pairing_seconds": max(0, int(self.pairing_deadline - time.monotonic())),
                "gamepad_available": is_vigem_installed(),
                "secure": request.is_secure,
            })

        @app.post("/api/pair")
        def pair():
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) - {"code", "name", "device_id"}:
                return jsonify({"ok": False, "error": "Invalid pairing request."}), 400
            code, name = payload.get("code"), payload.get("name", "Web Controller")
            device_id = payload.get("device_id")
            if device_id is not None and (
                not isinstance(device_id, str)
                or len(device_id) != 32
                or any(character not in "0123456789abcdef" for character in device_id.lower())
            ):
                return jsonify({"ok": False, "error": "Invalid browser installation identifier."}), 400
            # Older companion clients receive an ephemeral identity and retain
            # their existing one-session permission behavior.
            device_id = device_id.lower() if isinstance(device_id, str) else uuid.uuid4().hex
            if not isinstance(code, str) or len(code) != 6 or not code.isdigit():
                return jsonify({"ok": False, "error": "Enter the six-digit code shown on the PC."}), 400
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64 or any(ord(c) < 32 for c in name):
                return jsonify({"ok": False, "error": "Device name must be 1–64 printable characters."}), 400
            addr, now = request.remote_addr or "unknown", time.monotonic()
            with self._lock:
                attempts = [stamp for stamp in self._pair_failures.get(addr, []) if now - stamp < 60]
                if len(attempts) >= 12:
                    self._pair_failures[addr] = attempts
                    return jsonify({"ok": False, "error": "Too many attempts. Wait a minute and try again."}), 429
                attempts.append(now)
                self._pair_failures[addr] = attempts
                if len(self._sessions) + self._pending_pairs >= MAX_WEB_SESSIONS:
                    return jsonify({"ok": False, "error": "The web companion already has the maximum of eight active browser controllers."}), 429
                valid = bool(self.pairing_code and now < self.pairing_deadline and secrets.compare_digest(code, self.pairing_code))
                if valid:
                    self._pending_pairs += 1
            if not valid:
                return jsonify({"ok": False, "error": "Pairing code is wrong or expired. Create a fresh QR code on the PC."}), 403
            session_uuid = "web-" + uuid.uuid4().hex
            gamepad_available = is_vigem_installed()
            try:
                # Import platform-specific input handling only when a browser
                # pairs. A failed XInput initialization must not prevent the
                # independent touch-mouse and PC Remote features from working.
                from core.mapper import Phone_mapper
                if gamepad_available:
                    try:
                        mapper = Phone_mapper(
                            session_uuid, "x360", self.controllers_page,
                            self.hotkey_page, self.settings, display_name=name,
                        )
                    except Exception:
                        app.logger.exception(
                            "ViGEmBus was detected but XInput initialization failed; "
                            "falling back to a mouse/PC-Remote-only session"
                        )
                        gamepad_available = False
                        mapper = Phone_mapper(
                            session_uuid, "none", self.controllers_page,
                            self.hotkey_page, self.settings, display_name=name,
                        )
                else:
                    mapper = Phone_mapper(
                        session_uuid, "none", self.controllers_page,
                        self.hotkey_page, self.settings, display_name=name,
                    )
            except Exception:
                with self._lock:
                    self._pending_pairs = max(0, self._pending_pairs - 1)
                app.logger.exception("Could not initialize browser session")
                return jsonify({"ok": False, "error": "Could not initialize this browser session on the PC."}), 500
            token = secrets.token_urlsafe(32)
            session = {"uuid": session_uuid, "device_id": device_id,
                       "name": name.strip(), "mapper": mapper,
                       "remote": RemoteActionSession(),
                       "permissions": load_device_remote_permissions(device_id),
                       "last_seen": time.monotonic(), "mode": "gamepad",
                       "gamepad_available": gamepad_available,
                       "lock": threading.RLock(), "closed": False, "stream_ws": None,
                       "monitor_active": False, "monitor_sequence": 0,
                       "clipboard_sync_active": False,
                       "phone_battery_percent": None, "phone_charging": None,
                       "outbound": queue.Queue(maxsize=8)}
            with self._lock:
                self._pending_pairs = max(0, self._pending_pairs - 1)
                if self._stop_event.is_set() or len(self._sessions) >= MAX_WEB_SESSIONS:
                    rejected = True
                else:
                    self._sessions[token] = session
                    rejected = False
            if rejected:
                self._close_session(session)
                return jsonify({"ok": False, "error": "The web server stopped or reached its controller limit. Try again."}), 503
            if self.mapper_added is not None and mapper.emulator is not None:
                try:
                    self.mapper_added(mapper.emulator)
                except Exception:
                    with self._lock:
                        self._sessions.pop(token, None)
                    self._close_session(session)
                    return jsonify({"ok": False, "error": "Could not register this controller with the desktop UI."}), 500
            resume_token = secrets.token_urlsafe(32)
            try:
                self._save_trusted_device(device_id, resume_token, session["name"])
            except OSError:
                self._remove_session_token(token)
                app.logger.exception("Could not persist the trusted mobile device")
                return jsonify({"ok": False, "error": "The trusted device could not be saved on this PC."}), 500
            self._notify_session_added(session)
            return jsonify({"ok": True, "token": token, "resume_token": resume_token,
                            "device_id": device_id, "pc_id": self.device_id,
                            "name": session["name"], "pc_name": self.device_name,
                            "gamepad_available": gamepad_available})

        @app.post("/api/reconnect")
        def reconnect():
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) != {"device_id"}:
                return jsonify({"ok": False, "error": "Invalid reconnect request."}), 400
            device_id = payload.get("device_id")
            if (not isinstance(device_id, str) or len(device_id) != 32
                    or any(character not in "0123456789abcdef" for character in device_id.lower())):
                return jsonify({"ok": False, "error": "Invalid mobile installation identifier."}), 400
            resume_token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            if len(resume_token) < 32 or len(resume_token) > 128:
                return jsonify({"ok": False, "error": "This device is not trusted by the PC."}), 401
            device_id = device_id.lower()
            with self._lock:
                trusted = self._trusted_devices().get(device_id)
            provided_hash = hashlib.sha256(resume_token.encode("utf-8")).hexdigest()
            if trusted is None or not hmac.compare_digest(trusted["token_hash"], provided_hash):
                return jsonify({"ok": False, "error": "This device is not trusted by the PC. Scan the QR code to pair again."}), 401
            token, session, error = self._reconnect_remote_session(device_id, trusted["name"])
            if error or token is None or session is None:
                status = 429 if error and "maximum" in error else 503
                return jsonify({"ok": False, "error": error or "Reconnect failed."}), status
            return jsonify({"ok": True, "token": token, "device_id": device_id,
                            "pc_id": self.device_id, "name": session["name"],
                            "pc_name": self.device_name,
                            "gamepad_available": session["gamepad_available"]})

        @app.post("/api/unpair")
        def unpair():
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) != {"device_id"}:
                return jsonify({"ok": False, "error": "Invalid unpair request."}), 400
            device_id = payload.get("device_id")
            resume_token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            if (not isinstance(device_id, str) or len(device_id) != 32
                    or any(character not in "0123456789abcdef" for character in device_id.lower())):
                return jsonify({"ok": False, "error": "Invalid mobile installation identifier."}), 400
            device_id = device_id.lower()
            with self._lock:
                trusted = self._trusted_devices().get(device_id)
            if (trusted is None or not resume_token
                    or not hmac.compare_digest(
                        trusted["token_hash"], hashlib.sha256(resume_token.encode("utf-8")).hexdigest()
                    )):
                return jsonify({"ok": False, "error": "This device is not trusted by the PC."}), 401
            try:
                self._forget_trusted_device(device_id)
            except OSError:
                app.logger.exception("Could not remove the trusted mobile device")
                return jsonify({"ok": False, "error": "The trusted device could not be removed."}), 500
            return jsonify({"ok": True})

        @app.route("/api/stream", methods=["GET"], websocket=True)
        def stream():
            # One authenticated persistent channel carries state snapshots. This
            # avoids a TLS/HTTP request-response round trip for every touch move.
            try:
                ws = WebSocketServer.accept(
                    request.environ, ping_interval=25, max_message_size=32768
                )
            except Exception:
                return jsonify({"ok": False, "error": "WebSocket upgrade required."}), 426

            token = None
            session = None
            close_reason = None
            try:
                first = ws.receive(timeout=5)
                if not isinstance(first, str):
                    ws.close(reason=1008, message="Authentication required")
                    return ""
                try:
                    hello = json.loads(first)
                except (TypeError, ValueError):
                    hello = None
                if not isinstance(hello, dict) or hello.get("type") != "auth":
                    ws.close(reason=1008, message="Authentication required")
                    return ""
                token_value = hello.get("token")
                if not isinstance(token_value, str) or not token_value:
                    ws.close(reason=1008, message="Authentication required")
                    return ""
                token = token_value
                with self._lock:
                    candidate = self._sessions.get(token)
                    if (
                        candidate is not None
                        and not candidate.get("closed", False)
                        and not self._stop_event.is_set()
                        and time.monotonic() - candidate["last_seen"] <= SESSION_IDLE_SECONDS
                    ):
                        disconnected_at = candidate.get("stream_disconnected_at")
                        reconnect_expired = (
                            disconnected_at is not None
                            and time.monotonic() - disconnected_at > _stream_reconnect_grace(candidate)
                        )
                        if not reconnect_expired:
                            session = candidate
                            session["last_seen"] = time.monotonic()
                            session["stream_ws"] = ws
                            session["stream_disconnected_at"] = None
                            session["stream_close_reason"] = None
                if session is None:
                    error_type = "server_shutdown" if self._stop_event.is_set() else "session_expired"
                    ws.send(json.dumps({"type": "error", "error": error_type}))
                    ws.close(reason=1001 if error_type == "server_shutdown" else 1008,
                             message="Desktop application stopped" if error_type == "server_shutdown" else "Session expired")
                    return ""

                ws.send(json.dumps({"type": "ready"}))
                while not self._stop_event.is_set():
                    try:
                        raw = ws.receive(timeout=1)
                    except ConnectionClosed as exc:
                        close_reason = getattr(exc, "reason", None)
                        break
                    if raw is None:
                        # The socket itself is the liveness signal. No browser
                        # timer needs to send a separate HTTP heartbeat.
                        if not self._touch_stream_session(token, session):
                            break
                        self._send_monitor_update(ws, session)
                        continue
                    if isinstance(raw, bytes):
                        raw = raw.decode("utf-8", errors="strict")
                    try:
                        message = json.loads(raw)
                    except (UnicodeDecodeError, TypeError, ValueError):
                        continue
                    if not isinstance(message, dict):
                        continue
                    if message.get("type") == "ping":
                        if not self._touch_stream_session(token, session):
                            break
                        try:
                            ws.send(json.dumps({"type": "pong"}))
                        except (ConnectionClosed, OSError, RuntimeError, ValueError):
                            break
                        self._send_monitor_update(ws, session)
                        continue
                    if message.get("type") == "monitor_start":
                        self._set_monitor_subscription(token, session, True)
                        if not self._touch_stream_session(token, session):
                            break
                        self._send_monitor_update(ws, session)
                        continue
                    if message.get("type") == "monitor_stop":
                        self._set_monitor_subscription(token, session, False)
                        if not self._touch_stream_session(token, session):
                            break
                        continue
                    if message.get("type") == "clipboard_sync_start":
                        enabled = self._set_clipboard_subscription(token, session, True)
                        try:
                            ws.send(json.dumps({
                                "type": "clipboard_sync_status",
                                "enabled": enabled,
                                "reason": None if enabled else "permission_denied",
                            }))
                        except (ConnectionClosed, OSError, RuntimeError, ValueError):
                            break
                        self._touch_stream_session(token, session)
                        continue
                    if message.get("type") == "clipboard_sync_stop":
                        self._set_clipboard_subscription(token, session, False)
                        self._touch_stream_session(token, session)
                        continue
                    if message.get("type") == "clipboard_update":
                        self._receive_mobile_clipboard(token, session, message.get("text"))
                        self._touch_stream_session(token, session)
                        continue
                    message_type = message.get("type")
                    if message_type == "layout_preview" or message_type == "layout_save":
                        if set(message) != {"type", "layout"}:
                            continue
                        try:
                            layout = validate_controller_layout(message.get("layout"))
                        except ControllerLayoutError:
                            continue
                        if message_type == "layout_preview":
                            with session["lock"]:
                                session["layout_preview"] = layout
                        else:
                            try:
                                save_controller_layout(layout)
                            except (ControllerLayoutError, OSError):
                                app.logger.exception("Could not save a mobile controller layout")
                                continue
                            with session["lock"]:
                                session["layout_preview"] = layout
                            try:
                                ws.send(json.dumps({"type": "layout_saved", "layout_id": layout["id"]}))
                            except (ConnectionClosed, OSError, RuntimeError, ValueError):
                                break
                        if not self._touch_stream_session(token, session):
                            break
                        continue
                    if message.get("type") == "layout_preview_stop":
                        with session["lock"]:
                            session.pop("layout_preview", None)
                        if not self._touch_stream_session(token, session):
                            break
                        continue
                    if message.get("type") != "state":
                        self._send_monitor_update(ws, session)
                        continue
                    data = validate_web_controller_state(message.get("state"))
                    if data is None:
                        continue
                    if not self._apply_controller_state(session, data):
                        break
                    if not self._touch_stream_session(token, session):
                        break
                    self._send_monitor_update(ws, session)
            except (ConnectionClosed, OSError, RuntimeError, ValueError):
                pass
            finally:
                detached = False
                if session is not None:
                    with self._lock:
                        # A replacement stream may already own this session. An
                        # older socket must not clear its monitor subscription or
                        # release the replacement client's inputs.
                        if session.get("stream_ws") is ws:
                            self._set_monitor_subscription(token, session, False)
                            self._set_clipboard_subscription(token, session, False)
                            session["stream_ws"] = None
                            session["stream_disconnected_at"] = time.monotonic()
                            session["stream_close_reason"] = close_reason
                            detached = True
                    if detached:
                        # Keep the pairing token during transient Wi-Fi loss,
                        # including normal WebSocket closes initiated by older
                        # clients during heartbeat recovery. Re-authentication
                        # clears this marker; the watchdog removes abandoned sessions.
                        self._release_stream_inputs(session)
                try:
                    ws.close()
                except Exception:
                    pass
            return ""

        @app.get("/api/files")
        def list_transfer_files():
            _token, session = self._authorize(request.headers.get("Authorization", ""))
            if session is None:
                return jsonify({"ok": False, "error": "Session expired."}), 401
            if not bool((session.get("permissions") or {}).get("file_transfer", False)):
                return jsonify({"ok": False, "error": "File transfer is disabled for this device."}), 403
            device_id = str(session.get("device_id") or "")
            if not re.fullmatch(r"[a-f0-9]{32}", device_id):
                return jsonify({"ok": False, "error": "Invalid trusted device."}), 400

            files = []
            shared = data_path("remote_transfers", "shared")
            shared.mkdir(parents=True, exist_ok=True)
            for path in shared.iterdir():
                if path.is_file() and not path.is_symlink() and not path.name.startswith("."):
                    try:
                        files.append({
                            "id": "pc_" + hashlib.sha256(path.name.encode("utf-8")).hexdigest()[:32],
                            "name": path.name,
                            "size": path.stat().st_size,
                            "direction": "pc_to_phone",
                        })
                    except OSError:
                        continue

            incoming = self._transfer_directory(device_id)
            incoming.mkdir(parents=True, exist_ok=True)
            for metadata_path in incoming.glob("*.json"):
                try:
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                    file_id = metadata_path.stem
                    data_path_item = incoming / (file_id + ".bin")
                    if (
                        re.fullmatch(r"[a-f0-9]{32}", file_id)
                        and data_path_item.is_file()
                        and not data_path_item.is_symlink()
                        and isinstance(metadata, dict)
                    ):
                        files.append({
                            "id": "mobile_" + file_id,
                            "name": str(metadata.get("name", "Transferred file"))[:180],
                            "size": data_path_item.stat().st_size,
                            "direction": "phone_to_pc",
                        })
                except (OSError, ValueError, TypeError):
                    continue
            files.sort(key=lambda item: (item["direction"], item["name"].casefold()))
            return jsonify({"ok": True, "files": files})

        @app.put("/api/files/upload")
        def upload_transfer_file():
            _token, session = self._authorize(request.headers.get("Authorization", ""))
            if session is None:
                return jsonify({"ok": False, "error": "Session expired."}), 401
            if not bool((session.get("permissions") or {}).get("file_transfer", False)):
                return jsonify({"ok": False, "error": "File transfer is disabled for this device."}), 403
            device_id = str(session.get("device_id") or "")
            if not re.fullmatch(r"[a-f0-9]{32}", device_id):
                return jsonify({"ok": False, "error": "Invalid trusted device."}), 400
            name = self._safe_transfer_name(request.args.get("name", ""))
            if name is None:
                return jsonify({"ok": False, "error": "Invalid file name."}), 400
            if request.content_length is not None and request.content_length > MAX_FILE_TRANSFER_BYTES:
                return jsonify({"ok": False, "error": "File exceeds the 100 MB transfer limit."}), 413

            directory = self._transfer_directory(device_id)
            directory.mkdir(parents=True, exist_ok=True)
            file_id = uuid.uuid4().hex
            temporary = None
            total = 0
            try:
                with tempfile.NamedTemporaryFile(
                    "wb", dir=directory, prefix=".upload-", suffix=".part", delete=False
                ) as stream:
                    temporary = Path(stream.name)
                    while True:
                        block = request.stream.read(1024 * 1024)
                        if not block:
                            break
                        total += len(block)
                        if total > MAX_FILE_TRANSFER_BYTES:
                            raise ValueError("File exceeds the 100 MB transfer limit.")
                        stream.write(block)
                    stream.flush()
                    os.fsync(stream.fileno())
                target = directory / (file_id + ".bin")
                os.replace(temporary, target)
                metadata = {"name": name, "size": total, "uploaded_at": int(time.time())}
                metadata_target = directory / (file_id + ".json")
                metadata_temp = directory / (file_id + ".json.tmp")
                metadata_temp.write_text(json.dumps(metadata), encoding="utf-8")
                os.replace(metadata_temp, metadata_target)
            except ValueError as exc:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
                return jsonify({"ok": False, "error": str(exc)}), 413
            except OSError:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
                app.logger.exception("Could not store a mobile file transfer")
                return jsonify({"ok": False, "error": "The PC could not store this file."}), 500
            return jsonify({
                "ok": True, "id": "mobile_" + file_id,
                "name": name, "size": total, "direction": "phone_to_pc",
            })

        @app.get("/api/files/<file_id>")
        def download_transfer_file(file_id: str):
            _token, session = self._authorize(request.headers.get("Authorization", ""))
            if session is None:
                return jsonify({"ok": False, "error": "Session expired."}), 401
            if not bool((session.get("permissions") or {}).get("file_transfer", False)):
                return jsonify({"ok": False, "error": "File transfer is disabled for this device."}), 403
            device_id = str(session.get("device_id") or "")
            if not re.fullmatch(r"[a-f0-9]{32}", device_id):
                return jsonify({"ok": False, "error": "Invalid trusted device."}), 400

            target = None
            download_name = "download"
            if file_id.startswith("mobile_") and re.fullmatch(r"mobile_[a-f0-9]{32}", file_id):
                file_key = file_id.removeprefix("mobile_")
                directory = self._transfer_directory(device_id)
                metadata_path = directory / (file_key + ".json")
                candidate = directory / (file_key + ".bin")
                try:
                    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                    if candidate.is_file() and not candidate.is_symlink():
                        target = candidate
                        download_name = str(metadata.get("name", download_name))
                except (OSError, ValueError, TypeError):
                    pass
            elif file_id.startswith("pc_") and re.fullmatch(r"pc_[a-f0-9]{32}", file_id):
                file_key = file_id.removeprefix("pc_")
                shared = data_path("remote_transfers", "shared")
                try:
                    for candidate in shared.iterdir():
                        if (
                            candidate.is_file() and not candidate.is_symlink()
                            and hashlib.sha256(candidate.name.encode("utf-8")).hexdigest()[:32] == file_key
                        ):
                            target = candidate
                            download_name = candidate.name
                            break
                except OSError:
                    pass
            if target is None:
                return jsonify({"ok": False, "error": "File not found."}), 404
            try:
                return send_file(
                    target, as_attachment=True, download_name=download_name,
                    conditional=True, max_age=0,
                )
            except OSError:
                return jsonify({"ok": False, "error": "File could not be opened."}), 500

        @app.delete("/api/files/<file_id>")
        def delete_transfer_file(file_id: str):
            _token, session = self._authorize(request.headers.get("Authorization", ""))
            if session is None:
                return jsonify({"ok": False, "error": "Session expired."}), 401
            if not bool((session.get("permissions") or {}).get("file_transfer", False)):
                return jsonify({"ok": False, "error": "File transfer is disabled for this device."}), 403
            if not file_id.startswith("mobile_") or not re.fullmatch(r"mobile_[a-f0-9]{32}", file_id):
                return jsonify({"ok": False, "error": "Only files uploaded by this device can be deleted here."}), 400
            device_id = str(session.get("device_id") or "")
            directory = self._transfer_directory(device_id)
            file_key = file_id.removeprefix("mobile_")
            (directory / (file_key + ".bin")).unlink(missing_ok=True)
            (directory / (file_key + ".json")).unlink(missing_ok=True)
            return jsonify({"ok": True})

        @app.post("/api/mobile/status")
        def update_mobile_status():
            _token, session = self._authorize(request.headers.get("Authorization", ""))
            if session is None:
                return jsonify({"ok": False, "error": "Session expired."}), 401
            if not bool((session.get("permissions") or {}).get("phone_status", False)):
                return jsonify({"ok": False, "error": "Phone status sharing is disabled for this device."}), 403
            payload = request.get_json(silent=True)
            if (
                not isinstance(payload, dict)
                or set(payload) != {"battery_percent", "charging"}
                or type(payload.get("battery_percent")) is not int
                or not 0 <= payload["battery_percent"] <= 100
                or type(payload.get("charging")) is not bool
            ):
                return jsonify({"ok": False, "error": "Invalid phone status payload."}), 400
            session["phone_battery_percent"] = payload["battery_percent"]
            session["phone_charging"] = payload["charging"]
            session["phone_status_updated_at"] = time.monotonic()
            return jsonify({"ok": True})

        @app.post("/api/mobile/notification")
        def mirror_mobile_notification():
            _token, session = self._authorize(request.headers.get("Authorization", ""))
            if session is None:
                return jsonify({"ok": False, "error": "Session expired."}), 401
            if not bool((session.get("permissions") or {}).get("notifications", False)):
                return jsonify({"ok": False, "error": "Notification mirroring is disabled for this device."}), 403
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) - {"title", "text", "package"}:
                return jsonify({"ok": False, "error": "Invalid notification payload."}), 400
            title, body = payload.get("title"), payload.get("text")
            package = payload.get("package", "")
            if (
                not isinstance(title, str) or not isinstance(body, str)
                or not isinstance(package, str)
                or len(title) > 200 or len(body) > 1000 or len(package) > 160
            ):
                return jsonify({"ok": False, "error": "Notification content exceeds limits."}), 400
            if not body.strip() and not title.strip():
                return jsonify({"ok": True, "displayed": False})
            displayed = self._notify_phone_notification(title, body)
            return jsonify({"ok": True, "displayed": displayed})

        @app.post("/api/state")
        def state():
            _token, session = self._authorize(request.headers.get("Authorization", ""))
            if session is None:
                return jsonify({"ok": False, "error": "Session expired. Pair this browser again."}), 401
            data = validate_web_controller_state(request.get_json(silent=True))
            if data is None:
                return jsonify({"ok": False, "error": "Invalid controller state."}), 400
            if not self._apply_controller_state(session, data):
                return jsonify({"ok": False, "error": "Session expired. Pair this browser again."}), 401
            return jsonify({"ok": True})

        @app.post("/api/action")
        def action():
            _token, session = self._authorize(request.headers.get("Authorization", ""))
            if session is None:
                return jsonify({"ok": False, "error": "Session expired. Pair this browser again."}), 401
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) - {
                "request_id", "action", "payload", "protocol_version"
            } or not {"request_id", "action", "payload"}.issubset(payload):
                return jsonify({"ok": False, "error": "Invalid remote-action request."}), 400
            name = payload.get("action")
            requested_version = payload.get("protocol_version", PROTOCOL_VERSION)
            if type(requested_version) is not int or requested_version not in SUPPORTED_PROTOCOL_VERSIONS:
                return jsonify({
                    "ok": False,
                    "error": "Unsupported protocol version.",
                    "supported_protocol_versions": list(SUPPORTED_PROTOCOL_VERSIONS),
                }), 426
            try:
                with session["lock"]:
                    if session.get("closed", False):
                        return jsonify({"ok": False, "error": "Session expired. Pair this browser again."}), 401
                    result = session["remote"].execute({
                        "protocol_version": requested_version,
                        "request_id": payload.get("request_id"),
                        "action": name,
                        "payload": payload.get("payload"),
                    }, dict(session.get("permissions") or DEFAULT_REMOTE_PERMISSIONS))
                return jsonify({"ok": True, "action": name, "result": result})
            except PermissionError as exc:
                return jsonify({"ok": False, "action": name, "error": str(exc)}), 403
            except (ValueError, TypeError) as exc:
                return jsonify({"ok": False, "action": name, "error": str(exc) or "Invalid request"}), 400
            except Exception:
                app.logger.exception("Browser remote action failed")
                return jsonify({"ok": False, "action": name, "error": "The desktop could not complete this action."}), 500

        @app.post("/api/disconnect")
        def disconnect():
            token, _session = self._authorize(request.headers.get("Authorization", ""))
            if token is None:
                return jsonify({"ok": True})
            self._remove_session_token(token)
            return jsonify({"ok": True})
