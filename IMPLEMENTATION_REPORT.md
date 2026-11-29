# VPadConnect Mobile — Final Engineering Pass

## Completed work

Continued from `fix/flutter-mobile-controls-mainline` at base commit `e368e2ea823cdd863490b589e2c76d4fd24255e4`. The Android runner is now part of the source tree, so local and CI builds use the same package and native motion bridge. The Windows backend and Web Companion files were left unchanged.

Confirmed issues and fixes:

- Both motion screens inferred display rotation from portrait/landscape, collapsing the physical 180° and second landscape rotations. Android now reports the actual `Surface` rotation (0°, 90°, 180°, 270°); Air Mouse applies the matching browser axis/sign transforms.
- Driving used the raw accelerometer. It now subscribes to Android's fused `TYPE_GRAVITY` sensor while the feature and Gaming page are active, and recenters when the display rotates. The transmitted left-stick byte is covered for neutral, left, and right at all four rotations.
- The 720×280 landscape controller overflowed the D-pad and face-button columns. A compact landscape control layout now fits; widget tests cover 844×390 and 720×280.
- Shooter triggers now normalize to digital 0/255 and reset on every preset change. Driving labels and analog trigger indicators identify BRAKE and THROTTLE; standard/driving values stay 0–255.
- The native touchpad handlers are tested for one left click per tap, two-finger right click, scroll without pointer movement, double-tap-and-hold drag, and cancellation release. A pre-existing Material ink warning on touchpad settings was fixed.
- Reconnect now fails promptly when a socket closes before `ready`, uses exponential retry until a connection has stayed up for 15 seconds, and returns to pairing on terminal session errors. While WSS is unavailable, a single pinned HTTPS request at a time posts a bare `/api/state` snapshot with Bearer authentication, capped at 20 requests/second. Relative mouse deltas are consumed once and dropped on failure. WSS reconnect continues independently.
- The service keeps fractional mouse deltas and coalesces continuous state with an 8 ms one-shot timer; button and trigger changes still flush immediately. No physical latency or throughput improvement is claimed.

## Air Mouse mapping

Android supplies gyro X/Y/Z in radians per second. The native client converts radians to degrees, maps physical Z to horizontal and physical X to vertical, then rotates the pair into screen coordinates:

| Android display rotation | Horizontal | Vertical |
| --- | --- | --- |
| 0° | `-gyroZ` | `-gyroX` |
| 90° | `-gyroX` | `gyroZ` |
| 180° | `gyroZ` | `gyroX` |
| 270° | `gyroX` | `-gyroZ` |

The existing One Euro filter, velocity acceleration curve, 1°/s stationary dead zone, median bias calibration, and fractional integration are preserved. Automated tests verify conversion and each rotation. Raw sensor frequency, sensor-to-WebSocket delay, and physical pointer direction were not measured because no Android device was connected.

## Validation results

- `flutter pub get`: attempted; the configured network denied pub.dev access. `flutter pub get --offline`: passed using the local package cache and generated the committed lockfile.
- Dart formatting: changed Dart files formatted successfully.
- `flutter analyze`: passed, no issues.
- `flutter test`: passed, all 25 tests after the final follow-up pass.
- `flutter build apk --release`: passed locally; APK is approximately 65.2 MB.
- APK inspection: package ID `com.arvinnotdev.vpadconnect_mobile`, minimum Android API 24, version `0.1.0`; `apksigner verify --verbose --print-certs` passed with APK Signature Scheme v2.
- `node tests/test_web_frontend.cjs`: passed, 35 tests.
- `python -m pytest -q`: 177 passed, 2 failed. The failures are in existing DualSense code outside this change: `tests/test_dualsense_gyro.py::DualSenseMotionTests::test_enabled_gyro_replaces_only_horizontal_steering_value` (test fixture lacks `Mapper.controller_type`) and `tests/test_dualsense_lightbar.py::test_battery_colors_are_temporary_and_charging_returns_to_saved_color` (expected `(34, 197, 94)`, actual `(0, 255, 0)`). No backend changes were made to address them.
- `adb devices -l`: no device was attached. Installation, camera permission prompts, physical Air Mouse signs, Driving in portrait/landscape, and actual on-phone touchpad gestures were not physically verified.

## Android and signing

Tracked Android project files set app ID `com.arvinnotdev.vpadconnect_mobile`, app name `VPadConnect Mobile`, minimum API 24, INTERNET and CAMERA permissions, and native method/event channels for display rotation and fused gravity. Cleartext traffic is not enabled. The local release APK is signed with Flutter's standard Android debug key because no private release key was configured. It is suitable for local sideload testing; store distribution requires a private release signing configuration kept outside the repository.

## Files changed or added

- `.github/workflows/flutter-mobile.yml`
- `.gitignore`
- `IMPLEMENTATION_REPORT.md`
- `mobile_app/README.md`
- `mobile_app/android/` (Gradle runner, manifests, styles, launcher icons, MainActivity, wrapper)
- `mobile_app/lib/core/display_motion_service.dart`
- `mobile_app/lib/core/motion_axis_mapper.dart`
- `mobile_app/lib/core/trigger_value.dart`
- `mobile_app/lib/screens/app_shell.dart`
- `mobile_app/lib/screens/gamepad_view.dart`
- `mobile_app/lib/screens/touchpad_view.dart`
- `mobile_app/lib/services/remote_input_service.dart`
- `mobile_app/pubspec.lock`
- `mobile_app/test/gamepad_layout_test.dart`
- `mobile_app/test/motion_axis_mapper_test.dart`
- `mobile_app/test/touchpad_gesture_test.dart`

The user's pre-existing `config/settings.conf` change and unrelated untracked files were preserved and excluded from the implementation commit and APK packaging.

## Remaining device checks

Connect a physical Android phone and verify pointer direction independently on both axes at each display rotation, Driving left/right tilt in portrait and both landscape rotations, trigger progress while pressing, all laptop touchpad gestures, Wi-Fi loss and recovery, background/resume, and installation from the generated APK. These physical checks are required before claiming handset sensor calibration or perceived latency is validated.

## Additional final pass — November 29, 2026

The current source includes a follow-up correction based on the requested physical-axis behavior. Android gyro Z now drives the native Air Mouse's natural-screen horizontal axis, and gyro X drives its vertical axis; Android Y is no longer used as either pointer axis. The logical pair is rotated through 0°, 90°, 180°, and 270° using quarter-turn coordinate transforms. Tests cover axis selection, signs, degree conversion, and all four rotations. Driving's gravity projection was also corrected for the opposite signs used by Android display rotations 90° and 270°; the existing sensitivity, calibration, deadzone, and filtering remain in place. These mappings are software-tested only: no Android device was connected, so physical signs and perceived response are still unverified.

Touchpad gestures now claim their pointer sequences inside the touch surface while leaving the rest of its page scrollable. The analog stick surface uses the same capture recognizer. The native gesture handling waits until the second tap is released before emitting its click, starts double-tap drag only after movement crosses the threshold, emits a release edge between rapid clicks, preserves two-finger right-click/scroll separation, and releases mouse buttons on pointer cancellation. A Mouse Focus control enlarges the pad and hides secondary controls while keeping top-level exit available. Widget tests cover the gesture outputs, parent-scroll capture, Focus enter/exit, and cancellation.

Current validation:

- `dart format` — passed for changed Dart sources and tests.
- `flutter analyze` — passed with no issues.
- `flutter test` — 25 tests passed on the final pass.
- `flutter build apk --release` — passed locally from this working source; the release APK was produced at `mobile_app/build/app/outputs/flutter-apk/app-release.apk` (about 65.3 MB). This is not yet a build from a final `main` commit.
- `node --check ui/web/static/app.js` and `node --test tests/test_web_frontend.cjs` — passed; 35 tests.
- `python -m pytest -q tests/test_web_remote.py tests/test_remote_protocol.py tests/test_remote_security.py tests/test_remote_actions.py` — passed; 43 tests.
- Full `python -m pytest -q` — 177 passed and 2 pre-existing failures, in `tests/test_dualsense_gyro.py::DualSenseMotionTests::test_enabled_gyro_replaces_only_horizontal_steering_value` (fixture lacks `Mapper.controller_type`) and `tests/test_dualsense_lightbar.py::test_battery_colors_are_temporary_and_charging_returns_to_saved_color` (expects `(34, 197, 94)`, code returns `(0, 255, 0)`). Neither area was modified in this pass.
- `adb devices -l` — no attached device; installation and physical sensor/gesture checks remain pending.
- `scripts/build_installer.ps1` — passed on the current working source; PyInstaller 6.11.1 and Inno Setup 6.7.4 produced `dist/VPadConnect-Setup.exe` (89,375,377 bytes), version `0.2.1.4`, SHA-256 `B70C09984DCF9C2C86F341FDF47C468C459D33EB4052918B7D07119DAD9A8451`. The installer is an x64 Inno Setup package and is unsigned. It must be rebuilt after the final merge to satisfy exact-main provenance.
- GitHub Release — not published. Physical Android verification and the Windows installer are outstanding, so the release cannot truthfully meet the requested acceptance criteria.

The release artifact still needs to be rebuilt after integration into `main`, and both APK and Windows installer checksums, version metadata, final commit SHA, release URLs, and remote synchronization must be recorded only after those operations succeed. No physical-device behavior, Windows installer, release publication, or shutdown is claimed.
