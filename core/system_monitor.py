"""Opt-in PC metric sampler used only while an authenticated client subscribes."""
from __future__ import annotations

import csv
import io
import platform
import subprocess
import threading
import time
from typing import Any

try:
    import psutil
except ImportError:  # The UI reports metrics unavailable if the optional runtime is missing.
    psutil = None


class SystemMonitor:
    """Collect a compact snapshot on demand; this object has no polling thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_network: tuple[float, int, int] | None = None
        if psutil is not None:
            try:
                psutil.cpu_percent(interval=None)
            except Exception:
                pass

    def snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        result: dict[str, Any] = {
            "timestamp": int(time.time()),
            "cpu": {"available": False, "name": platform.processor() or platform.machine(),
                    "percent": None, "temperature_c": None},
            "memory": {"available": False, "percent": None, "used_bytes": None, "total_bytes": None},
            "network": {"available": False, "upload_bytes_s": None, "download_bytes_s": None},
            "gpu": {"available": False, "name": None, "percent": None, "memory_used_bytes": None,
                    "memory_total_bytes": None, "temperature_c": None},
            "battery": {"available": False, "percent": None, "charging": None},
            "fps": {"available": False, "reason": "No reliable system-wide FPS source is available."},
        }
        if psutil is not None:
            try:
                result["cpu"].update(available=True, percent=round(float(psutil.cpu_percent(interval=None)), 1))
                temps = psutil.sensors_temperatures(fahrenheit=False) or {}
                values = []
                for group, sensors in temps.items():
                    for sensor in sensors:
                        label = f"{group} {getattr(sensor, 'label', '')}".casefold()
                        current = getattr(sensor, "current", None)
                        if (current is not None
                                and any(tag in label for tag in ("cpu", "core", "package", "tctl", "tdie"))):
                            value = float(current)
                            if -20 <= value <= 150:
                                values.append(value)
                if values:
                    result["cpu"]["temperature_c"] = round(max(values), 1)
            except Exception:
                pass
            try:
                memory = psutil.virtual_memory()
                result["memory"] = {
                    "available": True, "percent": round(float(memory.percent), 1),
                    "used_bytes": int(memory.used), "total_bytes": int(memory.total),
                }
            except Exception:
                pass
            try:
                counters = psutil.net_io_counters(pernic=True)
                sent = sum(int(item.bytes_sent) for item in counters.values())
                received = sum(int(item.bytes_recv) for item in counters.values())
                with self._lock:
                    previous = self._last_network
                    self._last_network = (now, sent, received)
                if previous is not None:
                    elapsed = max(0.1, now - previous[0])
                    result["network"] = {
                        "available": True,
                        "upload_bytes_s": max(0, int((sent - previous[1]) / elapsed)),
                        "download_bytes_s": max(0, int((received - previous[2]) / elapsed)),
                    }
            except Exception:
                pass
            try:
                battery = psutil.sensors_battery()
                if battery is not None and battery.percent is not None:
                    result["battery"] = {
                        "available": True, "percent": round(float(battery.percent), 1),
                        "charging": bool(battery.power_plugged),
                    }
            except Exception:
                pass
        result["gpu"] = self._gpu_snapshot()
        return result

    @staticmethod
    def _gpu_snapshot() -> dict[str, Any]:
        unavailable = {
            "available": False, "name": None, "percent": None,
            "memory_used_bytes": None, "memory_total_bytes": None,
            "temperature_c": None,
        }
        try:
            process = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=0.8, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if process.returncode != 0:
                return unavailable
            row = next(csv.reader(io.StringIO(process.stdout)), None)
            if row is None or len(row) < 5:
                return unavailable
            name, utilization, used, total, temperature = (part.strip() for part in row[:5])
            return {
                "available": True,
                "name": name[:96] or "NVIDIA GPU",
                "percent": float(utilization) if utilization not in ("", "N/A") else None,
                "memory_used_bytes": int(float(used) * 1024 * 1024) if used not in ("", "N/A") else None,
                "memory_total_bytes": int(float(total) * 1024 * 1024) if total not in ("", "N/A") else None,
                "temperature_c": float(temperature) if temperature not in ("", "N/A") else None,
            }
        except (OSError, subprocess.SubprocessError, ValueError, StopIteration):
            return unavailable
