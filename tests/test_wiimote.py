from core.wiimote import (
    WiiRemoteParser,
    WiiRemoteState,
    WIIMOTE_STATUS_POLL_INTERVAL_SECONDS,
    accelerometer_tilt_to_stick,
    build_generic_report,
    initialization_reports,
    hidapi_output_payload,
    is_wiimote_device,
    output_report,
    normalize_accelerometer,
    parse_accelerometer,
    parse_accelerometer_calibration,
    parse_button_word,
    parse_classic,
    parse_extension_id,
    parse_ir_points,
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
    assert not is_wiimote_device({"vendor_id": "0x057E", "product_id": "0x0330"})
    assert not is_wiimote_device({"vendor_id": 0x054C, "product_id": 0x0306})
    assert not is_wiimote_device({"vendor_id": 0x057E, "product_id": 0x9999})


def test_output_commands_have_expected_transaction_and_register_layout():
    assert set_report_mode() == bytes.fromhex("52120437")
    assert set_player_led(2) == bytes.fromhex("521120")
    assert set_rumble(True) == bytes.fromhex("521001")
    assert request_status_bytes() == bytes.fromhex("521500")
    assert read_register(0xA400FA, 6) == bytes.fromhex("521704A400FA0006")
    assert read_register(0x000016, 10) == bytes.fromhex("521700000016000A")
    assert read_register(0x000020, 10) == bytes.fromhex("521700000020000A")
    assert write_register(0xA400F0, b"\x55") == bytes.fromhex("521604A400F00155") + bytes(15)
    assert output_report(0x10, 0) == b"\x52\x10\x00"
    startup = initialization_reports()
    assert len(startup) == 11
    assert startup[1] == output_report(0x13, 0x06)
    assert startup[2] == output_report(0x1A, 0x06)
    assert startup[3] == write_register(0xB00030, b"\x01")
    assert startup[4] == write_register(0xB00000, bytes.fromhex("020000710100aa0064"))
    assert startup[5] == write_register(0xB0001A, bytes.fromhex("6303"))
    assert startup[6] == write_register(0xB00033, b"\x01")
    assert startup[7] == write_register(0xB00030, b"\x08")
    assert startup[8] == read_register(0x000016, 10)
    assert startup[9] == read_register(0x000020, 10)
    assert startup[10] == set_report_mode()
    assert [hidapi_output_payload(set_player_led(player)) for player in range(1, 5)] == [
        bytes.fromhex("1110"), bytes.fromhex("1120"),
        bytes.fromhex("1140"), bytes.fromhex("1180"),
    ]


def request_status_bytes():
    from core.wiimote import request_status
    return request_status()


def test_hidapi_output_payload_strips_bluetooth_hidp_header():
    assert hidapi_output_payload(output_report(0x11, 0x10)) == bytes.fromhex("1110")
    assert hidapi_output_payload(set_report_mode()) == bytes.fromhex("120437")
    assert hidapi_output_payload(write_register(0xA400F0, b"\x55")) == (
        write_register(0xA400F0, b"\x55")[1:]
    )


def test_core_buttons_and_accelerometer_decode_all_axis_lsb_bits():
    # Core button word: A, Plus and D-Pad Left.
    report = bytes((0x31, 0x19, 0x08, 0x80, 0x40, 0xC0))
    buttons = parse_button_word(report)
    assert buttons["a"] is True
    assert buttons["plus"] is True
    assert buttons["left"] is True
    assert parse_accelerometer(report) == {"x": 512, "y": 256, "z": 768}


def test_factory_accelerometer_calibration_decodes_and_normalizes_all_axes():
    calibration_bytes = bytes.fromhex("808080009A9A9A00") + bytes(2)
    calibration = parse_accelerometer_calibration(calibration_bytes)
    assert calibration == {
        "zero_g": {"x": 512, "y": 512, "z": 512},
        "one_g": {"x": 616, "y": 616, "z": 616},
    }
    normalized = normalize_accelerometer(
        {"x": 616, "y": 512, "z": 408}, calibration
    )
    assert normalized == {"x": 1.0, "y": 0.0, "z": -1.0}


def test_tilt_mapping_corrects_both_reversed_motion_axes():
    horizontal = accelerometer_tilt_to_stick({"x": 0.5, "y": 0.0, "z": 0.866})
    vertical = accelerometer_tilt_to_stick({"x": 0.0, "y": 0.5, "z": 0.866})
    assert horizontal[0] < 128
    assert vertical[1] > 128
    assert horizontal[1] == 128
    assert vertical[0] == 128


def test_nunchuk_stick_buttons_and_accelerometer_are_decoded():
    result = parse_nunchuk(bytes((128, 128, 64, 65, 66, 0b00101101)))
    assert result is not None
    assert result["left_stick"] == (128, 128)
    assert result["buttons"] == {"nunchuk_c": True, "nunchuk_z": False}
    assert result["accelerometer"] == {"x": 259, "y": 262, "z": 264}
    # Nunchuk raw Y is down-positive; XInput positive Y is up.
    up = parse_nunchuk(bytes((228, 27, 64, 65, 66, 0x00)))
    down = parse_nunchuk(bytes((35, 220, 64, 65, 66, 0x00)))
    assert up["left_stick"][0] > 128
    assert up["left_stick"][1] > 128
    assert down["left_stick"][0] < 128
    assert down["left_stick"][1] < 128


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
    assert parse_extension_id(bytes.fromhex("0000a6200005")) is None
    assert parse_extension_id(bytes.fromhex("000000000000")) is None


def test_ir_invalid_points_are_discarded_and_valid_points_are_kept():
    # Each packed pair is X1-low, Y1-low, high-bit byte, X2-low, Y2-low.
    payload = bytes((0x23, 0x34, 0x90, 0x56, 0x67, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF))
    points = parse_ir_points(payload)
    assert points == ((0x123, 0x234), (0x056, 0x067))


def test_status_report_reports_extension_and_battery():
    status = parse_status_report(bytes((0x20, 0, 0, 0x02, 0, 0, 0x80)))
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
    state, commands = parser.handle_report(bytes((0x20, 0, 0, 0x02, 0, 0, 0xFF)))
    assert state.extension_connected is True
    assert len(commands) == 4
    assert commands[0] == set_report_mode()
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
    state, _ = parser.handle_report(bytes((0x20, 0, 0, 0x02, 0, 0, 0xFF)))
    memory = bytes((0x21, 0, 0, 0x50, 0x00, 0xFA)) + bytes.fromhex("0000a4200000") + bytes(10)
    parser.handle_report(memory)
    report = bytes((0x37, 0, 0, 128, 128, 128)) + bytes(10) + bytes((120, 140, 64, 64, 64, 0x00))
    state, _ = parser.handle_report(report)
    assert state.extension == "nunchuk"
    assert state.left_stick == (128, 128)


def test_parser_accepts_factory_calibration_memory_response():
    parser = WiiRemoteParser()
    calibration_bytes = bytes.fromhex("808080009A9A9A00") + bytes(2)
    memory = bytes((0x21, 0, 0, 0x90, 0x00, 0x16)) + calibration_bytes
    state, _ = parser.handle_report(memory)
    assert state.accelerometer_calibrated is True
    assert parser.accelerometer_calibration["zero_g"]["x"] == 512
    assert parser.accelerometer_calibration["one_g"]["z"] == 616


def test_wiimote_settings_are_per_controller_and_factory_reset_clears_them(tmp_path):
    from core.settings import SettingsManager

    manager = SettingsManager(tmp_path / "settings.conf")
    manager.set_controller_wiimote_settings("wiimote-a", {
        "tilt_to_right_stick": True,
        "player_led": 4,
        "ir_x_min": 100,
        "ir_x_max": 900,
    })
    manager.set_controller_wiimote_settings("wiimote-b", {"ir_pointer_enabled": True})
    manager.save()

    assert manager.get_controller_wiimote_settings("wiimote-a")["tilt_to_right_stick"] is True
    assert manager.get_controller_wiimote_settings("wiimote-a")["player_led"] == 4
    assert not any(key.startswith("gyro_") for key in manager.get_controller_wiimote_settings("wiimote-a"))
    assert manager.get_controller_wiimote_settings("wiimote-b")["ir_pointer_enabled"] is True
    assert manager.get_controller_wiimote_settings("wiimote-a")["ir_pointer_enabled"] is False

    manager.reset_to_factory_defaults()
    assert manager.get_controller_wiimote_settings("wiimote-a")["tilt_to_right_stick"] is False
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
    state, commands = parser.handle_report(bytes((0x20, 0, 0, 0, 0, 0, 0xFF)))
    assert state.extension is None
    assert state.left_stick == (128, 128)
    assert commands == (set_report_mode(),)



def test_wiimote_status_polling_is_not_on_the_live_input_cadence():
    # Status reports reset continuous reporting, so they are housekeeping,
    # not a two-second part of the controller's live input path.
    assert WIIMOTE_STATUS_POLL_INTERVAL_SECONDS == 30.0
