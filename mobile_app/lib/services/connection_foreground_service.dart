import 'package:flutter/services.dart';

/// Small native bridge for the Android foreground-service lifecycle and its
/// non-sensitive connection preferences.
class ConnectionForegroundService {
  static const MethodChannel _channel = MethodChannel(
    'com.arvinnotdev.vpadconnect/connection',
  );
  static const Set<int> supportedTimeouts = {1, 5, 15, 30};
  static void Function()? _disconnectHandler;
  static bool _handlerInstalled = false;

  static Future<void> installDisconnectHandler(
    void Function() handler,
  ) async {
    _disconnectHandler = handler;
    if (!_handlerInstalled) {
      _channel.setMethodCallHandler((call) async {
        if (call.method == 'disconnectRequested') {
          await _consumePendingDisconnect();
        }
      });
      _handlerInstalled = true;
    }
    await _consumePendingDisconnect();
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

  Future<void> start({required String pcName, required String status}) =>
      _sendStatus('start', pcName, status);

  Future<void> update({required String pcName, required String status}) =>
      _sendStatus('update', pcName, status);

  Future<void> _sendStatus(String method, String pcName, String status) async {
    try {
      await _channel.invokeMethod<void>(method, {
        'pcName': pcName,
        'status': status,
      });
    } on PlatformException {
      // Connection itself remains managed by the Dart WebSocket service.
      // Failure to show a notification must not interrupt input transport.
    } on MissingPluginException {
      // Allows the app's non-Android widget tests to run without the bridge.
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
