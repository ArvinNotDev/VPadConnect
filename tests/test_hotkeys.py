import json

from core.utils.hotkeys import Hotkey


def test_clear_all_hotkeys_removes_custom_mappings_and_persists_empty_defaults(tmp_path):
    path = tmp_path / "settings" / "hotkeys.json"
    manager = Hotkey(str(path))

    saved, _message = manager.set_hotkey([True] + [False] * 13, "volume up")
    assert saved is True
    assert manager.keys

    manager.clear_all_hotkeys()

    assert manager.keys == {}
    assert json.loads(path.read_text(encoding="utf-8")) == {}
