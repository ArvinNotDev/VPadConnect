from core.wiimote import (
    WiiRemoteParser,
    WiiRemoteState,
    build_generic_report,
    initialization_reports,
    is_wiimote_device,
    output_report,
    parse_accelerometer,
    parse_button_word,
    parse_classic,
    parse_extension_id,
    parse_ir_points,
    parse_motionplus,
    parse_nunchuk,
    parse_status_report,
    read_register,
    set_player_led,
    set_report_mode,
    set_rumble,
    write_register,
)


def test_nintendo_windows_hid_discovery_is_vendor_and_product_scoped():
    assert is_wiimote_device({"vendor_id": 0x057E, "product_id": 0x0306})
    assert is_wiimote_device({"vendor_id": "0x057E", "product_id": "0x0330"})
    assert not is_wiimote_device({"vendor_id": 0x054C, "product_id": 0x0306})
    assert not is_wiimote_device({"vendor_id": 0x057E, "product_id": 0x9999})


def test_output_commands_have_expected_transaction_and_register_layout():
    assert set_report_mode() == bytes.fromhex("52120437")
    assert set_player_led(2) == bytes.fromhex("521120")
    assert set_rumble(True) == bytes.fromhex("521001")
    assert request_status_bytes() == bytes.fromhex("521500")
    assert read_register(0xA400FA, 6) == bytes.fromhex("521700A400FA0006")
    assert write_register(0xA400F0, b"\x55") == bytes.fromhex("521604A400F00155") + bytes(15)
    assert output_report(0x10, 0) == b"\x52\x10\x00"
    assert len(initialization_reports()) >= 8


def request_status_bytes():
    from core.wiimote import request_status
    return request_status()


def test_core_buttons_and_accelerometer_decode_all_axis_lsb_bits():
    # Core button word: A, Plus and D-Pad Left.
    report = bytes((0x31, 0x19, 0x08, 0x80, 0x40, 0xC0))
    buttons = parse_button_word(report)
    assert buttons["a"] is True
    assert buttons["plus"] is True
    assert buttons["left"] is True
    assert parse_accelerometer(report) == {"x": 512, "y": 256, "z": 768}


def test_nunchuk_stick_buttons_and_accelerometer_are_decoded():
    result = parse_nunchuk(bytes((128, 128, 64, 65, 66, 0b00101101)))
    assert result is not None
    assert result["left_stick"] == (128, 128)
    assert result["buttons"] == {"nunchuk_c": True, "nunchuk_z": False}
    assert result["accelerometer"] == {"x": 259, "y": 262, "z": 264}


def test_classic_controller_and_pro_compatible_six_byte_payload():
    raw = bytes((0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF))
    released = parse_classic(raw)
    assert released["buttons"]["a"] is False
    assert released["buttons"]["plus"] is False
    assert released["left_stick"] == (1020, 1020) or released["left_stick"] == (255, 255)
    assert released["right_stick"] == (255, 255)
    pressed = parse_classic(bytes((0x00, 0x00, 0x00, 0x00, 0x00, 0x00)))
    assert pressed["buttons"]["a"] is True
    assert pressed["buttons"]["b"] is True
    assert pressed["buttons"]["zl"] is True
    assert pressed["left_trigger"] == 0


def test_extension_signatures_identify_supported_devices_only():
    assert parse_extension_id(bytes.fromhex("0000a4200000")) == "nunchuk"
    assert parse_extension_id(bytes.fromhex("0000a4200101")) == "classic"
    assert parse_extension_id(bytes.fromhex("0000a6200005")) == "motionplus"
    assert parse_extension_id(bytes.fromhex("000000000000")) is None


def test_motionplus_gyro_frames_are_decoded_and_extension_frames_ignored():
    report = bytes((0, 0, 0, 0x00, 0x00, 0x82))
    result = parse_motionplus(report)
    assert result is not None
    assert result["raw"] == (0, 0, 8192)
    assert result["rates_dps"][2] == 0
    assert parse_motionplus(bytes((0, 0, 0, 0, 0, 0))) is None


def test_ir_invalid_points_are_discarded_and_valid_points_are_kept():
    payload = bytes((0x20, 0x30, 0x00, 0x40, 0x50, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF))
    points = parse_ir_points(payload)
    assert len(points) == 2
    assert (0x20, 0x30) in points
    assert (0x40, 0x50) in points


def test_status_report_reports_extension_and_battery():
    status = parse_status_report(bytes((0x20, 0, 0, 0x02, 0x80)))
    assert status["extension_connected"] is True
    assert status["battery_percent"] in (50, 51)
    assert status["low_battery"] is False


def test_parser_handles_short_and_unknown_reports_without_crashing():
    parser = WiiRemoteParser()
    for payload in (b"", b"\x20", b"\x21", b"\x30", b"\x99" + bytes(8)):
        state, commands = parser.handle_report(payload)
        assert isinstance(state, WiiRemoteState)
        assert isinstance(commands, tuple)


def test_parser_requests_extension_id_when_status_reports_insertion():
    parser = WiiRemoteParser()
    state, commands = parser.handle_report(bytes((0x20, 0, 0, 0x02, 0xFF)))
    assert state.extension_connected is True
    assert len(commands) == 3
    assert commands[-1] == read_register(0xA400FA, 6)


def test_classic_and_nunchuk_states_build_compatible_generic_input_reports():
    state = WiiRemoteState(
        buttons={"a": True, "nunchuk_z": True, "up": True},
        left_stick=(200, 80),
        right_stick=(160, 96),
        left_trigger=40,
    )
    report = build_generic_report(state)
    assert report[2:8] == bytes((200, 80, 160, 96, 40, 0))
    assert report[8] & 0x01
    assert report[9] & 0x40
    assert report[12] == 0


def test_wiimote_parser_applies_nunchuk_center_calibration_and_deadzone():
    parser = WiiRemoteParser()
    parser.configure_settings({
        "nunchuk_stick_x_center": 120,
        "nunchuk_stick_y_center": 140,
        "nunchuk_deadzone": 0.15,
    })
    state, _ = parser.handle_report(bytes((0x20, 0, 0, 0x02, 0xFF)))
    memory = bytes((0x21, 0, 0, 0, 0x00, 0xFA)) + bytes.fromhex("0000a4200000") + bytes(10)
    parser.handle_report(memory)
    report = bytes((0x37, 0, 0, 128, 128, 128)) + bytes(10) + bytes((120, 140, 64, 64, 64, 0x00))
    state, _ = parser.handle_report(report)
    assert state.extension == "nunchuk"
    assert state.left_stick == (128, 128)


def test_motion_processor_integrates_gyro_calibrates_and_recenters():
    from core.wiimote import WiiMotionProcessor

    processor = WiiMotionProcessor()
    for _ in range(20):
        processor.update({"rates_dps": (0.0, 0.0, 2.0)}, 0.01, deadzone_dps=0.0, smoothing=0.0)
    assert processor.calibrate() is True
    processor.update({"rates_dps": (0.0, 0.0, 12.0)}, 0.02, deadzone_dps=0.0, smoothing=0.0)
    before = processor.to_stick()
    assert before[0] > 128
    processor.recenter()
    assert processor.to_stick() == (128, 128)


def test_wiimote_settings_are_per_controller_and_factory_reset_clears_them(tmp_path):
    from core.settings import SettingsManager

    manager = SettingsManager(tmp_path / "settings.conf")
    manager.set_controller_wiimote_settings("wiimote-a", {
        "gyro_to_right_stick": True,
        "gyro_sensitivity": 2.5,
        "ir_x_min": 100,
        "ir_x_max": 900,
    })
    manager.set_controller_wiimote_settings("wiimote-b", {"ir_pointer_enabled": True})
    manager.save()

    assert manager.get_controller_wiimote_settings("wiimote-a")["gyro_to_right_stick"] is True
    assert manager.get_controller_wiimote_settings("wiimote-a")["gyro_sensitivity"] == 2.5
    assert manager.get_controller_wiimote_settings("wiimote-b")["ir_pointer_enabled"] is True
    assert manager.get_controller_wiimote_settings("wiimote-a")["ir_pointer_enabled"] is False

    manager.reset_to_factory_defaults()
    assert manager.get_controller_wiimote_settings("wiimote-a")["gyro_to_right_stick"] is False
    assert not any(section.startswith("wiimote_") for section in manager.config.sections())


def test_wii_remote_default_profile_maps_remote_and_extension_buttons():
    from core.input_layout import default_controller_layout, load_controller_profile, resolve_x360_button_states

    profile = load_controller_profile("WiiRemote")
    layout = default_controller_layout(profile)
    state = WiiRemoteState(buttons={
        "a": True, "minus": True, "nunchuk_c": True,
        "classic_l": True, "zl": True, "up": True,
    })
    report = build_generic_report(state)
    assert len(report) == 13
    source_states = {
        name: bool(report[cfg["byte"]] & int(cfg["mask"], 16))
        for name, cfg in profile["buttons"].items()
    }
    source_states.update({"dpad_up": report[12] == 0})
    mapped = resolve_x360_button_states(source_states, layout)
    assert mapped["a"] is True
    assert mapped["back"] is True
    assert mapped["lb"] is True
    assert mapped["l3"] is True


def test_status_extension_removal_resets_cached_extension_and_restarts_core_mode():
    parser = WiiRemoteParser()
    parser.state.extension = "nunchuk"
    parser.state.extension_connected = True
    parser.state.motionplus_available = True
    state, commands = parser.handle_report(bytes((0x20, 0, 0, 0, 0xFF)))
    assert state.extension is None
    assert state.motionplus_available is False
    assert state.left_stick == (128, 128)
    assert commands == (set_report_mode(),)
