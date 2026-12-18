from core.web_remote import validate_web_controller_state


def _install_mock_mappers(monkeypatch):
    """Provide pair-route mappers without importing Windows/HID dependencies."""
    import sys
    import types
    from types import SimpleNamespace

    import core.web_remote as web_remote
    # Existing route tests exercise the normal XInput path independently of the
    # machine running pytest; dedicated tests below cover the missing-driver path.
    monkeypatch.setattr(web_remote, "is_vigem_installed", lambda: True)

    instances = []

    class MockMapper:
        def __init__(
            self, uuid, emulate_to, _controllers_page, _hotkey_page, _settings,
            display_name=None,
        ):
            self.uuid = uuid
            self.display_name = display_name
            self.emulate_to = emulate_to
            self.emulator = (
                None if emulate_to == "none" else SimpleNamespace(device_path=uuid)
            )
            self.calls = []
            self.hid_inputs = []
            self.mouse_inputs = []
            self.gamepad_state = None
            self.mouse_state = {"left": 0, "right": 0, "middle": 0}
            instances.append(self)

        def handle_hid_data(self, data):
            if self.emulator is None:
                return
            self.calls.append("hid")
            self.hid_inputs.append(data)
            self.gamepad_state = data

        def handle_mouse_data(self, data):
            self.calls.append("mouse")
            self.mouse_inputs.append(data)
            self.mouse_state = {key: data[key] for key in ("left", "right", "middle")}

        def reset_gamepad(self):
            self.calls.append("reset_gamepad")
            self.gamepad_state = {
                "buttons": {key: 0 for key in (
                    "A", "B", "X", "Y", "LB", "RB", "BACK", "START", "GUIDE",
                    "L3", "R3", "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT",
                )},
                "analog": {"L2": 0, "R2": 0},
                "joystick": {"left_x": 128, "left_y": 128, "right_x": 128, "right_y": 128},
            }

        def release_mouse_buttons(self):
            self.calls.append("release_mouse_buttons")
            self.mouse_state = {"left": 0, "right": 0, "middle": 0}

        def shutdown(self):
            self.calls.append("shutdown")

    mapper_module = types.ModuleType("core.mapper")
    mapper_module.Phone_mapper = MockMapper
    monkeypatch.setitem(sys.modules, "core.mapper", mapper_module)
    return instances


def _pair_browser(server, name="Test browser", device_id=None):
    import time

    server.pairing_code = "123456"
    server.pairing_deadline = time.monotonic() + 60
    payload = {"code": server.pairing_code, "name": name}
    if device_id is not None:
        payload["device_id"] = device_id
    response = server.app.test_client().post("/api/pair", json=payload)
    assert response.status_code == 200
    return response.get_json()["token"]


def _send_browser_state(server, token, state):
    return server.app.test_client().post(
        "/api/state", headers={"Authorization": f"Bearer {token}"}, json=state
    )


def test_browser_state_is_normalized_with_neutral_defaults():
    result = validate_web_controller_state({"mode": "gamepad", "buttons": {"A": True}, "joystick": {"left_x": 255}})
    assert result is not None
    assert result["buttons"]["A"] == 1 and result["buttons"]["B"] == 0
    assert result["analog"] == {"L2": 0, "R2": 0}
    assert result["joystick"] == {"left_x": 255, "left_y": 128, "right_x": 128, "right_y": 128}


def test_invalid_browser_input_is_rejected():
    values = [
        {"mode": "shell"}, {"buttons": {"SHELL": 1}}, {"buttons": {"A": 3}},
        {"joystick": {"left_x": 256}}, {"mode": "mouse", "mouse": {"dx": 2049}},
        {"mode": "mouse", "mouse": {"scroll": 21}}, {"mode": "mouse", "mouse": {"left": "yes"}},
        {"unexpected": True},
    ]
    for value in values:
        assert validate_web_controller_state(value) is None



def test_combined_mode_applies_gamepad_and_mouse_without_disabling_either(monkeypatch):
    from core.web_remote import WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    server = WebRemoteServer(object(), object(), object())
    token = _pair_browser(server, "PS Vita")

    combined = {
        "mode": "combined",
        "buttons": {"A": True},
        "analog": {"L2": 180},
        "joystick": {"left_x": 12, "right_y": 240},
        "mouse": {"dx": 9, "dy": -4, "scroll": 1, "left": True},
    }
    normalized = validate_web_controller_state(combined)
    assert normalized is not None
    assert normalized["mode"] == "combined"
    assert _send_browser_state(server, token, combined).status_code == 200

    mapper = mappers[0]
    assert mapper.display_name == "PS Vita"
    assert mapper.calls == ["hid", "mouse"]
    assert mapper.hid_inputs[-1]["buttons"]["A"] == 1
    assert mapper.hid_inputs[-1]["analog"]["L2"] == 180
    assert mapper.hid_inputs[-1]["joystick"]["left_x"] == 12
    assert mapper.mouse_inputs[-1]["dx"] == 9
    assert mapper.mouse_inputs[-1]["dy"] == -4
    assert mapper.mouse_state["left"] == 1

    # Leaving combined mode for gamepad releases only mouse buttons.
    assert _send_browser_state(server, token, {"mode": "gamepad", "buttons": {"B": True}}).status_code == 200
    assert mapper.calls[-2:] == ["release_mouse_buttons", "hid"]
    assert mapper.gamepad_state["buttons"]["B"] == 1

    # Leaving gamepad mode for mouse resets only the gamepad.
    assert _send_browser_state(server, token, {"mode": "mouse", "mouse": {"right": True}}).status_code == 200
    assert mapper.calls[-2:] == ["reset_gamepad", "mouse"]
    assert mapper.mouse_state["right"] == 1

def test_bounded_touch_mouse_state_accepts_boolean_button_values():
    result = validate_web_controller_state({"mode": "mouse", "mouse": {"dx": -2048, "dy": 2048, "scroll": -20, "left": True}})
    assert result is not None
    assert result["mouse"] == {"dx": -2048, "dy": 2048, "scroll": -20, "left": 1, "right": 0, "middle": 0}


def test_persistent_websocket_stream_applies_states_and_releases_inputs(monkeypatch):
    import json
    import threading
    import time

    from simple_websocket import Client
    from werkzeug.serving import make_server as make_test_server
    from core.web_remote import WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    app_server = WebRemoteServer(object(), object(), object())
    token = _pair_browser(app_server, "Stream test")
    http_server = make_test_server("127.0.0.1", 0, app_server.app, threaded=True)
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    client = None
    try:
        client = Client.connect(f"ws://127.0.0.1:{http_server.server_port}/api/stream")
        client.send(json.dumps({"type": "auth", "token": token}))
        ready = json.loads(client.receive(timeout=2))
        assert ready == {"type": "ready"}

        client.send(json.dumps({
            "type": "state",
            "state": {"mode": "gamepad", "buttons": {"A": 1}, "joystick": {"left_x": 205}},
        }))
        deadline = time.monotonic() + 2
        while not mappers[0].hid_inputs and time.monotonic() < deadline:
            time.sleep(0.01)
        assert mappers[0].hid_inputs
        assert mappers[0].hid_inputs[-1]["buttons"]["A"] == 1
        assert mappers[0].hid_inputs[-1]["joystick"]["left_x"] == 205

        client.send(json.dumps({"type": "ping"}))
        assert json.loads(client.receive(timeout=2)) == {"type": "pong"}

        client.close()
        client = None
        deadline = time.monotonic() + 2
        while "reset_gamepad" not in mappers[0].calls and time.monotonic() < deadline:
            time.sleep(0.01)
        assert "reset_gamepad" in mappers[0].calls
        assert "release_mouse_buttons" in mappers[0].calls
        assert token in app_server._sessions
        assert app_server._sessions[token]["stream_disconnected_at"] is not None
    finally:
        if client is not None:
            client.close()
        http_server.shutdown()
        http_server.server_close()
        thread.join(timeout=2)


def test_desktop_shutdown_notifies_active_browser_streams():
    import json
    from core.web_remote import WebRemoteServer

    class FakeStream:
        def __init__(self):
            self.messages = []
            self.closed = []

        def send(self, message):
            self.messages.append(json.loads(message))

        def close(self, **kwargs):
            self.closed.append(kwargs)

    server = WebRemoteServer(object(), object(), object())
    stream = FakeStream()
    server._sessions["active-token"] = {"stream_ws": stream}

    server._notify_streams_shutdown()

    assert stream.messages == [{"type": "error", "error": "server_shutdown"}]
    assert stream.closed == [{
        "reason": 1001,
        "message": "Desktop application stopped",
    }]


def test_websocket_rejects_expired_auth_with_text_close_reason():
    import json
    import threading

    from simple_websocket import Client, ConnectionClosed
    from werkzeug.serving import make_server as make_test_server
    from core.web_remote import WebRemoteServer

    app_server = WebRemoteServer(object(), object(), object())
    http_server = make_test_server("127.0.0.1", 0, app_server.app, threaded=True)
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    client = None
    try:
        client = Client.connect(f"ws://127.0.0.1:{http_server.server_port}/api/stream")
        client.send(json.dumps({"type": "auth", "token": "not-a-live-session"}))
        response = json.loads(client.receive(timeout=2))
        assert response == {"type": "error", "error": "session_expired"}
        try:
            client.receive(timeout=2)
        except ConnectionClosed:
            pass
        else:
            raise AssertionError("The server did not close the expired WebSocket session")
    finally:
        if client is not None:
            try:
                client.close()
            except ConnectionClosed:
                # The server already closed the expired session as asserted above.
                pass
        http_server.shutdown()
        http_server.server_close()
        thread.join(timeout=2)


def test_persistent_controller_stream_route_is_registered():
    from core.web_remote import WebRemoteServer

    server = WebRemoteServer(object(), object(), object())
    routes = {rule.rule: rule for rule in server.app.url_map.iter_rules()}
    assert "/api/stream" in routes
    assert routes["/api/stream"].endpoint.endswith("stream")
    assert getattr(routes["/api/stream"], "websocket", False) is True
    assert "GET" in routes["/api/stream"].methods
    assert "/api/state" in routes


def test_flask_serves_responsive_ui_and_security_headers():
    from core.web_remote import WebRemoteServer

    server = WebRemoteServer(object(), object(), object())
    client = server.app.test_client()
    page = client.get("/")
    assert page.status_code == 200
    assert b"Gamepad" in page.data and b"PC Remote" in page.data
    assert page.headers["Cache-Control"] == "no-store"
    assert "default-src 'self'" in page.headers["Content-Security-Policy"]
    assert page.headers["X-Frame-Options"] == "DENY"


def test_flask_serves_responsive_focus_and_touch_gesture_styles():
    from core.web_remote import WebRemoteServer

    client = WebRemoteServer(object(), object(), object()).app.test_client()
    css = client.get("/static/app.css")

    assert css.status_code == 200
    assert b"orientation:portrait" in css.data
    assert b"orientation:landscape" in css.data
    assert b"body.focus-mode" in css.data
    assert b"overflow-x:auto" in css.data
    assert b"overscroll-behavior-y:auto" in css.data
    assert b"touch-action:none" in css.data


def test_public_server_info_reports_the_tls_fingerprint_and_https_scheme():
    from core.web_remote import WebRemoteServer

    server = WebRemoteServer(object(), object(), object())
    server.fingerprint = "AA:" * 31 + "AA"
    response = server.app.test_client().get("/api/info", base_url="https://localhost")
    assert response.status_code == 200
    assert response.get_json()["fingerprint"] == server.fingerprint
    assert response.get_json()["secure"] is True


def test_server_info_advertises_protocol_capabilities_and_limits():
    from core.remote_protocol import PROTOCOL_VERSION
    from core.web_remote import WebRemoteServer

    info = WebRemoteServer(object(), object(), object()).app.test_client().get(
        "/api/info"
    ).get_json()
    assert info["protocol_version"] == PROTOCOL_VERSION
    assert info["supported_protocol_versions"] == [PROTOCOL_VERSION]
    assert "websocket_input" in info["capabilities"]
    assert "resume_sessions" in info["capabilities"]
    assert info["limits"]["max_action_frame_bytes"] > 0
    assert info["limits"]["max_sessions"] == 8


def test_action_endpoint_accepts_legacy_and_negotiated_v1_but_rejects_unknown_major(monkeypatch):
    from core.web_remote import WebRemoteServer

    _install_mock_mappers(monkeypatch)
    server = WebRemoteServer(object(), object(), object())
    token = _pair_browser(server, "Protocol test")
    client = server.app.test_client()
    headers = {"Authorization": f"Bearer {token}"}

    legacy = client.post(
        "/api/action",
        headers=headers,
        json={"request_id": "legacy-01", "action": "pc_status", "payload": {}},
    )
    negotiated = client.post(
        "/api/action",
        headers=headers,
        json={
            "protocol_version": 1,
            "request_id": "current-01",
            "action": "pc_status",
            "payload": {},
        },
    )
    unsupported = client.post(
        "/api/action",
        headers=headers,
        json={
            "protocol_version": 2,
            "request_id": "future-01",
            "action": "pc_status",
            "payload": {},
        },
    )

    assert legacy.status_code == 200
    assert negotiated.status_code == 200
    assert unsupported.status_code == 426
    assert unsupported.get_json()["supported_protocol_versions"] == [1]


def test_connected_browser_names_are_sorted_for_the_desktop_list():
    from core.web_remote import WebRemoteServer

    server = WebRemoteServer(object(), object(), object())
    server._sessions = {
        "token-b": {"name": "Tablet"},
        "token-a": {"name": "Phone"},
    }
    assert server.connected_clients == ["Phone", "Tablet"]


def test_pairing_url_carries_code_and_public_fingerprint_in_the_fragment():
    from core.web_remote import WebRemoteServer

    server = WebRemoteServer(object(), object(), object(), host="192.168.1.20", port=8765)
    server._advertised_host = "192.168.1.20"
    server.pairing_code = "123456"
    server.fingerprint = "AB" * 32

    assert server.pairing_url() == (
        "https://192.168.1.20:8765/#pair=123456&fp=" + "AB" * 32
    )


def test_pairing_and_state_endpoints_reject_bad_or_missing_credentials():
    from core.web_remote import WebRemoteServer

    client = WebRemoteServer(object(), object(), object()).app.test_client()
    bad_code = client.post("/api/pair", json={"code": "123", "name": "Test"})
    assert bad_code.status_code == 400
    bad_device_id = client.post(
        "/api/pair",
        json={"code": "123456", "name": "Test", "device_id": "not-a-device-id"},
    )
    assert bad_device_id.status_code == 400
    no_token = client.post("/api/state", json={"mode": "gamepad"})
    assert no_token.status_code == 401


def test_browser_keyboard_actions_keep_permissions_validation_and_session_state_isolated(monkeypatch):
    import core.remote_actions as remote_actions
    import core.web_remote as web_remote

    _install_mock_mappers(monkeypatch)
    permissions = {
        "keyboard": True, "media": False, "clipboard": False,
        "app_launch": False, "presentation": False, "power": False,
    }
    key_calls = []
    monkeypatch.setattr(
        web_remote, "load_device_remote_permissions",
        lambda _device_id: dict(permissions),
    )
    monkeypatch.setattr(
        web_remote, "save_device_remote_permissions",
        lambda _device_id, _permissions: None,
    )
    monkeypatch.setattr(
        remote_actions, "_keyboard_call", lambda method, key: key_calls.append((method, key))
    )
    server = web_remote.WebRemoteServer(object(), object(), object())
    token_a = _pair_browser(server, "Browser A")
    token_b = _pair_browser(server, "Browser B")
    assert server._sessions[token_a]["remote"] is not server._sessions[token_b]["remote"]

    def action(token, request_id, name, payload):
        return server.app.test_client().post(
            "/api/action",
            headers={"Authorization": f"Bearer {token}"} if token else {},
            json={"request_id": request_id, "action": name, "payload": payload},
        )

    left = action(token_a, "left-arrow", "keyboard_key", {"key": "LEFT"})
    assert left.status_code == 200
    assert left.get_json()["result"] == {"key": "LEFT"}
    assert key_calls == [("send", "left")]

    assert action(token_a, "hold-ctrl", "keyboard_modifier", {
        "key": "CTRL", "pressed": True,
    }).status_code == 200
    assert action(token_b, "release-ctrl", "keyboard_modifier", {
        "key": "CTRL", "pressed": False,
    }).status_code == 200
    assert key_calls == [("send", "left"), ("press", "ctrl")]

    disconnected = server.app.test_client().post(
        "/api/disconnect", headers={"Authorization": f"Bearer {token_a}"}, json={}
    )
    assert disconnected.status_code == 200
    assert key_calls[-1] == ("release", "ctrl")
    assert action(token_a, "closed-key", "keyboard_key", {"key": "LEFT"}).status_code == 401
    assert action(token_b, "right-arrow", "keyboard_key", {"key": "RIGHT"}).status_code == 200
    assert key_calls[-1] == ("send", "right")

    malformed = action(token_b, "bad-key", "keyboard_key", {"key": "POWERSHELL"})
    assert malformed.status_code == 400
    permissions_b = server.get_session_permissions(server._sessions[token_b]["uuid"])
    assert permissions_b is not None
    permissions_b["keyboard"] = False
    assert server.set_session_permissions(server._sessions[token_b]["uuid"], permissions_b)
    denied = action(token_b, "denied-key", "keyboard_key", {"key": "UP"})
    assert denied.status_code == 403
    assert action("", "no-token", "keyboard_key", {"key": "DOWN"}).status_code == 401


def test_browser_remote_permissions_are_isolated_per_session(monkeypatch):
    import core.web_remote as web_remote

    _install_mock_mappers(monkeypatch)
    baseline = {
        "keyboard": True, "media": True, "clipboard": True,
        "app_launch": True, "presentation": True, "power": True,
        "clipboard_sync": False, "notifications": False,
        "phone_status": False, "file_transfer": False,
    }
    saved_permissions = {}

    def load_permissions(device_id):
        return dict(saved_permissions.get(device_id, baseline))

    def save_permissions(device_id, permissions):
        saved_permissions[device_id] = dict(permissions)

    monkeypatch.setattr(web_remote, "load_device_remote_permissions", load_permissions)
    monkeypatch.setattr(web_remote, "save_device_remote_permissions", save_permissions)
    server = web_remote.WebRemoteServer(object(), object(), object())
    device_a, device_b = "a" * 32, "b" * 32
    token_a = _pair_browser(server, "Phone A", device_a)
    token_b = _pair_browser(server, "Phone B", device_b)
    session_a = server._sessions[token_a]["uuid"]
    session_b = server._sessions[token_b]["uuid"]

    permissions_a = server.get_session_permissions(session_a)
    permissions_b = server.get_session_permissions(session_b)
    assert permissions_a == permissions_b == baseline

    permissions_a["keyboard"] = False
    permissions_a["power"] = False
    assert server.set_session_permissions(session_a, permissions_a)

    assert server.get_session_permissions(session_a)["keyboard"] is False
    assert server.get_session_permissions(session_a)["power"] is False
    assert server.get_session_permissions(session_b) == baseline
    assert saved_permissions[device_a]["keyboard"] is False
    assert device_b not in saved_permissions
    assert server.set_session_permissions("unknown-session", baseline) is False

    server.disconnect_session(session_a)
    reconnected_token = _pair_browser(server, "Phone A", device_a)
    reconnected_session = server._sessions[reconnected_token]["uuid"]
    assert server.get_session_permissions(reconnected_session)["keyboard"] is False
    assert server.get_session_permissions(reconnected_session)["power"] is False
    assert server.get_session_permissions(server._sessions[token_b]["uuid"]) == baseline



def test_paired_browsers_have_distinct_mappers_and_isolated_inputs(monkeypatch):
    from core.web_remote import WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    registered = []
    server = WebRemoteServer(object(), object(), object(), mapper_added=registered.append)
    token_a = _pair_browser(server, "Browser A")
    token_b = _pair_browser(server, "Browser B")

    assert token_a != token_b
    assert len(server._sessions) == 2
    assert server._sessions[token_a]["uuid"] != server._sessions[token_b]["uuid"]
    assert server._sessions[token_a]["mapper"] is not server._sessions[token_b]["mapper"]
    assert len(mappers) == len(registered) == 2
    assert registered[0] is mappers[0].emulator
    assert registered[1] is mappers[1].emulator

    state_a = {
        "mode": "gamepad",
        "buttons": {"A": True},
        "analog": {"L2": 180, "R2": 23},
        "joystick": {"left_x": 15, "right_y": 240},
    }
    state_b = {
        "mode": "gamepad",
        "buttons": {"B": True},
        "analog": {"L2": 7, "R2": 225},
        "joystick": {"left_y": 30, "right_x": 210},
    }
    assert _send_browser_state(server, token_a, state_a).status_code == 200
    assert _send_browser_state(server, token_b, state_b).status_code == 200
    assert _send_browser_state(server, token_a, {
        "mode": "mouse", "mouse": {"dx": 17, "dy": -6, "scroll": 2, "left": True}
    }).status_code == 200
    assert _send_browser_state(server, token_b, {
        "mode": "mouse", "mouse": {"dx": -9, "dy": 12, "scroll": -1, "right": True}
    }).status_code == 200

    assert len(mappers[0].hid_inputs) == len(mappers[1].hid_inputs) == 1
    assert mappers[0].hid_inputs[0]["buttons"]["A"] == 1
    assert mappers[0].hid_inputs[0]["buttons"]["B"] == 0
    assert mappers[0].hid_inputs[0]["analog"] == {"L2": 180, "R2": 23}
    assert mappers[0].hid_inputs[0]["joystick"]["left_x"] == 15
    assert mappers[0].hid_inputs[0]["joystick"]["right_y"] == 240
    assert mappers[1].hid_inputs[0]["buttons"]["B"] == 1
    assert mappers[1].hid_inputs[0]["buttons"]["A"] == 0
    assert mappers[1].hid_inputs[0]["analog"] == {"L2": 7, "R2": 225}
    assert mappers[1].hid_inputs[0]["joystick"]["left_y"] == 30
    assert mappers[1].hid_inputs[0]["joystick"]["right_x"] == 210
    assert mappers[0].mouse_inputs == [{
        "dx": 17, "dy": -6, "scroll": 2, "left": 1, "right": 0, "middle": 0,
    }]
    assert mappers[1].mouse_inputs == [{
        "dx": -9, "dy": 12, "scroll": -1, "left": 0, "right": 1, "middle": 0,
    }]


def test_switching_one_browser_mode_does_not_reset_the_other_mapper(monkeypatch):
    from core.web_remote import WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    server = WebRemoteServer(object(), object(), object())
    token_a = _pair_browser(server, "Browser A")
    token_b = _pair_browser(server, "Browser B")

    assert _send_browser_state(server, token_a, {"mode": "mouse"}).status_code == 200
    assert mappers[0].calls == ["reset_gamepad", "mouse"]
    assert mappers[1].calls == []

    assert _send_browser_state(server, token_b, {"mode": "mouse"}).status_code == 200
    assert _send_browser_state(server, token_b, {"mode": "gamepad"}).status_code == 200
    assert mappers[0].calls == ["reset_gamepad", "mouse"]
    assert mappers[1].calls == ["reset_gamepad", "mouse", "release_mouse_buttons", "hid"]


def test_disconnect_releases_only_its_browser_and_other_browser_remains_active(monkeypatch):
    from core.web_remote import WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    server = WebRemoteServer(object(), object(), object())
    token_a = _pair_browser(server, "Browser A")
    token_b = _pair_browser(server, "Browser B")

    assert _send_browser_state(server, token_a, {"mode": "mouse", "mouse": {"left": True}}).status_code == 200
    assert _send_browser_state(server, token_b, {"buttons": {"Y": True}}).status_code == 200
    response = server.app.test_client().post(
        "/api/disconnect", headers={"Authorization": f"Bearer {token_a}"}, json={}
    )

    assert response.status_code == 200
    assert token_a not in server._sessions and token_b in server._sessions
    assert mappers[0].calls[-3:] == ["reset_gamepad", "release_mouse_buttons", "shutdown"]
    assert mappers[0].gamepad_state["buttons"]["A"] == 0
    assert mappers[0].mouse_state == {"left": 0, "right": 0, "middle": 0}
    assert "shutdown" not in mappers[1].calls
    assert mappers[1].gamepad_state["buttons"]["Y"] == 1
    calls_before = list(mappers[1].calls)
    assert _send_browser_state(server, token_b, {"buttons": {"X": True}}).status_code == 200
    assert mappers[1].calls == calls_before + ["hid"]
    assert _send_browser_state(server, token_a, {"buttons": {"A": True}}).status_code == 401


def test_expired_browser_session_is_closed_and_cannot_send_more_commands(monkeypatch):
    import time
    from core.web_remote import SESSION_IDLE_SECONDS, WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    server = WebRemoteServer(object(), object(), object())
    token_a = _pair_browser(server, "Browser A")
    token_b = _pair_browser(server, "Browser B")
    with server._lock:
        server._sessions[token_a]["last_seen"] = time.monotonic() - SESSION_IDLE_SECONDS - 1

    expired = _send_browser_state(server, token_a, {"buttons": {"A": True}})
    assert expired.status_code == 401
    assert token_a not in server._sessions and token_b in server._sessions
    assert mappers[0].calls == ["reset_gamepad", "release_mouse_buttons", "shutdown"]
    assert mappers[0].gamepad_state["buttons"]["A"] == 0
    assert mappers[0].mouse_state == {"left": 0, "right": 0, "middle": 0}
    assert _send_browser_state(server, token_a, {"mode": "mouse"}).status_code == 401
    action = server.app.test_client().post(
        "/api/action",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"request_id": "expired-request", "action": "pc_status", "payload": {}},
    )
    assert action.status_code == 401
    assert mappers[0].calls == ["reset_gamepad", "release_mouse_buttons", "shutdown"]
    assert _send_browser_state(server, token_b, {"buttons": {"B": True}}).status_code == 200
    assert mappers[1].hid_inputs[-1]["buttons"]["B"] == 1


def test_repeated_pair_and_disconnect_cycles_leave_no_live_sessions_or_mappers(monkeypatch):
    from core.web_remote import WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    server = WebRemoteServer(object(), object(), object())
    for index in range(4):
        token = _pair_browser(server, f"Browser {index}")
        assert server.client_count == 1
        assert _send_browser_state(server, token, {"buttons": {"A": True}}).status_code == 200
        response = server.app.test_client().post(
            "/api/disconnect", headers={"Authorization": f"Bearer {token}"}, json={}
        )
        assert response.status_code == 200
        assert server.client_count == 0
        assert token not in server._sessions
        assert mappers[index].gamepad_state["buttons"]["A"] == 0
        assert mappers[index].mouse_state == {"left": 0, "right": 0, "middle": 0}

    assert len(mappers) == 4
    for mapper in mappers:
        assert mapper.calls.count("shutdown") == 1
        assert mapper.calls[-3:] == ["reset_gamepad", "release_mouse_buttons", "shutdown"]


def test_concurrent_mode_changes_on_one_browser_are_serialized(monkeypatch):
    import threading
    from core.web_remote import WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    server = WebRemoteServer(object(), object(), object())
    token = _pair_browser(server, "Browser A")
    mapper = mappers[0]
    mouse_entered = threading.Event()
    allow_mouse_finish = threading.Event()
    second_authorized = threading.Event()
    hid_entered = threading.Event()
    original_authorize = server._authorize
    original_hid = mapper.handle_hid_data

    def blocked_mouse(data):
        mouse_entered.set()
        assert allow_mouse_finish.wait(2)
        mapper.calls.append("mouse")
        mapper.mouse_inputs.append(data)
        mapper.mouse_state = {key: data[key] for key in ("left", "right", "middle")}

    def tracked_hid(data):
        hid_entered.set()
        original_hid(data)

    def tracked_authorize(header):
        result = original_authorize(header)
        if threading.current_thread().name == "second-state-request":
            second_authorized.set()
        return result

    mapper.handle_mouse_data = blocked_mouse
    mapper.handle_hid_data = tracked_hid
    server._authorize = tracked_authorize
    statuses = {}

    def post(name, state):
        with server.app.test_client() as client:
            statuses[name] = client.post(
                "/api/state", headers={"Authorization": f"Bearer {token}"}, json=state
            ).status_code

    first = threading.Thread(
        name="first-state-request",
        target=post,
        args=("mouse", {"mode": "mouse", "mouse": {"left": True}}),
    )
    second = threading.Thread(
        name="second-state-request",
        target=post,
        args=("gamepad", {"mode": "gamepad", "buttons": {"A": False}}),
    )
    first.start()
    try:
        assert mouse_entered.wait(2)
        second.start()
        assert second_authorized.wait(2)
        assert not hid_entered.wait(0.05)
    finally:
        allow_mouse_finish.set()
    first.join(2)
    second.join(2)

    assert not first.is_alive() and not second.is_alive()
    assert statuses == {"mouse": 200, "gamepad": 200}
    assert mapper.calls == ["reset_gamepad", "mouse", "release_mouse_buttons", "hid"]
    assert mapper.mouse_state == {"left": 0, "right": 0, "middle": 0}
    assert server._sessions[token]["mode"] == "gamepad"


def test_abnormal_stream_drop_gets_reconnect_grace_then_expires(monkeypatch):
    import time
    from core.web_remote import STREAM_RECONNECT_GRACE_SECONDS, WebRemoteServer

    _install_mock_mappers(monkeypatch)
    server = WebRemoteServer(object(), object(), object())
    token = _pair_browser(server, "Reconnectable client")
    session = server._sessions[token]

    session["stream_ws"] = None
    session["stream_disconnected_at"] = time.monotonic()
    assert server._touch_stream_session(token, session) is True
    assert session["stream_disconnected_at"] is None

    session["stream_disconnected_at"] = time.monotonic() - STREAM_RECONNECT_GRACE_SECONDS - 1
    authorized_token, authorized_session = server._authorize(f"Bearer {token}")
    assert authorized_token is None
    assert authorized_session is None
    assert token not in server._sessions
    assert server.client_count == 0


def test_normal_websocket_close_uses_shorter_desktop_cleanup_grace():
    from core.web_remote import (
        STREAM_NORMAL_CLOSE_GRACE_SECONDS,
        STREAM_RECONNECT_GRACE_SECONDS,
        _stream_reconnect_grace,
    )

    assert _stream_reconnect_grace({"stream_close_reason": 1000}) == STREAM_NORMAL_CLOSE_GRACE_SECONDS
    assert _stream_reconnect_grace({"stream_close_reason": 1001}) == STREAM_NORMAL_CLOSE_GRACE_SECONDS
    assert STREAM_NORMAL_CLOSE_GRACE_SECONDS < STREAM_RECONNECT_GRACE_SECONDS
    assert _stream_reconnect_grace({"stream_close_reason": 1006}) == STREAM_RECONNECT_GRACE_SECONDS
    assert _stream_reconnect_grace({}) == STREAM_RECONNECT_GRACE_SECONDS


def test_disconnect_releases_the_browser_controller_session():
    import time
    from core.web_remote import WebRemoteServer

    class Mapper:
        def __init__(self):
            self.calls = []

        def reset_gamepad(self):
            self.calls.append("reset_gamepad")

        def release_mouse_buttons(self):
            self.calls.append("release_mouse_buttons")

        def shutdown(self):
            self.calls.append("shutdown")

    class Remote:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    server = WebRemoteServer(object(), object(), object())
    mapper, remote, token = Mapper(), Remote(), "test-browser-token"
    with server._lock:
        server._sessions[token] = {
            "uuid": "web-test", "name": "Test browser", "mapper": mapper,
            "remote": remote, "last_seen": time.monotonic(), "mode": "gamepad",
        }

    response = server.app.test_client().post(
        "/api/disconnect", headers={"Authorization": f"Bearer {token}"}, json={}
    )

    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    assert token not in server._sessions
    assert mapper.calls == ["reset_gamepad", "release_mouse_buttons", "shutdown"]
    assert remote.closed is True


def test_web_tls_certificate_covers_advertised_lan_ip_and_reuses_matching_identity(tmp_path):
    import ssl
    from cryptography import x509
    from core.remote_security import create_web_server_ssl_context

    certificate_path = tmp_path / "web_server.crt"
    key_path = tmp_path / "web_server.key"
    context, fingerprint = create_web_server_ssl_context(
        ["192.168.77.21"], certificate_path, key_path
    )
    certificate = x509.load_pem_x509_certificate(certificate_path.read_bytes())
    sans = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ip_names = {str(value) for value in sans.get_values_for_type(x509.IPAddress)}
    assert "192.168.77.21" in ip_names
    assert "127.0.0.1" in ip_names
    assert context.minimum_version == ssl.TLSVersion.TLSv1_2
    assert len(fingerprint.replace(":", "")) == 64

    _context_again, fingerprint_again = create_web_server_ssl_context(
        ["192.168.77.21"], certificate_path, key_path
    )
    assert fingerprint_again == fingerprint

    _new_context, fingerprint_new_host = create_web_server_ssl_context(
        ["192.168.77.22"], certificate_path, key_path
    )
    assert fingerprint_new_host != fingerprint
    new_cert = x509.load_pem_x509_certificate(certificate_path.read_bytes())
    new_sans = new_cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "192.168.77.22" in {str(value) for value in new_sans.get_values_for_type(x509.IPAddress)}



def test_pairing_without_vigem_keeps_mouse_and_pc_remote_available(monkeypatch):
    import core.web_remote as web_remote

    mappers = _install_mock_mappers(monkeypatch)
    monkeypatch.setattr(web_remote, "is_vigem_installed", lambda: False)
    registered = []
    server = web_remote.WebRemoteServer(
        object(), object(), object(), mapper_added=registered.append
    )

    token = _pair_browser(server, "Mouse-only browser")
    mapper = mappers[0]
    session = server._sessions[token]

    assert mapper.emulate_to == "none"
    assert mapper.emulator is None
    assert session["gamepad_available"] is False
    assert registered == []
    assert server.app.test_client().get("/api/info").get_json()["gamepad_available"] is False

    response = _send_browser_state(
        server,
        token,
        {"mode": "mouse", "mouse": {"dx": 11, "dy": -4, "scroll": 0, "left": True}},
    )
    assert response.status_code == 200
    assert mapper.mouse_inputs[-1]["dx"] == 11
    assert mapper.mouse_inputs[-1]["dy"] == -4

    action = server.app.test_client().post(
        "/api/action",
        headers={"Authorization": f"Bearer {token}"},
        json={"request_id": "remote-status", "action": "pc_status", "payload": {}},
    )
    assert action.status_code == 200


def test_desktop_mobile_session_events_and_targeted_disconnect(monkeypatch):
    from core.web_remote import WebRemoteServer

    mappers = _install_mock_mappers(monkeypatch)
    added = []
    removed = []
    registered = []
    server = WebRemoteServer(
        object(),
        object(),
        object(),
        mapper_added=registered.append,
        session_added=added.append,
        session_removed=removed.append,
    )

    token_a = _pair_browser(server, "Phone A")
    token_b = _pair_browser(server, "Phone B")
    session_a = server._sessions[token_a]
    session_b = server._sessions[token_b]

    assert len(added) == 2
    assert added[0]["session_id"] == session_a["uuid"]
    assert added[0]["name"] == "Phone A"
    assert "Touch mouse" in added[0]["capabilities"]
    assert "Keyboard / PC Remote" in added[0]["capabilities"]
    assert added[0]["gamepad_available"] is True
    assert {item["session_id"] for item in server.sessions_snapshot()} == {
        session_a["uuid"], session_b["uuid"]
    }

    assert server.disconnect_session(session_a["uuid"]) is True
    assert server.disconnect_session(session_a["uuid"]) is False
    assert token_a not in server._sessions
    assert token_b in server._sessions
    assert removed == [added[0]]
    assert mappers[0].calls[-3:] == [
        "reset_gamepad", "release_mouse_buttons", "shutdown"
    ]
    assert "shutdown" not in mappers[1].calls

def test_mobile_reconnect_reuses_existing_mapper_without_duplicate_controller(monkeypatch):
    import hashlib
    import time
    import core.web_remote as web_remote

    mappers = _install_mock_mappers(monkeypatch)
    registered = []
    added = []
    removed = []
    server = web_remote.WebRemoteServer(
        object(), object(), object(),
        mapper_added=registered.append,
        session_added=added.append,
        session_removed=removed.append,
    )
    device_id = "a" * 32
    monkeypatch.setattr(server, "_save_trusted_device", lambda *_args, **_kwargs: None)
    server.pairing_code = "123456"
    server.pairing_deadline = time.monotonic() + 60

    client = server.app.test_client()
    paired = client.post(
        "/api/pair",
        json={"code": "123456", "name": "Test phone", "device_id": device_id},
    )
    assert paired.status_code == 200
    credentials = paired.get_json()
    resume_token = credentials["resume_token"]
    monkeypatch.setattr(
        server,
        "_trusted_devices",
        lambda: {
            device_id: {
                "token_hash": hashlib.sha256(resume_token.encode("utf-8")).hexdigest(),
                "name": "Test phone",
            }
        },
    )

    # Recreate the extra live session that older reconnects used to allocate.
    duplicate_token, duplicate_session, error = server._new_remote_session(
        device_id, "Test phone"
    )
    assert error is None
    assert duplicate_token is not None and duplicate_session is not None
    duplicate_session["last_seen"] = time.monotonic() + 1
    duplicate_mapper = duplicate_session["mapper"]

    class FakeStream:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    old_stream = FakeStream()
    duplicate_session["stream_ws"] = old_stream
    duplicate_session["monitor_active"] = True
    server._monitor_consumers.add(duplicate_token)

    reconnected = client.post(
        "/api/reconnect",
        headers={"Authorization": f"Bearer {resume_token}"},
        json={"device_id": device_id},
    )

    assert reconnected.status_code == 200
    assert reconnected.get_json()["token"] == duplicate_token
    assert old_stream.closed is True
    assert server._sessions == {duplicate_token: duplicate_session}
    assert duplicate_session["mapper"] is duplicate_mapper
    assert duplicate_session["monitor_active"] is False
    assert duplicate_token not in server._monitor_consumers
    assert len(mappers) == 2  # Reconnect did not construct a third mapper.
    assert len(registered) == 2
    assert len(added) == 2
    assert len(removed) == 1
    assert "shutdown" in mappers[0].calls
    assert "shutdown" not in duplicate_mapper.calls

    state = {"mode": "gamepad", "buttons": {"A": True}}
    assert _send_browser_state(server, duplicate_token, state).status_code == 200
    assert duplicate_mapper.gamepad_state["buttons"]["A"] == 1
    assert len(mappers) == 2




def test_reset_session_permissions_restores_factory_defaults_for_live_sessions():
    import threading
    from core.web_remote import WebRemoteServer
    from core.remote_actions import DEFAULT_REMOTE_PERMISSIONS

    server = WebRemoteServer.__new__(WebRemoteServer)
    server._lock = threading.RLock()
    server._sessions = {
        "active": {"permissions": {"keyboard": False}, "closed": False},
        "closed": {"permissions": {"power": False}, "closed": True},
    }

    server.reset_session_permissions()

    assert server._sessions["active"]["permissions"] == DEFAULT_REMOTE_PERMISSIONS
    assert server._sessions["closed"]["permissions"] == {"power": False}



def _feature_test_server(monkeypatch, tmp_path):
    import threading
    import time

    import core.web_remote as web_remote
    from core.remote_actions import DEFAULT_REMOTE_PERMISSIONS

    server = web_remote.WebRemoteServer(object(), object(), object())
    device_id = "a" * 32
    session = {
        "device_id": device_id,
        "permissions": dict(DEFAULT_REMOTE_PERMISSIONS),
        "phone_battery_percent": None,
        "phone_charging": None,
        "last_seen": time.monotonic(),
        "closed": False,
    }
    monkeypatch.setattr(
        server,
        "_authorize",
        lambda header: ("feature-test-token", session)
        if header == "Bearer feature-test-token"
        else (None, None),
    )
    monkeypatch.setattr(
        web_remote,
        "data_path",
        lambda *parts: tmp_path.joinpath(*parts),
    )
    server._sessions["feature-test-token"] = session
    return server, session


def test_companion_feature_permissions_are_opt_in_by_default():
    from core.remote_actions import DEFAULT_REMOTE_PERMISSIONS

    assert DEFAULT_REMOTE_PERMISSIONS["clipboard_sync"] is False
    assert DEFAULT_REMOTE_PERMISSIONS["notifications"] is False
    assert DEFAULT_REMOTE_PERMISSIONS["phone_status"] is False
    assert DEFAULT_REMOTE_PERMISSIONS["file_transfer"] is False


def test_transfer_filename_validation_rejects_paths_and_control_characters():
    from core.web_remote import WebRemoteServer

    assert WebRemoteServer._safe_transfer_name("report.pdf") == "report.pdf"
    assert WebRemoteServer._safe_transfer_name(" report.pdf ") == "report.pdf"
    assert WebRemoteServer._safe_transfer_name("../secret.txt") is None
    assert WebRemoteServer._safe_transfer_name("folder\\\\secret.txt") is None
    assert WebRemoteServer._safe_transfer_name("bad\\nname.txt") is None
    assert WebRemoteServer._safe_transfer_name("x" * 181) is None


def test_phone_status_and_notification_endpoints_enforce_permissions(monkeypatch, tmp_path):
    server, session = _feature_test_server(monkeypatch, tmp_path)
    client = server.app.test_client()
    headers = {"Authorization": "Bearer feature-test-token"}

    denied = client.post(
        "/api/mobile/status",
        headers=headers,
        json={"battery_percent": 73, "charging": True},
    )
    assert denied.status_code == 403

    session["permissions"]["phone_status"] = True
    invalid = client.post(
        "/api/mobile/status",
        headers=headers,
        json={"battery_percent": 101, "charging": True},
    )
    assert invalid.status_code == 400
    accepted = client.post(
        "/api/mobile/status",
        headers=headers,
        json={"battery_percent": 73, "charging": True},
    )
    assert accepted.status_code == 200
    assert session["phone_battery_percent"] == 73
    assert session["phone_charging"] is True

    mirrored = []
    monkeypatch.setattr(
        server,
        "_notify_phone_notification",
        lambda title, body: mirrored.append((title, body)) or True,
    )
    denied_notification = client.post(
        "/api/mobile/notification",
        headers=headers,
        json={"title": "Message", "text": "Hello", "package": "example.app"},
    )
    assert denied_notification.status_code == 403

    session["permissions"]["notifications"] = True
    accepted_notification = client.post(
        "/api/mobile/notification",
        headers=headers,
        json={"title": "Message", "text": "Hello", "package": "example.app"},
    )
    assert accepted_notification.status_code == 200
    assert mirrored == [("Message", "Hello")]


def test_two_way_file_transfer_uses_consent_requests_and_verifies_content(monkeypatch, tmp_path):
    import hashlib

    server, session = _feature_test_server(monkeypatch, tmp_path)
    client = server.app.test_client()
    headers = {"Authorization": "Bearer feature-test-token"}
    session["permissions"]["file_transfer"] = True

    shared = tmp_path / "remote_transfers" / "shared"
    shared.mkdir(parents=True)
    pc_file = shared / "from-pc.txt"
    pc_payload = b"desktop to phone"
    pc_file.write_bytes(pc_payload)

    listing = client.get("/api/files", headers=headers)
    assert listing.status_code == 200
    files = listing.get_json()["files"]
    pc_id = "pc_" + hashlib.sha256(pc_file.name.encode("utf-8")).hexdigest()[:32]
    assert any(item["id"] == pc_id and item["direction"] == "pc_to_phone" for item in files)

    # PC-to-phone transfers must be explicitly requested and accepted by the phone.
    pc_request_response = client.post(
        "/api/files/requests",
        headers=headers,
        json={"direction": "pc_to_mobile", "file_id": pc_id},
    )
    assert pc_request_response.status_code == 200
    pc_request = pc_request_response.get_json()["request"]
    request_id = pc_request["request_id"]
    assert pc_request["status"] == "waiting"
    assert pc_request["sha256"] == hashlib.sha256(pc_payload).hexdigest()

    decision = client.post(
        f"/api/files/requests/{request_id}/decision",
        headers=headers,
        json={"accepted": True},
    )
    assert decision.status_code == 200
    assert decision.get_json()["request"]["status"] == "accepted"

    pc_download = client.get(
        f"/api/files/requests/{request_id}/content",
        headers=headers,
    )
    assert pc_download.status_code == 200
    assert pc_download.data == pc_payload

    completion_payload = {
        "size": len(pc_payload),
        "sha256": hashlib.sha256(pc_payload).hexdigest(),
    }
    complete = client.post(
        f"/api/files/requests/{request_id}/complete",
        headers=headers,
        json=completion_payload,
    )
    assert complete.status_code == 200
    assert complete.get_json()["request"]["status"] == "complete"

    # A retry after a lost response must not turn a successfully saved file into an error.
    duplicate_complete = client.post(
        f"/api/files/requests/{request_id}/complete",
        headers=headers,
        json=completion_payload,
    )
    assert duplicate_complete.status_code == 200
    assert duplicate_complete.get_json()["already_complete"] is True

    # Phone-to-PC uploads use the same request/consent lifecycle.
    phone_payload = b"phone to desktop"
    phone_hash = hashlib.sha256(phone_payload).hexdigest()
    phone_request_response = client.post(
        "/api/files/requests",
        headers=headers,
        json={"name": "from-phone.txt", "size": len(phone_payload), "sha256": phone_hash},
    )
    assert phone_request_response.status_code == 200
    phone_request = phone_request_response.get_json()["request"]
    phone_request_id = phone_request["request_id"]
    assert server.resolve_transfer_request(phone_request_id, True) is True

    upload = client.put(
        f"/api/files/requests/{phone_request_id}/content",
        headers=headers,
        data=phone_payload,
        content_type="application/octet-stream",
    )
    assert upload.status_code == 200
    uploaded = upload.get_json()
    assert uploaded["direction"] == "phone_to_pc"
    assert uploaded["name"] == "from-phone.txt"
    assert uploaded["sha256"] == phone_hash

    refreshed = client.get("/api/files", headers=headers)
    assert refreshed.status_code == 200
    assert any(item["id"] == uploaded["id"] for item in refreshed.get_json()["files"])

    phone_download = client.get(f"/api/files/{uploaded['id']}", headers=headers)
    assert phone_download.status_code == 200
    assert phone_download.data == phone_payload

    deleted = client.delete(f"/api/files/{uploaded['id']}", headers=headers)
    assert deleted.status_code == 200
    assert client.get(f"/api/files/{uploaded['id']}", headers=headers).status_code == 404


def test_file_transfer_endpoint_rejects_disabled_permission_and_unsafe_names(monkeypatch, tmp_path):
    server, session = _feature_test_server(monkeypatch, tmp_path)
    client = server.app.test_client()
    headers = {"Authorization": "Bearer feature-test-token"}

    denied = client.get("/api/files", headers=headers)
    assert denied.status_code == 403

    session["permissions"]["file_transfer"] = True
    invalid_name = client.post(
        "/api/files/requests",
        headers=headers,
        json={
            "name": "../secret.txt",
            "size": 10,
            "sha256": "0" * 64,
        },
    )
    assert invalid_name.status_code == 400



def test_mobile_clipboard_sync_is_permission_gated_and_deduplicated(monkeypatch):
    import threading

    import core.remote_actions as remote_actions
    from core.web_remote import WebRemoteServer

    server = WebRemoteServer.__new__(WebRemoteServer)
    server._lock = threading.RLock()
    server._clipboard_apply_lock = threading.Lock()
    server._clipboard_digest = None
    primary = {
        "clipboard_sync_active": True,
        "permissions": {"clipboard_sync": False},
        "closed": False,
    }
    secondary = {
        "clipboard_sync_active": True,
        "permissions": {"clipboard_sync": True},
        "closed": False,
    }
    server._sessions = {"primary-token": primary, "secondary-token": secondary}
    copied = []
    queued = []
    monkeypatch.setattr(remote_actions, "_clipboard_copy", copied.append)
    monkeypatch.setattr(
        server,
        "_queue_session_packet",
        lambda session, packet: queued.append((session, packet)),
    )

    assert server._receive_mobile_clipboard("primary-token", primary, "hello") is False
    assert copied == []

    primary["permissions"]["clipboard_sync"] = True
    assert server._receive_mobile_clipboard("primary-token", primary, "hello") is True
    assert server._receive_mobile_clipboard("primary-token", primary, "hello") is True
    assert server._receive_mobile_clipboard("primary-token", primary, "x" * 4097) is False
    assert copied == ["hello"]
    assert queued == [
        (
            secondary,
            {"type": "clipboard_update", "origin": "mobile", "text": "hello"},
        )
    ]



def test_phone_battery_status_expires_when_no_recent_update():
    import time

    from core.web_remote import WebRemoteServer

    session = {
        "uuid": "phone-1",
        "name": "Test phone",
        "gamepad_available": False,
        "phone_battery_percent": 42,
        "phone_charging": False,
        "phone_status_updated_at": time.monotonic() - 181,
    }
    stale = WebRemoteServer._session_event_payload(session)
    assert stale["phone_battery_percent"] is None
    assert stale["phone_charging"] is None

    session["phone_status_updated_at"] = time.monotonic()
    fresh = WebRemoteServer._session_event_payload(session)
    assert fresh["phone_battery_percent"] == 42
    assert fresh["phone_charging"] is False



def test_failed_host_clipboard_write_does_not_consume_the_mobile_digest(monkeypatch):
    import logging
    import threading
    from types import SimpleNamespace

    import core.remote_actions as remote_actions
    from core.web_remote import WebRemoteServer

    server = WebRemoteServer.__new__(WebRemoteServer)
    server._lock = threading.RLock()
    server._clipboard_apply_lock = threading.Lock()
    server._clipboard_digest = None
    server.app = SimpleNamespace(logger=logging.getLogger("test.clipboard"))
    primary = {
        "clipboard_sync_active": True,
        "permissions": {"clipboard_sync": True},
        "closed": False,
    }
    server._sessions = {"primary-token": primary}
    attempts = []

    def reject_write(value):
        attempts.append(value)
        raise OSError("clipboard is temporarily unavailable")

    monkeypatch.setattr(remote_actions, "_clipboard_copy", reject_write)

    assert server._receive_mobile_clipboard("primary-token", primary, "retry me") is False
    assert server._clipboard_digest is None
    assert attempts == ["retry me"]



def test_transfer_notification_callback_failures_do_not_change_http_results(monkeypatch, tmp_path):
    import hashlib

    server, session = _feature_test_server(monkeypatch, tmp_path)
    session["permissions"]["file_transfer"] = True
    client = server.app.test_client()
    headers = {"Authorization": "Bearer feature-test-token"}

    def broken_callback(_payload):
        raise RuntimeError("UI callback is temporarily unavailable")

    server.transfer_request_received = broken_callback
    shared = tmp_path / "remote_transfers" / "shared"
    shared.mkdir(parents=True)
    pc_file = shared / "callback-test.txt"
    pc_file.write_bytes(b"callback test")
    pc_id = "pc_" + hashlib.sha256(pc_file.name.encode("utf-8")).hexdigest()[:32]

    created_pc = client.post(
        "/api/files/requests",
        headers=headers,
        json={"direction": "pc_to_mobile", "file_id": pc_id},
    )
    assert created_pc.status_code == 200
    pc_request_id = created_pc.get_json()["request"]["request_id"]

    accepted = client.post(
        f"/api/files/requests/{pc_request_id}/decision",
        headers=headers,
        json={"accepted": True},
    )
    assert accepted.status_code == 200
    assert accepted.get_json()["request"]["status"] == "accepted"

    cancelled_pc = client.delete(
        f"/api/files/requests/{pc_request_id}",
        headers=headers,
    )
    assert cancelled_pc.status_code == 200
    assert cancelled_pc.get_json()["request"]["status"] == "cancelled"

    created_phone = client.post(
        "/api/files/requests",
        headers=headers,
        json={"name": "phone.txt", "size": 4, "sha256": hashlib.sha256(b"data").hexdigest()},
    )
    assert created_phone.status_code == 200
    phone_request_id = created_phone.get_json()["request"]["request_id"]

    cancelled_phone = client.delete(
        f"/api/files/requests/{phone_request_id}",
        headers=headers,
    )
    assert cancelled_phone.status_code == 200
    assert cancelled_phone.get_json()["request"]["status"] == "cancelled"
