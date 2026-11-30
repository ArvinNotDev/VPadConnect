import threading
import time
from types import SimpleNamespace


def test_sampler_reports_metrics_and_first_network_sample_is_neutral(monkeypatch):
    import core.system_monitor as system_monitor

    class FakePsutil:
        sent = 0
        received = 0

        @classmethod
        def cpu_percent(cls, interval=None):
            return 24.5

        @classmethod
        def sensors_temperatures(cls, fahrenheit=False):
            return {"cpu": [SimpleNamespace(current=58.0)]}

        @classmethod
        def virtual_memory(cls):
            return SimpleNamespace(percent=45.0, used=450, total=1000)

        @classmethod
        def net_io_counters(cls, pernic=True):
            cls.sent += 1200
            cls.received += 2400
            return {"wifi": SimpleNamespace(bytes_sent=cls.sent, bytes_recv=cls.received)}

        @classmethod
        def sensors_battery(cls):
            return SimpleNamespace(percent=76.0, power_plugged=True)

    monkeypatch.setattr(system_monitor, "psutil", FakePsutil)
    monkeypatch.setattr(
        system_monitor.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0, stdout="NVIDIA GeForce, 20, 500, 8000, 55\n"
        ),
    )
    sampler = system_monitor.SystemMonitor()

    first = sampler.snapshot()
    second = sampler.snapshot()

    assert first["cpu"]["available"] is True
    assert first["cpu"]["percent"] == 24.5
    assert first["cpu"]["temperature_c"] == 58.0
    assert first["memory"]["used_bytes"] == 450
    assert first["network"]["available"] is False
    assert second["network"]["upload_bytes_s"] > 0
    assert second["network"]["download_bytes_s"] > second["network"]["upload_bytes_s"]
    assert second["gpu"]["memory_used_bytes"] == 500 * 1024 * 1024
    assert second["battery"]["charging"] is True
    assert second["fps"]["available"] is False


def test_monitor_sampler_runs_only_for_active_authenticated_consumers(tmp_path, monkeypatch):
    import core.system_monitor as system_monitor
    import core.web_remote as web_remote

    sampled = threading.Event()
    calls = []

    class FakeSampler:
        def snapshot(self):
            calls.append(time.monotonic())
            sampled.set()
            return {"cpu": {"available": True, "percent": 1}}

    monkeypatch.setattr(web_remote, "data_path", lambda *parts: tmp_path.joinpath(*parts))
    monkeypatch.setattr(system_monitor, "SystemMonitor", FakeSampler)
    server = web_remote.WebRemoteServer(object(), object(), object())
    session = {"uuid": "session", "closed": False, "monitor_active": False}
    server._sessions["token"] = session
    try:
        assert calls == []
        server._set_monitor_subscription("token", session, True)
        assert sampled.wait(2)
        server._set_monitor_subscription("token", session, False)
        worker = server._monitor_thread
        if worker is not None:
            worker.join(timeout=2)
        time.sleep(.05)
        assert len(calls) == 1
        assert server._monitor_thread is None
    finally:
        server.stop()
