"""Explicit, narrowly scoped Windows Firewall access for LAN discovery."""
from __future__ import annotations

import base64
import ctypes
import os
import shutil
import subprocess
from ctypes import wintypes

RULE_NAME = "VPadConnect-LAN-Discovery-UDP-8766"
RULE_DISPLAY_NAME = "VPadConnect LAN discovery (UDP 8766)"
RULE_GROUP = "VPadConnect"
DISCOVERY_PORT = 8766
_EXECUTABLE = os.path.abspath(__import__("sys").executable)
_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SEE_MASK_NO_CONSOLE = 0x00008000


class FirewallIntegrationError(RuntimeError):
    pass


class FirewallAccessCancelled(FirewallIntegrationError):
    pass


def _powershell_path() -> str:
    path = shutil.which("powershell.exe") or shutil.which("powershell")
    if path:
        return path
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def _encoded_script(script: str) -> str:
    return base64.b64encode(script.encode("utf-16le")).decode("ascii")


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HANDLE),
        ("dwHotKey", wintypes.DWORD),
        ("hIcon", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def _run_elevated(script: str) -> None:
    """Run only a caller-supplied firewall operation after an explicit UAC prompt."""
    if os.name != "nt":
        raise FirewallIntegrationError("Windows Firewall integration is available only on Windows.")
    powershell = _powershell_path()
    parameters = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand " + _encoded_script(script)
    if _is_admin():
        try:
            result = subprocess.run(
                [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-EncodedCommand", _encoded_script(script)],
                capture_output=True, text=True, timeout=20, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise FirewallIntegrationError(f"Could not update the discovery firewall rule: {exc}") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "PowerShell reported an error.").strip()
            raise FirewallIntegrationError(f"Could not update the discovery firewall rule: {detail}")
        return

    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    # PowerShell is a console application. Keep its window hidden even when
    # ShellExecuteEx launches it elevated; the separate UAC consent prompt
    # remains visible to the user.
    info.fMask = _SEE_MASK_NOCLOSEPROCESS | _SEE_MASK_NO_CONSOLE
    info.lpVerb = "runas"
    info.lpFile = powershell
    info.lpParameters = parameters
    info.nShow = 0  # Keep the helper hidden; Windows still displays the UAC consent prompt.
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfo)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == 1223:  # ERROR_CANCELLED
            raise FirewallAccessCancelled("The Windows Firewall change was cancelled. Discovery remains available where the network permits it.")
        raise FirewallIntegrationError(f"Windows could not start the elevated firewall helper (error {error}).")

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        wait = kernel32.WaitForSingleObject(info.hProcess, 30000)
        if wait != 0:  # WAIT_OBJECT_0
            raise FirewallIntegrationError("The firewall helper did not finish within 30 seconds.")
        exit_code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(exit_code)):
            raise FirewallIntegrationError("Windows could not verify the firewall helper result.")
        if exit_code.value != 0:
            raise FirewallIntegrationError("Windows could not apply the requested discovery firewall rule.")
    finally:
        if info.hProcess:
            kernel32.CloseHandle(info.hProcess)


def _query_script() -> str:
    name = RULE_NAME.replace("'", "''")
    display = RULE_DISPLAY_NAME.replace("'", "''")
    group = RULE_GROUP.replace("'", "''")
    executable = _EXECUTABLE.replace("'", "''")
    return f"""
try {{
$ErrorActionPreference = 'Stop'
$r = Get-NetFirewallRule -Name '{name}' -ErrorAction SilentlyContinue
if ($null -eq $r) {{ exit 1 }}
if (@($r).Count -ne 1) {{ exit 2 }}
$p = $r | Get-NetFirewallPortFilter
$a = $r | Get-NetFirewallAddressFilter
$app = $r | Get-NetFirewallApplicationFilter
if ($r.DisplayName -ceq '{display}' -and $r.Group -ceq '{group}' -and
    $r.Enabled -eq 'True' -and $r.Direction -eq 'Inbound' -and
    $r.Action -eq 'Allow' -and $r.Profile -eq 'Private' -and
    ([string]$p.Protocol -in @('UDP', '17')) -and $p.LocalPort -eq '{DISCOVERY_PORT}' -and
    $a.RemoteAddress -contains 'LocalSubnet' -and $app.Program -ieq '{executable}') {{ exit 0 }}
exit 2
}} catch {{ exit 3 }}
"""


def is_lan_discovery_enabled() -> bool:
    """Return true only when the owned rule has the required narrow scope."""
    if os.name != "nt":
        return False
    try:
        result = subprocess.run(
            [_powershell_path(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-EncodedCommand", _encoded_script(_query_script())],
            capture_output=True, text=True, timeout=8, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FirewallIntegrationError(f"Could not check the discovery firewall rule: {exc}") from exc
    if result.returncode not in (0, 1, 2):
        detail = (result.stderr or "").strip()
        raise FirewallIntegrationError(detail or "Could not query Windows Firewall.")
    return result.returncode == 0


def _owned_rule_preamble() -> str:
    name = RULE_NAME.replace("'", "''")
    display = RULE_DISPLAY_NAME.replace("'", "''")
    group = RULE_GROUP.replace("'", "''")
    return f"""
$ErrorActionPreference = 'Stop'
$r = Get-NetFirewallRule -Name '{name}' -ErrorAction SilentlyContinue
if ($null -ne $r -and ($r.DisplayName -cne '{display}' -or $r.Group -cne '{group}')) {{
    throw 'A different firewall rule already uses the VPadConnect rule identifier.'
}}
"""


def set_lan_discovery_enabled(enabled: bool) -> None:
    """Create or remove only the uniquely named VPadConnect UDP discovery rule."""
    if os.name != "nt":
        raise FirewallIntegrationError("Windows Firewall integration is available only on Windows.")
    name = RULE_NAME.replace("'", "''")
    display = RULE_DISPLAY_NAME.replace("'", "''")
    group = RULE_GROUP.replace("'", "''")
    executable = _EXECUTABLE.replace("'", "''")
    if enabled:
        script = _owned_rule_preamble() + f"""
if ($null -ne $r) {{ Remove-NetFirewallRule -InputObject $r }}
New-NetFirewallRule -Name '{name}' -DisplayName '{display}' -Group '{group}' `
    -Direction Inbound -Action Allow -Protocol UDP -LocalPort {DISCOVERY_PORT} `
    -Profile Private -RemoteAddress LocalSubnet -Program '{executable}' `
    -EdgeTraversalPolicy Block -Enabled True -ErrorAction Stop | Out-Null
"""
    else:
        script = _owned_rule_preamble() + "if ($null -ne $r) { Remove-NetFirewallRule -InputObject $r }\n"
    _run_elevated(script)
    current = is_lan_discovery_enabled()
    if current != bool(enabled):
        raise FirewallIntegrationError("Windows Firewall did not confirm the requested discovery rule state.")
