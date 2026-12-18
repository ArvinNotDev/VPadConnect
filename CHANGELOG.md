# Changelog

All notable user-facing changes to VPadConnect are documented
here. Version numbers follow semantic-versioning conventions where practical.

## [Unreleased] — Remote Companion reliability upgrade

### Android connection lifecycle

- Added an Android `connectedDevice` foreground service with a persistent PC-name and connection-state notification. Its native Disconnect action closes the authenticated desktop session directly before clearing encrypted credentials.
- Removed automatic background-timeout disconnects for active Android companion sessions; the connection remains active until explicit Disconnect, app-task removal, or Android/system/network termination.
- Integrated secure resume into the active input service. Expired sessions use the existing trusted-device resume token; after repeated transport failures, bounded LAN discovery can locate a changed PC address. PC ID and the pinned TLS certificate must match before credentials are sent.
- App resume now cancels obsolete reconnect timers, sends an immediate heartbeat, and restores requested monitor subscriptions. Input state is reset on stream loss and stale mouse deltas are not replayed.

### Protocol compatibility

- `/api/info` now advertises supported protocol versions, server capabilities, and action/session limits.
- `/api/action` accepts both legacy V1 requests and explicitly versioned V1 requests, and returns HTTP 426 for unsupported protocol versions.
- Android uses explicit protocol negotiation only when the desktop advertises it, preserving compatibility with older V1 servers.

### Companion sharing and background operation

- Added opt-in two-way text clipboard synchronization with a per-device desktop permission, content hashing to prevent echo loops, and a 4,096-character payload limit. Android clipboard reads are suspended while the app is backgrounded because Android restricts background clipboard access; PC-to-phone updates continue over the active stream.
- Added an Auralis-style Android 13+ `POST_NOTIFICATIONS` permission bridge: Kotlin checks existing grant state, requests the runtime permission only when required, and returns the actual result to Flutter. The Info screen links to app notification settings when denied. This permission is distinct from the special Notification Access needed for mirroring.
- Added native Kotlin notification mirroring through Android's system-bound `NotificationListenerService`; it does not depend on the Flutter isolate. The listener reports its real bind state, requests a system rebind after disconnects, extracts BigText/MessagingStyle/multiline content, and sends through the encrypted-session/TLS-pinned transport on a bounded worker queue with a transient retry. The app shows Android permission and listener connection as separate states. It requires user-granted Notification Access and the desktop's separate `notifications` permission; ongoing, group-summary, and VPadConnect notifications are excluded.
- Added phone battery percentage and charging-state reporting while the user setting and the desktop's `phone_status` permission are enabled. The Windows companion list displays recent readings and hides them after three minutes without an update.
- Hardened authenticated two-way HTTPS file transfer with streaming SHA-256 verification, bounded approval lifetimes, live byte progress, explicit cancellation, collision-safe names, and atomic receive finalization. No application-level file-size ceiling is imposed; available storage and filesystem constraints apply. The desktop File Transfer workspace now includes an Explorer-style native file manager dialog for browsing and choosing the receive folder. Android uploads now stream directly from `PlatformFile`, including SAF content URIs without requiring a filesystem path. Clipboard updates from the PC are queued on Android when the OS blocks background clipboard writes and applied after the app returns to the foreground.
- Kept the Dart WebSocket, heartbeat, and reconnect loop alive when the Flutter app moves to the background. The Android `connectedDevice` foreground service holds partial CPU/Wi-Fi locks and shows a persistent notification with Disconnect, Gamepad, and PC Remote actions.
- Stored active-session credentials using AES-GCM with an Android Keystore key. Explicit Disconnect and removal of the app task clear the encrypted credentials and stop background uploads; the service retains state only for Android's normal sticky-service recovery path.

### Validation notes

- The existing protocol and remote-action checks passed on the parent reliability branch. New focused Web Companion tests now cover feature permissions, phone status, notification mirroring, unsafe filenames, and both file-transfer directions; these new tests have not been executed in this environment.
- This environment does not contain the project checkout, Flask/simple-websocket test dependencies, Flutter/Dart, or the Android SDK. No compile, Flutter analysis, APK build, Android manifest merge, or physical-device checks are claimed for this branch.
- Android does not guarantee a WebSocket through Force Stop, device shutdown, process termination, Doze/vendor battery restrictions, or network loss. The active WebSocket remains in the Flutter process; the foreground service keeps that process important during ordinary background use, but a system restart of the native service alone cannot recreate the Dart WebSocket until the app resumes.
- Android restricts reading the phone clipboard while the app is backgrounded. Phone-to-PC automatic clipboard capture therefore runs only while the app is foregrounded; PC-to-phone updates continue while the WebSocket is alive.
- The general typed event bus, media/absolute-volume integration, custom launcher/commands/macros, window/process control, and remaining roadmap items are still deferred.

## [0.3.0] — 2026-12-06

The first 0.3.0 release brings the native PS Vita edition into the cross-platform
VPadConnect lineup, alongside updated Windows and Android companions. See the
[release notes](.github/release-notes/0.3.0.md) for platform downloads,
installation requirements, and validation details.

### Version metadata

- Desktop application and Windows Setup: `0.3.0` (Windows file version `0.3.0.0`).
- Android companion: `0.3.0` (version code `8`).
- PS Vita companion: displays `0.3.0`; Vita `APP_VER` metadata is `00.30`
  because the Vita package format accepts the `XX.YY` version form.

## [0.2.1-beta.7] — 2026-12-03

### Wii Remote and Nunchuk

- Fixed extension register reads to use the correct I²C memory space and
  decode the Wii Remote memory-report size and error fields, allowing Nunchuk
  identification to complete reliably.
- Restore the selected continuous input-report mode after status reports and
  use a full-size HID input buffer for Wii Remote reports.
- Read and validate factory accelerometer calibration data from EEPROM, with
  the mirrored calibration block as a fallback, and normalize motion readings
  before tilt mapping.
- Corrected both axes in accelerometer tilt-to-stick mapping and reversed the
  Nunchuk vertical stick convention to match XInput.
- Kept Nunchuk accelerometer data separate from the Wii Remote accelerometer
  so extension sensor values cannot overwrite remote motion data.

### Release packaging

- Bump desktop and Windows installer product versions to `0.2.1-beta.7` and
  `0.2.1.7`, respectively.
- Set the new Android APK version to `0.2.1` (version code `7`).
- Build a new Windows Setup installer and Android APK. Reuse the Beta 6 PS Vita
  VPK byte-for-byte; no Vita rebuild is included.

### Validation

- The GitHub Actions regression workflow passed, including Wii Remote protocol,
  extension, calibration, axis-direction and settings tests.
- Automated tests do not replace physical validation with a Wii Remote and
  Nunchuk over the target Windows Bluetooth adapter.

## [0.2.1-beta.6] — 2026-12-02

### New features

- Added a native C++17 PS Vita companion with secure pairing, persistent input
  streaming, automatic Play Mode, physical controller support, touchscreen
  mouse input, and independent rear-touch L2/R2 trigger modes.
- Added configurable per-controller input layouts for routing physical
  controls to XInput, keyboard, mouse, or no output.
- Added LAN discovery and persistent paired-device identity to the Windows Web
  Companion to improve pairing and reconnect workflows.

### Improvements and compatibility

- Added controller and mouse combined input support for the Vita while keeping
  existing browser and Android client modes compatible.
- Improved reconnect and session-expiration handling for persistent companion
  connections.
- Rebuilt the Windows installer with product version `0.2.1-beta.6` and file
  version `0.2.1.6`. The Beta 6 Android APK is reused unchanged from Beta 5.

### Validation

- Vita package validation and archive integrity checks passed. Physical PS Vita
  testing has not been performed.
- See the GitHub release notes for the build environment, package checksums,
  and environment-specific test results.

## [0.2.1-beta.4] — 2026-11-16

### New features

- Added the supplied artwork as a native PyInstaller bootloader splash screen
  for the Windows executable.
- Moved settings, hotkeys, custom controller mappings, and user-created
  profiles to `%APPDATA%\VPadConnect`.

### Improvements and compatibility

- Added first-launch migration from the previous executable-directory and
  Local AppData layouts. Existing AppData files take precedence; migration
  copies are verified and the legacy files are retained.
- Kept built-in profiles and the default settings template packaged as
  read-only application resources. Logs, trusted-client state, remote
  permissions, and TLS identity files use `%LOCALAPPDATA%\VPadConnect`.
- Improved compatibility with protected installation directories such as
  Program Files by keeping application-managed writes in AppData.
- Kept the existing Inno Setup and ViGEmBus 1.22.0 detection and installation
  workflow.

### Validation

See the release notes for test results and environment-specific validation
limits.

## [0.2.1-beta.3] — 2026-11-04

### New features

- Added DualShock 4 gyro steering and vibration/rumble support.
- Improved DualShock 4 battery percentage and charging status detection.

### Improvements and compatibility

- Improved Sony controller HID report handling and added DualShock 4-specific
  calibration and motion processing.
- Preserved existing DualSense gyro, vibration, and Lightbar functionality.
- Preserved wired DualShock 4 controls.
- Continued bundling the official ViGEmBus 1.22.0 installer with the existing
  Inno Setup flow, including detection of an already working driver and
  installation only when required.

### Validation

See the release notes for build results and environment-specific test limits.

## [0.2.1-beta.2] — 2026-10-30

### Windows installer

- Added `VPadConnect-Setup.exe`, an administrator-assisted Inno Setup installer
  with a selectable install folder, Start Menu shortcut, optional Desktop
  shortcut, and optional launch after setup.
- Bundled the original signed ViGEmBus 1.22.0 installer. Setup checks the driver
  service and Plug and Play device state, installs the driver when missing, and
  reports when Windows needs a restart or the driver could not be confirmed.
- Moved installed-build settings, profiles, logs, and persistent Web Companion
  data to `%LOCALAPPDATA%\VPadConnect`. Existing beside-the-executable data is
  copied without overwriting conflicts or deleting the source.
- Uninstall preserves user data and never removes ViGEmBus. Added the driver's
  BSD 3-Clause notice to the installer and installed files.
- Documented the retirement of ViGEmBus and its final upstream release.

### Validation

- `python -m compileall -q core ui tests main.py` — passed.
- `python -m pytest -q` — 100 passed.
- `node --check ui/web/static/app.js` — passed.
- `node --test tests/test_web_frontend.cjs` — 32 passed.
- PyInstaller and Inno Setup builds completed; the official ViGEmBus payload
  checksum and Authenticode signature were verified.
- Driver skip/success/failure/restart handling passed mocked Windows
  orchestration tests. No kernel driver was installed or changed on the build
  host; isolated installer install/upgrade/uninstall tests remain unverified.
- The silent switches match the Microsoft WinGet manifest; the official driver
  installer was not executed because no isolated Windows environment was
  available.

## [0.2.1-beta.1] — 2026-10-30

This is the first pre-1.0 beta under the VPadConnect version line. It gathers the
current desktop and Web Companion work into a fresh downloadable Windows release.

### Raw HID live terminal and developer diagnostics

- Added a dedicated dark live terminal for timestamped hexadecimal HID reports,
  with packet count, receive rate, last-report size, and controller name.
- Added pause/resume, clear, copy-latest, save-capture, and optional auto-scroll
  controls. Terminal history is bounded to 1,600 lines.
- Limited UI report delivery to 30 updates per second and disabled delivery while
  the terminal is hidden, avoiding unnecessary pressure on the UI thread.
- Kept file diagnostics separate, rate-limited, and rotated to bound disk usage.
- Made Raw HID timestamps use an explicit UTC-to-local conversion for Windows compatibility.

### Settings and input responsiveness

- Made Device, UI, and Developer Settings scroll independently in compact windows.
- Added a persistent Reduce interface animations option and an adjustable mouse
  deadzone for physical-controller mouse mode.
- Removed the redundant OS cursor-position query before every relative mouse move,
  while retaining recovery from PyAutoGUI's fail-safe corner.
- Added visible developer logging controls for choosing, opening, and clearing
  diagnostic logs.

### Web Companion and desktop experience

- Improved the mobile Web Companion's touch gamepad, touch mouse, scrolling,
  PC Remote, connection handling, and browser-local preferences.
- Kept the input stream persistent over an authenticated WebSocket when available,
  with an HTTP state fallback and cleanup of held inputs on disconnect.
- Added the current indigo/cyan desktop motion polish and reduced-motion support.
- Gated virtual XInput output on the optional ViGEmBus driver while keeping
  touch mouse and PC Remote features available without it.

### Distribution and validation

- Reset the application version line to `0.2.1-beta.1` to mark the VPadConnect
  beta as a pre-1.0 release.
- The release provides a Windows x64 **one-file** `VPadConnect.exe` and a SHA-256
  checksum file; see the release notes for local build validation results.
- This is a beta: automated checks do not replace testing on every Windows PC
  and with every physical controller. Please report reproducible issues.

## [Unreleased]

### Removed

- Removed desktop screen sharing, its mobile Screen tab, capture worker, stream endpoint, and per-device screen-view permissions. Gamepad, Touch Mouse, and PC Remote remain available.

## [2.0.8] — 2026-09-26

### What's new

- Added per-controller DualSense and DualSense Edge Lightbar color settings,
  saved and restored using each controller's stable HID identity when available.
- Added optional battery-level colors and a charging indication for the
  Lightbar.
- Added DualSense USB and Bluetooth Lightbar output reports with Bluetooth
  sequence and CRC handling.

### Validation

- Added focused checks for USB/Bluetooth Lightbar reports, Bluetooth CRC and
  sequence handling, per-controller settings persistence, and temporary
  battery colors.

## [2.0.7] — 2026-09-17

### What's new

- Reworked HID input timing for a more responsive active-input path.
- Removed the unnecessary wait after every received HID report.
- Added adaptive idle backoff so empty HID reads do not become a busy loop or
  unnecessarily consume CPU.
- Improved mouse mode responsiveness by reducing motion smoothing latency.
- Added a fixed 10% mouse deadzone to filter tiny stick noise and accidental
  cursor movement.
- Remapped deadzone output to preserve full mouse speed after the deadzone.
- Kept time-based motion, fractional-pixel accumulation, nonlinear response,
  D-Pad movement, and controller-button mouse clicks together in one smoother
  mouse path.

### Reliability and compatibility

- Added validation coverage for mouse deadzone behavior and input timing.
- Existing `polling_rate` settings remain readable and are normalized to the
  clearer `poll_interval_ms` setting.
- Keyboard emulation remains intentionally disabled in this release.
- Renamed PyInstaller specification files from the historical
  historical `UniversalRemapper` name to `VPadConnect` during an earlier release.

### Validation

- `python -m pytest -q` — 26 tests passed.
- `python -m compileall -q core tests ui` — passed.
- `git diff --check` — passed.

## [2.0.6] — 2026-09-01

- Fixed DualShock 4 connection stability by limiting the DualSense-only
  feature-report request to DualSense devices.
- Preserved DualSense feature reports used for additional data such as battery
  status.

## [2.0.5] — 2026-08-26

- Added live vibration settings and XInput vibration testing.

[0.2.1-beta.7]: https://github.com/ArvinNotDev/VPadConnect/releases/tag/v0.2.1-beta.7
[0.2.1-beta.1]: https://github.com/ArvinNotDev/VPadConnect/releases/tag/v0.2.1-beta.1
[0.2.1-beta.6]: https://github.com/ArvinNotDev/VPadConnect/releases/tag/v0.2.1-beta.6
[0.2.1-beta.4]: https://github.com/ArvinNotDev/VPadConnect/releases/tag/v0.2.1-beta.4
[0.2.1-beta.3]: https://github.com/ArvinNotDev/VPadConnect/releases/tag/v0.2.1-beta.3
[2.0.8]: https://github.com/ArvinNotDev/VPadConnect/tree/3d4b900c1725c762c184bdd638288e07ebbcd906
[2.0.7]: https://github.com/ArvinNotDev/VPadConnect/tree/58d071976700fab8bd41c7e1a3b8ecf098c29c4d
[2.0.6]: https://github.com/ArvinNotDev/VPadConnect/tree/f66e8f601f74bb27e0f149e615f17d93c03d4223
[2.0.5]: https://github.com/ArvinNotDev/VPadConnect/tree/399aa5efb165f08b3e415aa9473898740204c120
