# VPadConnect Vita Edition

VPadConnect Vita is a native C++17 VitaSDK companion for the existing Windows Web Companion server. It polls the Vita controller and both touch panels locally, then sends one bounded combined gamepad/mouse state over an authenticated TLS WebSocket. ViGEmBus and the existing Phone_mapper remain responsible for Windows Xbox 360 emulation.

## Build in WSL2

Install VitaSDK, CMake, Ninja or Make, OpenSSL VitaSDK libraries, and a host C++17 compiler. The maintained SDK configuration used for the release build is:

```sh
export VITASDK="$HOME/vitasdk"
export PATH="$VITASDK/bin:$PATH"
./vita_client/build.sh
```

The script performs a Release cross-build and packages a VPK at `dist/VPadConnect-Vita.vpk`. The application uses Title ID `VPCV00001`. Portable input logic tests run with:

```sh
bash vita_client/tests/run_tests.sh
python3 -m pytest -q tests/test_web_remote.py tests/test_remote_protocol.py tests/test_remote_mouse.py tests/test_remote_security.py
```

## Pair and connect

1. Start VPadConnect on Windows and open Web Companion. Keep the PC and Vita on the same trusted Wi-Fi network.
2. In the Vita app, choose **Pair with a PC**. Use D-pad Up/Down to select a field and press **X** to enter its character wheel. Use D-pad Up/Down to choose a character and press **X** to add it; **Square** deletes the last character, **Triangle** clears the field, and **Circle** finishes editing. Use the numeric wheel for the port and six-digit pairing code. Enter the PC LAN address, Web Companion port (8765 by default), and pairing code shown by the desktop app.
3. Select **Start**. The Vita reads `/api/info`, compares the presented certificate SHA-256 with the server's advertised fingerprint, pins that fingerprint, and only then submits the pairing code and device ID to `/api/pair`.
4. The paired session and fingerprint are stored under `ux0:data/VPadConnect/profile.ini`. The app authenticates to `/api/stream`, sends the same three-second JSON ping/pong heartbeat used by the existing Flutter and browser clients, validates PC responses, and reconnects with bounded exponential backoff. The stream reader handles OpenSSL-buffered data, native WebSocket Ping/Pong/Close frames, and temporary read timeouts separately. An expired session asks for pairing again.

Use VitaShell to copy `VPadConnect-Vita.vpk` to the Vita, select the VPK in VitaShell, and confirm installation. Launch the VPadConnect Vita bubble from LiveArea.

## Controls and settings

Cross/Circle/Square/Triangle map to A/B/X/Y. Physical L/R map to LB/RB, Select/Start map to BACK/START, and the D-pad maps directly. Both analog sticks are normalized to 0 to 255 around 128 with configurable deadzone, sensitivity, and per-axis inversion. The Settings page remaps the physical button destinations and selects rear-zone actions, rear zone split, rear-touch mouse mode, and tap-to-click.

The default left and right rear touch zones map to binary L2 and R2. Adjust the configurable zone split in Settings. Rear touch can alternatively control mouse movement while the front panel remains active. Rear touch reports expose positions; reported force is not used as analog trigger intensity. Rear touch can also be assigned GUIDE, L3, R3, or off. The two zones are sampled independently from the front panel.

The **Immersive touchpad** page uses front touch for relative mouse movement, two-finger scrolling, and optional tap-to-click. Cross/Circle/Square hold left/right/middle mouse buttons. Front touch and rear triggers continue to be sampled while either stick or button is held. Touch input on other screens is reserved for UI navigation.

The **Controller diagnostics** page shows live button, stick, and trigger state. Start selects a page action; Circle returns to Home. Holding Select+Start+L+R exits the app.

## Combined mode and compatibility

The Vita sends `mode: "combined"` with the existing `buttons`, `analog`, `joystick`, and `mouse` snapshot fields. The desktop server validates the same bounds as existing clients, applies gamepad and mouse paths together, and releases the outgoing path when switching between legacy gamepad, legacy mouse, and combined sessions. Existing browser and Flutter clients retain their previous modes.

## Troubleshooting and limits

- Pairing fails: verify the PC address/port, pairing code, Windows private-network firewall prompt, and same Wi-Fi network.
- Certificate mismatch: stop and re-pair after confirming the desktop identity. The app will not send the pairing code when certificate verification fails.
- Session expired: return to Pairing and pair again.
- No Xbox controller: confirm ViGEmBus is installed and available in the desktop app. Mouse streaming remains part of the same authenticated session.
- Rear triggers are binary touch zones because Vita rear force reports are not relied on for calibrated analog pressure.
- An unexpected stream loss keeps the session resumable for 90 seconds, then the desktop removes an inactive client automatically. The existing explicit disconnect endpoint still removes a client immediately; Vita app shutdown calls it as well. Physical device behavior, Wi-Fi reliability, and game compatibility require testing on a real Vita; they are not validated by cross-compilation.

## Manual acceptance checklist

- Install the VPK in VitaShell and launch it from LiveArea.
- Pair to the Windows Web Companion and confirm the secure status.
- Hold Cross while moving both sticks; verify the Xbox state stays active.
- Hold left and right rear zones while moving the front touch surface; verify L2, R2, and mouse movement coexist.
- Test mouse click, two-finger scroll, disconnect/reconnect, and exit/relaunch persistence.
