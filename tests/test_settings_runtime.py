from __future__ import annotations

import configparser

from core.settings import SettingsManager


def test_reduced_motion_setting_defaults_false_and_round_trips(tmp_path):
    settings = SettingsManager.__new__(SettingsManager)
    settings.path = tmp_path / "settings.conf"
    settings.config = configparser.ConfigParser()

    assert settings.get_ui_reduced_motion() is False
    assert settings.get_ui_accent_color() == "blue"
    assert settings.get_ui_density() == "comfortable"
    assert settings.get_ui_high_contrast() is False
    settings.set_ui_reduced_motion(True)
    settings.set_ui_accent_color("violet")
    settings.set_ui_density("compact")
    settings.set_ui_high_contrast(True)
    assert settings.get_ui_reduced_motion() is True
    assert settings.get_ui_accent_color() == "violet"
    assert settings.get_ui_density() == "compact"
    assert settings.get_ui_high_contrast() is True
    settings.save()

    restored = SettingsManager.__new__(SettingsManager)
    restored.path = settings.path
    restored.config = configparser.ConfigParser()
    restored.config.read(restored.path, encoding="utf-8")
    assert restored.get_ui_reduced_motion() is True
    assert restored.get_ui_accent_color() == "violet"
    assert restored.get_ui_density() == "compact"
    assert restored.get_ui_high_contrast() is True


def test_normalize_adds_reduced_motion_to_older_settings_files(tmp_path):
    settings = SettingsManager.__new__(SettingsManager)
    settings.path = tmp_path / "settings.conf"
    settings.config = configparser.ConfigParser()
    settings.config["device"] = {}
    settings.config["ui"] = {"language": "eng", "theme": "dark"}
    settings.config["developer"] = {}

    settings.normalize()

    assert settings.config.getboolean("ui", "reduced_motion") is False
    assert settings.config.get("ui", "accent_color") == "blue"
    assert settings.config.get("ui", "density") == "comfortable"
    assert settings.config.getboolean("ui", "high_contrast") is False
    assert settings.path.exists()


def test_mouse_deadzone_is_bounded_and_persisted(tmp_path):
    settings = SettingsManager.__new__(SettingsManager)
    settings.path = tmp_path / "settings.conf"
    settings.config = configparser.ConfigParser()
    settings.config["device"] = {}

    assert settings.get_mouse_deadzone() == 0.10
    settings.set_mouse_deadzone(0.27)
    assert settings.get_mouse_deadzone() == 0.27
    settings.set_mouse_deadzone(0.90)
    assert settings.get_mouse_deadzone() == 0.50
    settings.set_mouse_deadzone(-0.1)
    assert settings.get_mouse_deadzone() == 0.0

    settings.set_mouse_deadzone(0.22)
    settings.save()
    restored = SettingsManager.__new__(SettingsManager)
    restored.path = settings.path
    restored.config = configparser.ConfigParser()
    restored.config.read(restored.path, encoding="utf-8")
    assert restored.get_mouse_deadzone() == 0.22



def test_full_reset_restores_factory_defaults_and_removes_controller_overrides(tmp_path):
    settings = SettingsManager.__new__(SettingsManager)
    settings.path = tmp_path / "settings.conf"
    settings.config = configparser.ConfigParser()
    controller_id = "controller123"
    settings.config["device"] = {"mouse_mode": "true", "mouse_sensitivity": "3.5"}
    settings.config["ui"] = {"theme": "light"}
    settings.config["startup"] = {"auto_start_control_server": "true"}
    settings.config["developer"] = {"debug": "true"}
    settings.config[settings._touchpad_section(controller_id)] = {"sensitivity": "2.0"}
    settings.config[settings._gyro_section(controller_id)] = {"enabled": "true"}
    settings.config[settings._lightbar_section(controller_id)] = {"enabled": "true"}
    settings.config[settings._controller_layout_section(controller_id)] = {"layout": "{}"}
    settings.config["profile"] = {"active": "Custom"}

    settings.reset_to_factory_defaults()

    assert settings.config.sections() == ["device", "startup", "ui", "developer"]
    assert settings.get_mouse_mode() is False
    assert settings.get_mouse_sensitivity() == 1.0
    assert settings.get_deadzones() == (0.1, 0.1)
    assert settings.get_auto_start_control_server() is False
    assert settings.get_ui_theme() == "dark"
    assert settings.get_ui_reduced_motion() is False
    assert settings.get_ui_accent_color() == "blue"
    assert settings.get_ui_density() == "comfortable"
    assert settings.get_ui_high_contrast() is False
    assert settings.get_developer_debug() is False
    assert settings.get_active_profile() == ""
    assert settings.get_controller_touchpad_settings(controller_id)["sensitivity"] == 0.4
    assert settings.get_controller_gyro_settings(controller_id)["sensitivity"] == 0.4
    assert settings.get_controller_lightbar_settings(controller_id)["enabled"] is False
    assert settings.get_controller_layout_settings(controller_id) == {}

    restored = SettingsManager.__new__(SettingsManager)
    restored.path = settings.path
    restored.config = configparser.ConfigParser()
    restored.config.read(restored.path, encoding="utf-8")
    assert restored.get_mouse_mode() is False
    assert restored.get_auto_start_control_server() is False



def test_ui_appearance_settings_reject_unknown_values(tmp_path):
    settings = SettingsManager.__new__(SettingsManager)
    settings.path = tmp_path / "settings.conf"
    settings.config = configparser.ConfigParser()
    settings.config["ui"] = {
        "accent_color": "neon",
        "density": "spacious",
        "high_contrast": "invalid",
    }

    settings.normalize()

    assert settings.get_ui_accent_color() == "blue"
    assert settings.get_ui_density() == "comfortable"
    assert settings.get_ui_high_contrast() is False
