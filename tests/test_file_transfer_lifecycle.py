"""Regression coverage for transfer lifecycle and content integrity."""
import hashlib
import threading

from core.web_remote import WebRemoteServer


def test_transfer_sha256_matches_streamed_file_contents(tmp_path):
    payload = (b"VPadConnect transfer integrity\x00" * 100_000) + "نام‌فایل".encode("utf-8")
    source = tmp_path / "report.bin"
    source.write_bytes(payload)

    assert WebRemoteServer._sha256_file(source) == hashlib.sha256(payload).hexdigest()


def test_expired_transfer_requests_are_terminal_and_old_history_is_pruned():
    server = object.__new__(WebRemoteServer)
    server._lock = threading.RLock()
    server._sessions = {}
    server.transfer_request_received = None
    server._transfer_requests = {
        "expired-request": {
            "request_id": "expired-request",
            "name": "report.pdf",
            "size": 123,
            "direction": "mobile_to_pc",
            "status": "waiting",
            "transferred": 0,
            "created_at": 1,
            "updated_at": 1,
            "token": "missing-session",
        },
        "old-terminal": {
            "request_id": "old-terminal",
            "name": "old.bin",
            "size": 10,
            "direction": "mobile_to_pc",
            "status": "complete",
            "transferred": 10,
            "created_at": 1,
            "updated_at": 1,
            "token": "missing-session",
        },
    }

    server._expire_transfer_requests()

    assert server._transfer_requests["expired-request"]["status"] == "expired"
    assert "old-terminal" not in server._transfer_requests
