import json


def test_pair_reconnect_and_unpair_use_persisted_token_hash(tmp_path, monkeypatch):
    import core.mapper
    import core.web_remote as web_remote

    class FakeMapper:
        emulator = None

        def __init__(self, *_args, **_kwargs):
            pass

        def reset_gamepad(self):
            pass

        def release_mouse_buttons(self):
            pass

        def shutdown(self):
            pass

    monkeypatch.setattr(web_remote, "data_path", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr(web_remote, "is_vigem_installed", lambda: False)
    monkeypatch.setattr(core.mapper, "Phone_mapper", FakeMapper)
    server = web_remote.WebRemoteServer(object(), object(), object())
    client = server.app.test_client()
    try:
        server.pairing_code = "123456"
        server.pairing_deadline = web_remote.time.monotonic() + 60
        device_id = "a" * 32
        paired = client.post("/api/pair", json={
            "code": "123456", "name": "Test phone", "device_id": device_id,
        })
        assert paired.status_code == 200
        credentials = paired.get_json()
        assert credentials["pc_id"] == server.device_id
        assert credentials["device_id"] == device_id

        stored = server._trusted_devices_path.read_text(encoding="utf-8")
        assert credentials["resume_token"] not in stored
        assert json.loads(stored)["devices"][device_id]["token_hash"]

        reconnect = client.post(
            "/api/reconnect",
            headers={"Authorization": f"Bearer {credentials['resume_token']}"},
            json={"device_id": device_id},
        )
        assert reconnect.status_code == 200
        assert reconnect.get_json()["token"] != credentials["token"]

        unpaired = client.post(
            "/api/unpair",
            headers={"Authorization": f"Bearer {credentials['resume_token']}"},
            json={"device_id": device_id},
        )
        assert unpaired.status_code == 200
        assert server._trusted_devices() == {}
        rejected = client.post(
            "/api/reconnect",
            headers={"Authorization": f"Bearer {credentials['resume_token']}"},
            json={"device_id": device_id},
        )
        assert rejected.status_code == 401
    finally:
        server.stop()


def test_desktop_can_revoke_an_offline_device_without_its_token(tmp_path, monkeypatch):
    import core.web_remote as web_remote

    monkeypatch.setattr(web_remote, "data_path", lambda *parts: tmp_path.joinpath(*parts))
    server = web_remote.WebRemoteServer(object(), object(), object())
    device_id = "b" * 32
    server._save_trusted_device(device_id, "resume-token-with-enough-entropy-123456", "Offline phone")

    snapshot = server.trusted_devices_snapshot()
    assert snapshot == [{"device_id": device_id, "name": "Offline phone", "connected": False}]
    assert server.revoke_trusted_device(device_id) is True
    assert server.trusted_devices_snapshot() == []
    assert server.revoke_trusted_device(device_id) is False
