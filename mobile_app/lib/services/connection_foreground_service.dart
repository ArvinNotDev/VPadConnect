import 'package:flutter/services.dart';

/// Small native bridge for the Android foreground-service lifecycle and its
/// non-sensitive connection preferences.
class ConnectionForegroundService {
  static const MethodChannel _channel = MethodChannel(
    'com.arvinnotdev.vpadconnect/connection',
  );
  static const Set<int> supportedTimeouts = {1, 5, 15, 30};
  static void Function()? _disconnectHandler;
  static void Function(int)? _navigationHandler;
  static bool _handlerInstalled = false;

  static Future<void> installDisconnectHandler(
    void Function() handler, {
    void Function(int)? onNavigate,
  }) async {
    _disconnectHandler = handler;
    _navigationHandler = onNavigate;
    if (!_handlerInstalled) {
      _channel.setMethodCallHandler((call) async {
        if (call.method == 'disconnectRequested') {
          await _consumePendingDisconnect();
        } else if (call.method == 'navigateToTab') {
          final index = call.arguments;
          if (index is int) _navigationHandler?.call(index);
        }
      });
      _handlerInstalled = true;
    }
    await _consumePendingDisconnect();
    await _consumePendingNavigation();
  }

  static Future<void> _consumePendingDisconnect() async {
    try {
      final pending = await _channel.invokeMethod<bool>(
        'consumeDisconnectRequest',
      );
      if (pending == true) _disconnectHandler?.call();
    } on PlatformException {
      // The native bridge may not be available on non-Android test hosts.
    } on MissingPluginException {
      // The native bridge may not be available on non-Android test hosts.
    }
  }

  static Future<void> _consumePendingNavigation() async {
    try {
      final index = await _channel.invokeMethod<int>('consumeNavigationRequest');
      if (index != null) _navigationHandler?.call(index);
    } on PlatformException {
      // The service may not have received an action yet.
    } on MissingPluginException {
      // The native bridge may not be available on non-Android hosts.
    }
  }

  Future<bool> start({
    required String pcName,
    required String status,
    required String pcHost,
    required int pcPort,
    required String token,
    required String fingerprint,
  }) => _sendStatus('start', pcName, status, pcHost, pcPort, token, fingerprint);

  Future<bool> update({
    required String pcName,
    required String status,
    required String pcHost,
    required int pcPort,
    required String token,
    required String fingerprint,
  }) => _sendStatus('update', pcName, status, pcHost, pcPort, token, fingerprint);

  Future<bool> _sendStatus(
    String method,
    String pcName,
    String status,
    String pcHost,
    int pcPort,
    String token,
    String fingerprint,
  ) async {
    try {
      await _channel.invokeMethod<void>(method, {
        'pcName': pcName,
        'status': status,
        'pcHost': pcHost,
        'pcPort': pcPort,
        'token': token,
        'fingerprint': fingerprint,
      });
      return true;
    } on PlatformException {
      // Connection itself remains managed by the Dart WebSocket service.
      // Failure to show a notification must not interrupt input transport.
      return false;
    } on MissingPluginException {
      // Allows the app's non-Android widget tests to run without the bridge.
      return false;
    }
  }

  Future<void> stop() async {
    try {
      await _channel.invokeMethod<void>('stop');
    } on PlatformException {
      // Best-effort native cleanup.
    } on MissingPluginException {
      // No native service on non-Android hosts.
    }
  }

  Future<bool> isPostNotificationsPermissionGranted() async {
    try {
      return await _channel.invokeMethod<bool>(
            'isPostNotificationsPermissionGranted',
          ) ??
          false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<bool> requestPostNotificationsPermission() async {
    try {
      return await _channel.invokeMethod<bool>(
            'requestPostNotificationsPermission',
          ) ??
          false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> openAppNotificationSettings() async {
    try {
      await _channel.invokeMethod<void>('openAppNotificationSettings');
    } on PlatformException {
      // Android may refuse to open app notification settings.
    } on MissingPluginException {
      // Native settings are available only on Android.
    }
  }

  Future<bool> isNotificationAccessEnabled() async {
    try {
      return await _channel.invokeMethod<bool>('isNotificationAccessEnabled') ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<bool> isNotificationListenerConnected() async {
    try {
      return await _channel.invokeMethod<bool>(
            'isNotificationListenerConnected',
          ) ??
          false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<bool> requestNotificationListenerRebind() async {
    try {
      return await _channel.invokeMethod<bool>(
            'requestNotificationListenerRebind',
          ) ??
          false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> openNotificationAccessSettings() async {
    try {
      await _channel.invokeMethod<void>('openNotificationAccessSettings');
    } on PlatformException {
      // Android may refuse to open Settings.
    } on MissingPluginException {
      // Native settings are available only on Android.
    }
  }

  Future<bool> loadNotificationMirroringEnabled() async {
    try {
      return await _channel.invokeMethod<bool>('getMirrorNotificationsEnabled') ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> saveNotificationMirroringEnabled(bool enabled) async {
    try {
      await _channel.invokeMethod<void>('setMirrorNotificationsEnabled', {'enabled': enabled});
    } on PlatformException {
      // Keep the setting best-effort on unsupported Android versions.
    } on MissingPluginException {
      // No native preferences outside Android.
    }
  }

  Future<bool> loadClipboardSyncEnabled() async {
    try {
      return await _channel.invokeMethod<bool>('getClipboardSyncEnabled') ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> saveClipboardSyncEnabled(bool enabled) async {
    try {
      await _channel.invokeMethod<void>('setClipboardSyncEnabled', {'enabled': enabled});
    } on PlatformException {
      // The preference remains session-scoped if native persistence is unavailable.
    } on MissingPluginException {
      // No native preferences outside Android.
    }
  }

  Future<bool> loadPhoneBatterySharingEnabled() async {
    try {
      return await _channel.invokeMethod<bool>('getPhoneBatterySharingEnabled') ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }

  Future<void> savePhoneBatterySharingEnabled(bool enabled) async {
    try {
      await _channel.invokeMethod<void>('setPhoneBatterySharingEnabled', {'enabled': enabled});
    } on PlatformException {
      // The service will apply this preference on its next update.
    } on MissingPluginException {
      // No native preferences outside Android.
    }
  }

  Future<int> loadBackgroundTimeoutMinutes() async {
    try {
      final value = await _channel.invokeMethod<int>('getBackgroundTimeout');
      return supportedTimeouts.contains(value) ? value! : 5;
    } on PlatformException {
      return 5;
    } on MissingPluginException {
      return 5;
    }
  }

  Future<void> saveBackgroundTimeoutMinutes(int minutes) async {
    if (!supportedTimeouts.contains(minutes)) {
      throw ArgumentError.value(minutes, 'minutes', 'Unsupported timeout');
    }
    try {
      await _channel.invokeMethod<void>('setBackgroundTimeout', {
        'minutes': minutes,
      });
    } on PlatformException {
      // The selected value remains usable for this app session.
    } on MissingPluginException {
      // No native preferences on non-Android hosts.
    }
  }
}
