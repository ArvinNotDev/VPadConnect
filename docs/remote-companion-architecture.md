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

The background timeout is a non-sensitive Android `SharedPreferences` value. Choices are 1, 5, 15, and 30 minutes; the default is 5 minutes. At timeout, Flutter releases controls, sends the existing disconnect request when reachable, and stops the foreground service.

The foreground service is in the same application process as Flutter. It improves background execution eligibility while the process is alive, but it is not a separate headless Flutter engine and cannot preserve the WebSocket after force-stop or process termination. Reopening the app allows the trusted resume flow to recover the session.

## Validation boundaries

The current automated additions cover pure protocol validation and action dispatch. Android service lifecycle, runtime notification permission, OS-specific foreground-service enforcement, network-change recovery, and physical input responsiveness require a Flutter/Android toolchain and physical-device verification. These have not been represented as passed in the implementation report.
