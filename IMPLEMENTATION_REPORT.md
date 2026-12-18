# VPadConnect Mobile — Final Engineering Pass

## Remote Companion background and sharing branch — 2026-12-17

This section documents the additional work on `feature/remote-companion-background-sync`. The earlier mobile engineering report follows as historical context.

### Implemented

- **Two-way file transfer:** consent-based authenticated HTTPS requests use the paired certificate pin, five-minute inactivity expiry, explicit cancellation, collision-safe filenames, streamed SHA-256 verification, and idempotent completion. Android uploads stream directly from `PlatformFile`, including SAF `content://` URIs that do not expose a local path. Downloads use a temporary file, verify size and hash, then commit to the selected Android destination. The desktop File Transfer workspace includes an Explorer-style File Manager modal, progress, history, cancellation and asynchronous folder listing. No artificial application-level file-size ceiling is imposed; available storage, HTTP infrastructure and filesystem limits still apply.
- **Two-way text clipboard synchronization:** opt-in on Android and permission-gated per trusted device on Windows. The desktop samples its clipboard only while an authorized device is subscribed. SHA-256 content digests suppress echo loops. Android only reads the phone clipboard while foregrounded; this is a platform privacy restriction, not a missing background timer.
- **Notification mirroring:** Android's system-bound Kotlin `VPadNotificationListenerService` forwards notification title/text/package to the paired Windows desktop only after Android Notification Access and the desktop's separate `notifications` permission are enabled. The Manifest limits the service with `BIND_NOTIFICATION_LISTENER_SERVICE` and `exported=false`. Kotlin tracks `onListenerConnected`/`onListenerDisconnected`, requests a system rebind, parses BigText, text lines, and MessagingStyle messages (the latter only on API 30+), and sends off the system callback thread through a bounded worker with one transient retry. The Info screen distinguishes system permission from the listener's actual connected state and exposes a repair action. Ongoing, group-summary, and VPadConnect's own notifications are ignored.
- **Phone battery reporting:** the Android foreground service posts battery percentage and charging state once per minute while both sides have enabled the feature. Windows shows the latest percentage and charging indicator in the connected-device list.
- **Background connection lifecycle:** the Dart WebSocket and its heartbeat/reconnect timers are not closed by the Flutter app's pause/background callback. The Android `connectedDevice` foreground service displays an ongoing notification, holds partial CPU and Wi-Fi locks, and exposes Disconnect, Gamepad, and PC Remote actions. Tapping the notification body opens the app. The Android 13+ `POST_NOTIFICATIONS` permission prompt is guarded so it is not repeated on every connection-state update; the grant is rechecked when returning from Settings. The service state is only marked started after the native bridge confirms success.
- **Credential handling:** active PC host/session token/TLS fingerprint are encrypted with AES-GCM using an Android Keystore key. Legacy plaintext credential preferences are removed on the next service start. The notification Disconnect action is handled directly by the native foreground service and calls the existing authenticated `/api/disconnect` endpoint before clearing credentials; task removal uses the same server-side disconnect path.
- Added focused backend tests for opt-in defaults, permission checks, phone status, mirrored notifications, transfer filename validation, and phone-to-PC / PC-to-phone file transfer.

### Background and Android platform boundaries

The active WebSocket remains owned by the Flutter `RemoteInputService`; the native foreground service does not implement a second competing WebSocket. This avoids replacing the authenticated input stream when Android moves the Activity to the background. Under ordinary background use, the foreground service and locks help keep the app process and network active while the Dart heartbeat/reconnect loop continues.

No Android API can guarantee a permanent WebSocket through Force Stop, device shutdown/reboot, process termination, Doze/vendor battery restrictions, Wi-Fi loss, or a server shutdown. If Android kills the app process and later recreates only the native sticky service, that service can restore its own notification and native HTTP tasks from encrypted credentials, but it cannot recreate the Dart WebSocket until the Flutter app resumes. A user Disconnect or removal of the app task intentionally ends the connection. The previous background-timeout disconnect behavior is superseded on this branch: the app no longer automatically disconnects just because it has remained in the background.

Android restricts reading clipboard contents while an app is backgrounded. Consequently, automatic phone-to-PC clipboard capture pauses in the background. PC-to-phone updates can still be received over the live WebSocket and placed on the phone clipboard. This behavior is intentional and does not attempt to bypass Android privacy controls.

The notification channel uses low importance so the persistent foreground notification remains available without generating a heads-up interruption on every connection update. Android may hide notification actions or the notification itself when the user denies notification permission; the app requests this permission on supported Android versions.

### Validation status for this branch

- GitHub Actions were enabled for `feature/remote-companion-background-sync` after discovering that neither workflow originally ran for this branch. The current head's Python and Flutter workflows are used as the automated validation source; run URLs and outcomes are recorded in the latest branch update.
- The Python workflow runs the Web Companion backend tests, transfer lifecycle/hash regressions, Android notification-listener manifest checks, controller/UI regressions and Python compile checks. The Flutter workflow runs `flutter analyze`, `flutter test`, and the Android release APK build.
- CI does not replace Android device testing. Notification permission revocation, listener rebind behavior, screen-off/Wi-Fi transition recovery, background clipboard rules, large-file transfers, cancellation and SAF provider compatibility still require a physical Android device.
- No claim is made for physical-device behavior until those tests have actually been performed.

---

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
- `flutter build apk --release` — passed locally on the integrated `main` source. The final APK is built after the final report commit, from the same `main` commit as the Windows Setup.
- `node --check ui/web/static/app.js` and `node --test tests/test_web_frontend.cjs` — passed; 35 tests.
- `python -m pytest -q tests/test_web_remote.py tests/test_remote_protocol.py tests/test_remote_security.py tests/test_remote_actions.py` — passed; 43 tests.
- Full `python -m pytest -q` — 177 passed and 2 pre-existing failures, in `tests/test_dualsense_gyro.py::DualSenseMotionTests::test_enabled_gyro_replaces_only_horizontal_steering_value` (fixture lacks `Mapper.controller_type`) and `tests/test_dualsense_lightbar.py::test_battery_colors_are_temporary_and_charging_returns_to_saved_color` (expects `(34, 197, 94)`, code returns `(0, 255, 0)`). Neither area was modified in this pass.
- `adb devices -l` — no attached device; installation and physical sensor/gesture checks remain pending.
- `scripts/build_installer.ps1` — passed using PyInstaller 6.11.1 and Inno Setup 6.7.4. The final Windows Setup is rebuilt after the final report commit from the same `main` commit as the APK; it is version `0.2.1.4`, x64 and unsigned. SHA-256 values are in `dist/SHA256SUMS.txt` and the final delivery message.
- GitHub Release `v0.2.1-beta.5` — published with the Android APK, Windows Setup, and SHA-256 checksums. Physical Android validation remains outstanding; the release notes state this limitation.

The mobile implementation was integrated into `main` at `05952465815327aa4ba5369c3c435997289ea355`; release artifacts were built from `a664d0acdefa587d1e44ff84c9f384829a585cf9`. Physical device behavior remains unverified; the automated axis and gesture tests do not establish real-handset sensor directions or latency. The published release is available at `https://github.com/ArvinNotDev/VPadConnect/releases/tag/v0.2.1-beta.5`.


# Remote Companion reliability upgrade — 17 December 2026

## Scope completed in this pass

This pass builds on the supplied 0.3.0 repository and implements a focused, end-to-end reliability and protocol-compatibility group. It does **not** claim that the entire broader roadmap in the task brief is complete.

### Android foreground connection lifecycle

- Added `ConnectionForegroundService`, declared with the Android `connectedDevice` foreground-service type and its required manifest permissions.
- The service shows a persistent notification containing the connected PC name and current connection state. Its Disconnect action routes back through Flutter's active session owner, which calls the existing desktop disconnect endpoint and stops the service.
- Added a persisted background timeout in Android `SharedPreferences`, with 1, 5, 15, and 30 minute choices and a 5 minute default. When the app remains backgrounded until expiry, the client releases active controls, disconnects the session, and stops the service.
- Added a connection settings control to the Info page.
- Notification permission is requested once on Android 13 and newer when the foreground service first starts. The foreground service remains a user-visible connection notification; the live WebSocket is still owned by the Flutter process, not a separate headless Flutter engine. Force-stop or process termination can still end the live socket.

### Automatic trusted-session recovery

- `PairedSession` now allows its active base URI and session token to be refreshed in place so the input service and PC Remote service share the new token. The long-lived resume credential and pinned identity remain unchanged.
- `PairingService.resumeSession` first verifies the saved PC identity and pinned certificate at the saved address, then calls the existing `/api/reconnect` endpoint. After an address failure it performs a bounded UDP discovery and retries only a device whose PC ID and certificate fingerprint match the saved values.
- `RemoteInputService` now invokes secure resume after the server reports an expired/shutdown stream, and after repeated transport failures. A desktop shutdown is surfaced separately from ordinary reconnecting while retry attempts continue. It does not silently re-pair. An HTTP 401 from the resume endpoint is treated as revoked trust and returns the user to pairing.
- On application resume, the service cancels obsolete retry timers, sends an immediate ping when the socket is still open, reconnects immediately when it is not, and restores requested monitor subscriptions. Existing input reset and stale-relative-motion discard behavior is retained.

### Protocol negotiation

- Added the supported protocol-version list and a stable capability list to `core.remote_protocol`.
- `/api/info` now exposes `supported_protocol_versions`, `capabilities`, and bounded action/session limits while retaining the existing `protocol_version` field.
- `/api/action` accepts the legacy three-field V1 body and the explicit four-field V1 body. Unknown fields remain rejected; unsupported or malformed versions are rejected with HTTP 426 and the supported-version list.
- Android only sends the explicit version field when `/api/info` advertises version negotiation. Older V1 desktop builds that reject the extra field retain the legacy request shape.

## Performance and regression protection

The protected Windows input components listed in the task brief were not edited: `core/mapper.py`, `core/mouse.py`, `core/emulator.py`, `core/controller.py`, `core/hid.py`, `core/hid_manager.py`, and `core/vigem.py`. The Android high-frequency methods `setStick`, `setButton`, `moveMouse`, `_scheduleFlush`, `_flush`, and sensor processing were not redesigned. The existing approximately 8 ms coalescing timer, immediate button edges, WebSocket-first transport, and HTTP fallback remain in place.

No latency improvement is claimed. No Windows hardware or physical Android device was available for measurement.

## Files changed in this pass

- `.gitignore` (anchor Python packaging exclusions at the repository root so new Flutter `lib/` sources are not ignored)
- `CHANGELOG.md`
- `README.md`
- `docs/remote-companion-architecture.md` (new)
- `core/remote_protocol.py`
- `core/web_remote.py`
- `tests/test_remote_protocol.py`
- `tests/test_web_remote.py`
- `mobile_app/lib/services/pairing_service.dart`
- `mobile_app/lib/services/remote_action_service.dart`
- `mobile_app/lib/services/remote_input_service.dart`
- `mobile_app/lib/services/connection_foreground_service.dart` (new)
- `mobile_app/lib/screens/app_shell.dart`
- `mobile_app/android/app/src/main/AndroidManifest.xml`
- `mobile_app/android/app/src/main/kotlin/com/arvinnotdev/vpadconnect_mobile/MainActivity.kt`
- `mobile_app/android/app/src/main/kotlin/com/arvinnotdev/vpadconnect_mobile/ConnectionForegroundService.kt` (new)
- `mobile_app/android/app/src/main/res/drawable/ic_stat_vpadconnect.xml` (new)
- `mobile_app/README.md`

## Validation actually performed

- `python -m compileall -q core ui tests main.py` — passed.
- `python -m pytest -q tests/test_remote_protocol.py tests/test_remote_actions.py tests/test_remote_security.py` — 24 passed.
- `node --test tests/test_web_frontend.cjs` — 35 passed.
- Android manifest and notification vector XML parsing — passed; `git diff --check` — passed.
- `tests/test_web_remote.py` could not be collected because Flask is not installed. Two persistent-pairing tests were blocked by missing `vgamepad` and Flask dependencies. GUI/mouse test collection is unavailable because PySide6 and an X display are absent.
- Flutter/Dart, Android SDK, and a connected Android device are not available in this environment. Therefore `dart format`, `flutter analyze`, `flutter test`, `flutter build apk --release`, Android manifest merge, and physical notification/lifecycle/reconnect checks were not run.
- No Windows host or ViGEmBus device was available; real Windows service behavior and physical input responsiveness were not tested.

## Deliberately deferred roadmap items

The following have not been implemented in this pass and must not be considered functional: secure two-way file transfer and transfer history; a general typed event bus and notification delivery; Now Playing and absolute master-volume control; per-app audio; configurable app launcher, custom commands and Macro Deck; window/process control; automatic clipboard synchronization; Android notification mirroring; phone battery reporting; three-finger gestures and the extended touchpad/keyboard preference set; expanded disk/process monitoring; paired-PC favorites/quick switching; onboarding/troubleshooter/localization; activity logging; Wake-on-LAN, Find My Phone, and Quick Settings/widget integration.

These are deferred because a complete implementation requires coordinated Windows, protocol, Android UI, permission, storage, and device validation. No placeholder controls or false completion claims were added for them.

## Manual verification still required

1. Build the Android APK with the project's pinned Flutter/Gradle toolchain.
2. Install on Android 7+ and Android 13/14+ devices; verify the foreground notification, notification permission prompt, and notification Disconnect action.
3. Verify that ordinary app backgrounding does not disconnect the session; explicit Disconnect and app-task removal must release held gamepad buttons, mouse buttons, and modifiers.
4. Interrupt Wi-Fi, change the PC's LAN address, restore the network, and verify automatic discovery and secure resume without a second QR scan.
5. Change the PC certificate or revoke the device and verify that the client refuses to resume and requires explicit pairing.
6. Test application pause/resume, monitor subscription restoration, and gamepad/mouse responsiveness on a physical phone.
7. Run the full Python suite and Web Companion route tests on a Windows-capable development environment with the declared dependencies installed.
