import pytest
from core.remote_actions import (
    DEFAULT_REMOTE_PERMISSIONS,
    PERMISSION_SCHEMA_VERSION,
    RemoteActionSession,
    remote_capabilities,
)


def _request(action, payload=None, request_id="req_01"):
    return {"protocol_version": 1, "request_id": request_id, "action": action, "payload": payload or {}}


def test_remote_permissions_keep_sensitive_companion_features_opt_in():
    legacy_permissions = {
        "keyboard", "media", "clipboard", "app_launch", "presentation", "power"
    }
    companion_permissions = {
        "clipboard_sync", "notifications", "phone_status", "file_transfer"
    }
    assert all(DEFAULT_REMOTE_PERMISSIONS[name] is True for name in legacy_permissions)
    assert all(DEFAULT_REMOTE_PERMISSIONS[name] is False for name in companion_permissions)

    capabilities = remote_capabilities()
    assert capabilities["pc_status"] is True
    assert all(capabilities[name] is True for name in legacy_permissions)
    assert all(capabilities[name] is False for name in companion_permissions)


def test_status_is_available_and_reports_real_machine_values():
    result = RemoteActionSession().execute(_request("pc_status"), DEFAULT_REMOTE_PERMISSIONS)
    assert result["computer_name"]
    assert result["operating_system"]
    assert result["capabilities"]["pc_status"] is True
    assert "volume_level" not in result


def test_permission_denied_before_adapter_runs():
    called = []
    with pytest.raises(PermissionError):
        RemoteActionSession().execute(
            _request("clipboard_set", {"text": "do not copy"}),
            dict(DEFAULT_REMOTE_PERMISSIONS, clipboard=False),
            adapters={"clipboard_set": lambda payload: called.append(payload)},
        )
    assert called == []


def test_allowlisted_action_uses_adapter_for_testability():
    seen = []
    result = RemoteActionSession().execute(
        _request("media", {"command": "mute"}),
        dict(DEFAULT_REMOTE_PERMISSIONS, media=True),
        adapters={"media": lambda payload: seen.append(payload["command"]) or {"done": True}},
    )
    assert result == {"done": True}
    assert seen == ["mute"]


def test_invalid_request_fails_before_adapter_runs():
    with pytest.raises(ValueError):
        RemoteActionSession().execute(
            _request("launch_app", {"app": "powershell"}),
            DEFAULT_REMOTE_PERMISSIONS,
            adapters={"launch_app": lambda payload: {"launched": True}},
        )


def test_legacy_permission_file_migrates_to_current_defaults_once(tmp_path):
    import json
    from core.remote_actions import load_remote_permissions, save_remote_permissions

    path = tmp_path / "remote_permissions.json"
    path.write_text(
        json.dumps({name: False for name in DEFAULT_REMOTE_PERMISSIONS}),
        encoding="utf-8",
    )

    migrated = load_remote_permissions(path)
    assert migrated == DEFAULT_REMOTE_PERMISSIONS
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == PERMISSION_SCHEMA_VERSION

    save_remote_permissions({"keyboard": False}, path)
    restored = load_remote_permissions(path)
    expected = dict(DEFAULT_REMOTE_PERMISSIONS, keyboard=False)
    assert restored == expected


def test_permissions_persist_atomically_and_invalid_values_use_defaults(tmp_path):
    from core.remote_actions import load_remote_permissions, save_remote_permissions
    path = tmp_path / "remote_permissions.json"
    save_remote_permissions({"power": False, "clipboard": "yes"}, path)
    restored = load_remote_permissions(path)
    assert restored["power"] is False
    assert restored["clipboard"] is True
    assert restored["keyboard"] is True

def test_device_permissions_are_isolated_and_persisted(tmp_path, monkeypatch):
    import core.remote_actions as remote_actions
    from core.remote_actions import (
        DEFAULT_REMOTE_PERMISSIONS,
        load_device_remote_permissions,
        save_device_remote_permissions,
    )

    monkeypatch.setattr(
        remote_actions, "load_remote_permissions",
        lambda: dict(DEFAULT_REMOTE_PERMISSIONS),
    )
    path = tmp_path / "remote_device_permissions.json"
    phone_a = "a" * 32
    phone_b = "b" * 32
    updated_a = dict(DEFAULT_REMOTE_PERMISSIONS, keyboard=False, power=False, screen_view=True)

    save_device_remote_permissions(phone_a, updated_a, path)
    restored_a = load_device_remote_permissions(phone_a, path)
    restored_b = load_device_remote_permissions(phone_b, path)

    assert restored_a == dict(DEFAULT_REMOTE_PERMISSIONS, keyboard=False, power=False)
    assert restored_b == DEFAULT_REMOTE_PERMISSIONS
    assert load_device_remote_permissions(phone_a, path)["keyboard"] is False


def test_device_permission_store_rejects_invalid_identity(tmp_path, monkeypatch):
    import core.remote_actions as remote_actions
    from core.remote_actions import (
        DEFAULT_REMOTE_PERMISSIONS,
        load_device_remote_permissions,
        save_device_remote_permissions,
    )

    monkeypatch.setattr(
        remote_actions, "load_remote_permissions",
        lambda: dict(DEFAULT_REMOTE_PERMISSIONS),
    )
    path = tmp_path / "remote_device_permissions.json"
    assert load_device_remote_permissions("invalid", path) == DEFAULT_REMOTE_PERMISSIONS
    with pytest.raises(ValueError):
        save_device_remote_permissions("invalid", {"keyboard": False}, path)

def test_multiline_keyboard_text_uses_paste_and_restores_clipboard(monkeypatch):
    import sys
    from types import SimpleNamespace
    import core.remote_actions as remote_actions

    clipboard = {"value": "pre-existing clipboard"}
    fake_clipboard = SimpleNamespace(
        paste=lambda: clipboard["value"],
        copy=lambda value: clipboard.__setitem__("value", value),
    )
    calls = []
    monkeypatch.setitem(sys.modules, "pyperclip", fake_clipboard)
    monkeypatch.setattr(
        remote_actions, "_keyboard_call",
        lambda method, value: calls.append((method, value)),
    )
    monkeypatch.setattr(remote_actions.time, "sleep", lambda _seconds: None)

    remote_actions._write_keyboard_text("first line\nsecond line")

    assert calls == [("send", "ctrl+v")]
    assert clipboard["value"] == "pre-existing clipboard"


def test_single_line_keyboard_text_keeps_direct_typing(monkeypatch):
    import core.remote_actions as remote_actions

    calls = []
    monkeypatch.setattr(
        remote_actions, "_keyboard_call",
        lambda method, value: calls.append((method, value)),
    )

    remote_actions._write_keyboard_text("hello")

    assert calls == [("write", "hello")]



def test_reset_remote_permissions_restores_defaults_and_removes_device_overrides(tmp_path):
    import json
    from core.remote_actions import (
        reset_remote_permissions,
        save_device_remote_permissions,
        save_remote_permissions,
    )

    global_path = tmp_path / "remote_permissions.json"
    device_path = tmp_path / "remote_device_permissions.json"
    phone_id = "a" * 32
    save_remote_permissions({"keyboard": False}, global_path)
    save_device_remote_permissions(phone_id, {"power": False}, device_path)

    reset_remote_permissions(global_path, device_path)

    stored = json.loads(global_path.read_text(encoding="utf-8"))
    assert stored["schema_version"] == PERMISSION_SCHEMA_VERSION
    assert {name: stored[name] for name in DEFAULT_REMOTE_PERMISSIONS} == DEFAULT_REMOTE_PERMISSIONS
    assert not device_path.exists()
