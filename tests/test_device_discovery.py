import json
import socket
import threading
import time


def test_udp_discovery_returns_stable_id_and_pinned_identity(tmp_path, monkeypatch):
    import core.web_remote as web_remote

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("0.0.0.0", 0))
        discovery_port = probe.getsockname()[1]
    monkeypatch.setattr(web_remote, "DISCOVERY_PORT", discovery_port)
    monkeypatch.setattr(web_remote, "data_path", lambda *parts: tmp_path.joinpath(*parts))
    server = web_remote.WebRemoteServer(object(), object(), object())
    server.fingerprint = "A" * 64
    server.port = 8765
    worker = threading.Thread(target=server._serve_discovery, daemon=True)
    worker.start()
    request = json.dumps({
        "service": web_remote.DISCOVERY_SERVICE,
        "nonce": "0123456789abcdef0123456789abcdef",
    }).encode("utf-8")
    response = None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(.12)
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and response is None:
                client.sendto(request, ("127.0.0.1", discovery_port))
                try:
                    packet, _address = client.recvfrom(1024)
                    response = json.loads(packet.decode("utf-8"))
                except socket.timeout:
                    continue
        assert response is not None
        assert response["nonce"] == "0123456789abcdef0123456789abcdef"
        assert response["pc_id"] == server.device_id
        assert response["fingerprint"] == "a" * 64
        assert response["host"] == "127.0.0.1"
    finally:
        server._stop_event.set()
        worker.join(timeout=2)
    assert not worker.is_alive()
