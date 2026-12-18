# Remote Companion connection architecture

## Transport and input path

The Android companion continues to send high-frequency controller and mouse state over the authenticated WebSocket endpoint (`/api/stream`). Continuous input is coalesced on the existing approximately 8 ms timer; button edges retain immediate flushing. `/api/state` remains a bounded HTTP fallback only. Connection management, session resume, notification updates, and monitor subscriptions are kept outside the high-frequency input callbacks.

The desktop continues to use the existing mapper and mouse implementation. The foreground-service and protocol changes do not alter the Windows controller-emulation or pointer-processing path.

## Pairing and session resume

1. Pairing verifies the HTTPS certificate fingerprint and desktop PC ID before sending the six-digit pairing code.
2. The desktop returns a short-lived live session token and a long-lived resume token. The resume token is persisted in Android secure storage with the paired PC identity and certificate fingerprint.
3. A WebSocket transport interruption first uses the existing session token and normal reconnect grace period.
4. If the server reports `session_expired` or `server_shutdown`, or repeated transport failures indicate that the saved address may no longer be valid, Android calls `/api/info` and verifies the saved PC ID and certificate fingerprint. A desktop shutdown is displayed distinctly while slower recovery attempts continue.
5. Android calls `/api/reconnect` with the existing resume token. If the saved address is unavailable, bounded UDP discovery looks for the same PC ID and certificate fingerprint; it does not accept a changed certificate.
6. The desktop verifies the hash of the resume token against its trusted-device record and reuses the existing mapper where possible. A revoked trust record returns 401; the mobile app does not silently pair again.
7. The returned live token and base URI are applied to the shared in-memory session object, so both input and PC Remote actions use the refreshed credentials.

## Protocol compatibility

`/api/info` exposes the current protocol version, the list of supported versions, a capability list, and bounded limits. Version 1 remains the current protocol. `/api/action` accepts the historical body without `protocol_version` and the explicitly versioned V1 body. Unknown fields are rejected. Unsupported versions return HTTP 426.

The Android PC Remote client includes the version field only when the desktop advertises `supported_protocol_versions`; this preserves compatibility with older V1 desktop builds that require the legacy exact field set.

## Android foreground connection service

`ConnectionForegroundService` is declared as `connectedDevice`. It displays the connected PC and connection state in an ongoing notification. Its Disconnect action opens the main activity with a dedicated action; `MainActivity` forwards the request through a method channel, and the Flutter `AppShell` performs the actual authenticated disconnect.

The app does not automatically disconnect an active session because the Activity has remained in the background. The foreground service remains active until the user disconnects, removes the app task, or Android/system/network conditions terminate the process or connection. The obsolete background-timeout preference bridge has been removed.

The foreground service is in the same application process as Flutter. It improves background execution eligibility while the process is alive, but it is not a separate headless Flutter engine and cannot preserve the WebSocket after force-stop or process termination. Reopening the app allows the trusted resume flow to recover the session. The Android 13+ notification permission is checked before requesting it; the runtime prompt is shown at most once per paired session, and returning from app settings rechecks the actual grant state without repeatedly prompting.

## File transfer and desktop File Manager

Both transfer directions use the consent-based request lifecycle. The desktop issues a PC-to-phone request which must be accepted on the phone; a phone-to-PC request is shown to the Windows user and is accepted or declined there. Transfers are authenticated over HTTPS with the paired certificate pin, streamed in bounded chunks, and checked with SHA-256. Requests expire after five minutes without progress; cancellation is propagated to the other peer. Completion is idempotent so a lost HTTP response does not turn an already-saved file into a failed transfer.

Android uploads use the file picker's byte stream instead of requiring a filesystem path, which supports Storage Access Framework providers that return only a `content://` URI. Downloads are first written to a temporary file, verified, then committed through the Android Downloads/SAF provider. The desktop File Transfer page includes an Explorer-style File Manager modal, background folder scans, request progress, history and cancellation controls.

## Validation boundaries

The feature branch now has dedicated GitHub Actions triggers for the Web Companion/Python regression suite and Flutter analyze/test/APK build. Those checks must pass on the current branch head before claiming automated validation. Android service lifecycle, runtime notification permission, OS-specific foreground-service enforcement, network-change recovery, and physical input responsiveness still require physical-device verification.
