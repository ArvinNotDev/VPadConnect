"""Stable Windows AppUserModelID registration for VPadConnect source launches.

Installed builds get their Start Menu identity from the Inno Setup installer.
A source launch uses the same identity and the ordinary "VPadConnect" shortcut
name, so Windows Notification Center never exposes a development-only label.
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
import uuid
from ctypes import wintypes
from pathlib import Path

logger = logging.getLogger("vpadconnect.windows_app_identity")

APP_USER_MODEL_ID = "ArvinNotDev.VPadConnect"

_CLSID_SHELL_LINK = "00021401-0000-0000-C000-000000000046"
_IID_SHELL_LINK_W = "000214F9-0000-0000-C000-000000000046"
_IID_PROPERTY_STORE = "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"
_IID_PERSIST_FILE = "0000010B-0000-0000-C000-000000000046"
_PKEY_APP_USER_MODEL_ID = "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"
_RPC_E_CHANGED_MODE = ctypes.c_long(0x80010106).value
_COINIT_APARTMENTTHREADED = 0x2
_CLSCTX_INPROC_SERVER = 0x1
_VT_LPWSTR = 31


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def parse(cls, value: str) -> "_GUID":
        return cls.from_buffer_copy(uuid.UUID(value).bytes_le)


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PROPVARIANT_UNION(ctypes.Union):
    _fields_ = [
        ("pointer", ctypes.c_void_p),
        ("storage", ctypes.c_ubyte * 16),
    ]


class _PROPVARIANT(ctypes.Structure):
    _anonymous_ = ("value",)
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("value", _PROPVARIANT_UNION),
    ]


def _check_hresult(result: int, operation: str) -> None:
    if result < 0:
        raise OSError(
            f"{operation} failed with HRESULT 0x{result & 0xFFFFFFFF:08X}"
        )


def _com_method(interface, index: int, result_type, *argument_types):
    vtable = ctypes.cast(
        interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
    ).contents
    function_type = ctypes.WINFUNCTYPE(
        result_type, ctypes.c_void_p, *argument_types
    )
    return function_type(vtable[index])


def _query_interface(source, interface_id: str):
    interface = ctypes.c_void_p()
    iid = _GUID.parse(interface_id)
    query = _com_method(
        source,
        0,
        ctypes.c_long,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    )
    _check_hresult(
        query(source, ctypes.byref(iid), ctypes.byref(interface)),
        "QueryInterface",
    )
    return interface


def _release_interface(interface) -> None:
    if interface:
        try:
            _com_method(interface, 2, wintypes.ULONG)(interface)
        except Exception:
            logger.debug("Could not release a Shell COM interface", exc_info=True)


def _write_shell_link(
    *,
    shortcut_path: Path,
    target_path: Path,
    arguments: str,
    working_directory: Path,
    icon_path: Path | None,
) -> bool:
    """Create a Start Menu shortcut with the VPadConnect notification identity."""
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long

    init_result = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
    if init_result < 0 and init_result != _RPC_E_CHANGED_MODE:
        _check_hresult(init_result, "CoInitializeEx")
    uninitialize_com = init_result in (0, 1)

    shell_link = ctypes.c_void_p()
    property_store = ctypes.c_void_p()
    persist_file = ctypes.c_void_p()
    try:
        clsid = _GUID.parse(_CLSID_SHELL_LINK)
        shell_link_iid = _GUID.parse(_IID_SHELL_LINK_W)
        _check_hresult(
            ole32.CoCreateInstance(
                ctypes.byref(clsid),
                None,
                _CLSCTX_INPROC_SERVER,
                ctypes.byref(shell_link_iid),
                ctypes.byref(shell_link),
            ),
            "CoCreateInstance(CLSID_ShellLink)",
        )

        setters = (
            (20, (ctypes.c_wchar_p,), (str(target_path),), "IShellLinkW.SetPath"),
            (11, (ctypes.c_wchar_p,), (arguments,), "IShellLinkW.SetArguments"),
            (9, (ctypes.c_wchar_p,), (str(working_directory),),
             "IShellLinkW.SetWorkingDirectory"),
            (7, (ctypes.c_wchar_p,), ("VPadConnect Controller and Remote Companion",),
             "IShellLinkW.SetDescription"),
        )
        for index, argument_types, values, operation in setters:
            setter = _com_method(shell_link, index, ctypes.c_long, *argument_types)
            _check_hresult(setter(shell_link, *values), operation)

        if icon_path is not None:
            set_icon = _com_method(
                shell_link, 17, ctypes.c_long, ctypes.c_wchar_p, ctypes.c_int
            )
            _check_hresult(
                set_icon(shell_link, str(icon_path), 0),
                "IShellLinkW.SetIconLocation",
            )

        property_store = _query_interface(shell_link, _IID_PROPERTY_STORE)
        property_key = _PROPERTYKEY(_GUID.parse(_PKEY_APP_USER_MODEL_ID), 5)
        app_id_buffer = ctypes.create_unicode_buffer(APP_USER_MODEL_ID)
        app_id_value = _PROPVARIANT()
        app_id_value.vt = _VT_LPWSTR
        app_id_value.pointer = ctypes.cast(app_id_buffer, ctypes.c_void_p).value

        set_value = _com_method(
            property_store,
            6,
            ctypes.c_long,
            ctypes.POINTER(_PROPERTYKEY),
            ctypes.POINTER(_PROPVARIANT),
        )
        _check_hresult(
            set_value(
                property_store,
                ctypes.byref(property_key),
                ctypes.byref(app_id_value),
            ),
            "IPropertyStore.SetValue(System.AppUserModel.ID)",
        )
        commit = _com_method(property_store, 7, ctypes.c_long)
        _check_hresult(commit(property_store), "IPropertyStore.Commit")

        persist_file = _query_interface(shell_link, _IID_PERSIST_FILE)
        save = _com_method(
            persist_file, 6, ctypes.c_long, ctypes.c_wchar_p, wintypes.BOOL
        )
        _check_hresult(
            save(persist_file, str(shortcut_path), True),
            "IPersistFile.Save",
        )
        return True
    finally:
        _release_interface(persist_file)
        _release_interface(property_store)
        _release_interface(shell_link)
        if uninitialize_com:
            ole32.CoUninitialize()


def _start_menu_programs() -> tuple[Path, Path]:
    roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    common = Path(
        os.environ.get("PROGRAMDATA")
        or Path.home() / "AppData" / "Local"
    )
    relative = Path("Microsoft") / "Windows" / "Start Menu" / "Programs"
    return roaming / relative, common / relative


def ensure_source_notification_shortcut() -> bool:
    """Use the production VPadConnect identity for an ordinary Python source run.

    Never creates a "(Development)" entry. If the installer already registered
    VPadConnect in either Start Menu scope, reuse that shortcut instead of
    adding a duplicate. A legacy source shortcut with the old development
    suffix is removed after the normal identity is available.
    """
    if sys.platform != "win32" or getattr(sys, "frozen", False):
        return False

    source_root = Path(__file__).resolve().parents[1]
    entry_point = source_root / "main.py"
    if not entry_point.is_file():
        logger.warning("Cannot register source notifications: main.py was not found")
        return False

    user_programs, common_programs = _start_menu_programs()
    user_shortcut = user_programs / "VPadConnect.lnk"
    common_shortcut = common_programs / "VPadConnect.lnk"
    legacy_shortcut = user_programs / "VPadConnect (Development).lnk"

    try:
        user_programs.mkdir(parents=True, exist_ok=True)
        if common_shortcut.is_file() or user_shortcut.is_file():
            legacy_shortcut.unlink(missing_ok=True)
            return True

        icon_path = source_root / "ui" / "assets" / "vpadconnect-icon.ico"
        created = _write_shell_link(
            shortcut_path=user_shortcut,
            target_path=Path(sys.executable).resolve(),
            arguments=subprocess.list2cmdline([str(entry_point)]),
            working_directory=source_root,
            icon_path=icon_path if icon_path.is_file() else None,
        )
        if not created:
            return False

        legacy_shortcut.unlink(missing_ok=True)
        logger.info("Registered the VPadConnect source notification identity.")
        return True
    except Exception:
        logger.exception(
            "Could not register the VPadConnect notification identity for source runs."
        )
        return False
