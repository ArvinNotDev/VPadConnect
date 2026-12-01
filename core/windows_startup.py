"""Current-user Windows logon integration for the desktop application."""
from __future__ import annotations

import os
import sys
import ctypes
from ctypes import wintypes

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "VPadConnect"
_MUTEX_NAME = r"Local\VPadConnect.Desktop.SingleInstance"
_instance_mutex_handle = None


def _command() -> str:
    if getattr(sys, "frozen", False):
        executable = sys.executable
        arguments = []
    else:
        executable = sys.executable
        arguments = [os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "main.py"))]
    return " ".join('"' + item.replace('"', '\\"') + '"' for item in [executable, *arguments])


def is_enabled() -> bool:
    """Return whether the current Windows user has the VPadConnect Run value."""
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, VALUE_NAME)
        return isinstance(value, str) and value.casefold() == _command().casefold()
    except FileNotFoundError:
        return False


def set_enabled(enabled: bool) -> None:
    """Register or remove a per-user startup entry without elevation."""
    if os.name != "nt":
        raise OSError("Windows startup integration is available only on Windows.")
    import winreg

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, _command())
        else:
            try:
                current, _kind = winreg.QueryValueEx(key, VALUE_NAME)
            except FileNotFoundError:
                return
            # The product value name is stable; avoid deleting a value another
            # installation may have placed there if it does not match ours.
            if isinstance(current, str) and current.casefold() == _command().casefold():
                winreg.DeleteValue(key, VALUE_NAME)


def _create_instance_mutex() -> bool:
    """Keep one named mutex handle alive for this desktop process."""
    global _instance_mutex_handle
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not handle:
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return False
    _instance_mutex_handle = handle
    return True


def acquire_single_instance() -> bool:
    """Return false when another VPadConnect desktop process already owns the session."""
    if os.name != "nt":
        return True
    try:
        return _create_instance_mutex()
    except (AttributeError, OSError):
        # A mutex failure should not prevent the app from starting.
        return True
