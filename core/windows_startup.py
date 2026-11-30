"""Current-user Windows logon integration for the desktop application."""
from __future__ import annotations

import os
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "VPadConnect"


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
