from types import SimpleNamespace
import ctypes


def test_discovery_rule_is_private_local_subnet_and_executable_scoped(monkeypatch):
    from core import windows_firewall

    scripts = []
    monkeypatch.setattr(windows_firewall, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(windows_firewall, "_run_elevated", scripts.append)
    monkeypatch.setattr(windows_firewall, "is_lan_discovery_enabled", lambda: True)

    windows_firewall.set_lan_discovery_enabled(True)

    script = scripts[0]
    assert "-Direction Inbound" in script
    assert "-Action Allow" in script
    assert "-Protocol UDP -LocalPort 8766" in script
    assert "-Profile Private" in script
    assert "-RemoteAddress LocalSubnet" in script
    assert f"-Program '{windows_firewall._EXECUTABLE}'" in script
    assert windows_firewall.RULE_NAME in script
    assert windows_firewall.RULE_GROUP in script
    assert "Public" not in script


def test_disabling_discovery_removes_only_the_owned_rule(monkeypatch):
    from core import windows_firewall

    scripts = []
    monkeypatch.setattr(windows_firewall, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(windows_firewall, "_run_elevated", scripts.append)
    monkeypatch.setattr(windows_firewall, "is_lan_discovery_enabled", lambda: False)

    windows_firewall.set_lan_discovery_enabled(False)

    script = scripts[0]
    assert f"Get-NetFirewallRule -Name '{windows_firewall.RULE_NAME}'" in script
    assert f"$r.DisplayName -cne '{windows_firewall.RULE_DISPLAY_NAME}'" in script
    assert f"$r.Group -cne '{windows_firewall.RULE_GROUP}'" in script
    assert "Remove-NetFirewallRule -InputObject $r" in script
    assert "Remove-NetFirewallRule -Name" not in script


def test_single_instance_gate_stays_platform_scoped(monkeypatch):
    from core import windows_startup

    monkeypatch.setattr(windows_startup, "os", SimpleNamespace(name="posix"))
    assert windows_startup.acquire_single_instance() is True

    monkeypatch.setattr(windows_startup, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(windows_startup, "_create_instance_mutex", lambda: False)
    assert windows_startup.acquire_single_instance() is False


def test_elevated_firewall_helper_does_not_create_a_console(monkeypatch):
    from core import windows_firewall

    captured = {}

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    def launch(info_pointer):
        info = ctypes.cast(
            info_pointer,
            ctypes.POINTER(windows_firewall._ShellExecuteInfo),
        ).contents
        captured["mask"] = int(info.fMask)
        captured["show"] = int(info.nShow)
        info.hProcess = 123
        return True

    def get_exit_code(_handle, exit_code_pointer):
        ctypes.cast(
            exit_code_pointer,
            ctypes.POINTER(windows_firewall.wintypes.DWORD),
        ).contents.value = 0
        return True

    shell32 = SimpleNamespace(ShellExecuteExW=FakeFunction(launch))
    kernel32 = SimpleNamespace(
        WaitForSingleObject=FakeFunction(lambda *_args: 0),
        GetExitCodeProcess=FakeFunction(get_exit_code),
        CloseHandle=FakeFunction(lambda *_args: True),
    )
    monkeypatch.setattr(windows_firewall, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(windows_firewall, "_is_admin", lambda: False)
    monkeypatch.setattr(windows_firewall, "_powershell_path", lambda: "powershell.exe")
    monkeypatch.setattr(
        windows_firewall.ctypes,
        "WinDLL",
        lambda name, **_kwargs: shell32 if name == "shell32" else kernel32,
        raising=False,
    )

    windows_firewall._run_elevated("exit 0")

    assert captured["mask"] & windows_firewall._SEE_MASK_NOCLOSEPROCESS
    assert captured["mask"] & windows_firewall._SEE_MASK_NO_CONSOLE
    assert captured["show"] == 0
