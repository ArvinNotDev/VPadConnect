import json

import pytest

from core.controller_layouts import (
    ControllerLayoutError,
    default_controller_layout,
    load_controller_layouts,
    save_controller_layout,
    validate_controller_layout,
)


def test_shared_layout_round_trips_with_normalized_controls(tmp_path):
    path = tmp_path / "layouts.json"
    layout = default_controller_layout("Test Controller")

    saved = save_controller_layout(layout, path)
    loaded = load_controller_layouts(path)

    assert saved["schema_version"] == 1
    assert loaded == [saved]
    assert all(0 <= item["x"] <= 1 and 0 <= item["y"] <= 1 for item in loaded[0]["controls"])
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == 1


def test_layout_validator_rejects_out_of_canvas_and_wrong_action_type():
    outside = default_controller_layout()
    outside["controls"][0]["x"] = .9
    with pytest.raises(ControllerLayoutError, match="outside"):
        validate_controller_layout(outside)

    wrong_mapping = default_controller_layout()
    wrong_mapping["controls"][0]["action"] = "A"
    with pytest.raises(ControllerLayoutError, match="mapping"):
        validate_controller_layout(wrong_mapping)


def test_imported_layouts_replace_by_id_and_reject_future_versions(tmp_path):
    path = tmp_path / "layouts.json"
    layout = default_controller_layout("First")
    save_controller_layout(layout, path)
    changed = dict(layout, name="Renamed")
    save_controller_layout(changed, path)

    assert [item["name"] for item in load_controller_layouts(path)] == ["Renamed"]
    with pytest.raises(ControllerLayoutError, match="schema"):
        validate_controller_layout(dict(layout, schema_version=2))


def test_unsupported_layout_properties_are_rejected_instead_of_dropped():
    layout = default_controller_layout()
    layout["vendor_extension"] = {"custom": True}
    with pytest.raises(ControllerLayoutError, match="discard data"):
        validate_controller_layout(layout)

    layout = default_controller_layout()
    layout["controls"][0]["vendor_setting"] = 3
    with pytest.raises(ControllerLayoutError, match="discard data"):
        validate_controller_layout(layout)

    layout = default_controller_layout()
    layout["canvas"] = {"width": 800, "height": 600}
    with pytest.raises(ControllerLayoutError, match="change its coordinates"):
        validate_controller_layout(layout)


def test_guide_button_is_supported_by_the_shared_mapping_schema():
    layout = default_controller_layout()
    button = next(control for control in layout["controls"] if control["type"] == "button")
    button["action"] = "GUIDE"
    button["label"] = "GUIDE"

    assert validate_controller_layout(layout)["controls"][2]["action"] == "GUIDE"



def test_reset_controller_layouts_removes_custom_layout_library(tmp_path):
    from core.controller_layouts import reset_controller_layouts

    path = tmp_path / "controller_layouts.json"
    save_controller_layout(default_controller_layout("Custom layout"), path)
    assert load_controller_layouts(path)[0]["name"] == "Custom layout"

    reset_controller_layouts(path)

    assert not path.exists()
    assert load_controller_layouts(path)[0]["name"] == "My Controller"
