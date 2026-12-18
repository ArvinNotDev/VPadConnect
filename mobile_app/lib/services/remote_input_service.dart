import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import '../core/motion_axis_mapper.dart';
import 'pairing_service.dart';

class RemoteInputService {
  static const MethodChannel _connectionChannel = MethodChannel(
    'com.arvinnotdev.vpadconnect/connection',
  );

  RemoteInputService(
    this.session, {
    @visibleForTesting this.onStateFrame,
    PairingService? pairingService,
  }) : _pairingService = pairingService ?? PairingService();

  final PairedSession session;
  final PairingService _pairingService;
  @visibleForTesting
  final void Function(Map<String, Object> state)? onStateFrame;
  final ValueNotifier<String> status = ValueNotifier<String>('Connecting');
  final ValueNotifier<bool> connected = ValueNotifier<bool>(false);
  final ValueNotifier<Map<String, dynamic>?> monitorData =
      ValueNotifier<Map<String, dynamic>?>(null);
  final ValueNotifier<Map<String, dynamic>?> layoutPreview =
      ValueNotifier<Map<String, dynamic>?>(null);
  final ValueNotifier<bool> clipboardSyncEnabled = ValueNotifier<bool>(false);
  final ValueNotifier<String?> clipboardUpdates = ValueNotifier<String?>(null);
  final ValueNotifier<List<Map<String, dynamic>>> transferRequests =
      ValueNotifier<List<Map<String, dynamic>>>(const []);

  void updateTransferRequest(String requestId, String status) {
    transferRequests.value = transferRequests.value
        .map((item) => item['request_id'] == requestId
            ? {...item, 'status': status}
            : item)
        .toList(growable: false);
  }

  WebSocket? _socket;
  HttpClient? _client;
  HttpClient? _fallbackClient;
  StreamSubscription<dynamic>? _subscription;
  Timer? _flushTimer;
  Timer? _fallbackTimer;
  Timer? _stableConnectionTimer;
  Timer? _heartbeatTimer;
  Timer? _reconnectTimer;
  Timer? _clipboardPollTimer;
  bool _disposed = false;
  bool _connecting = false;
  bool _fallbackSending = false;
  bool _dirty = false;
  bool _sessionEnded = false;
  bool _needsResume = false;
  bool _desktopStopped = false;
  String _sessionEndStatus = 'Session expired';
  int _reconnectAttempt = 0;
  int _consecutiveConnectFailures = 0;
  double _fractionalDx = 0;
  double _fractionalDy = 0;
  DateTime _lastPong = DateTime.now();
  DateTime? _lastFallbackSend;
  String _mode = 'gamepad';
  bool _monitorRequested = false;
  bool _clipboardSyncRequested = false;
  bool _appInForeground = true;
  String? _lastPhoneClipboard;
  String? _pendingIncomingClipboard;

  final Map<String, int> _buttons = {
    for (final key in const [
      'A',
      'B',
      'X',
      'Y',
      'LB',
      'RB',
      'BACK',
      'START',
      'GUIDE',
      'L3',
      'R3',
      'DPAD_UP',
      'DPAD_DOWN',
      'DPAD_LEFT',
      'DPAD_RIGHT',
    ])
      key: 0,
  };
  final Map<String, int> _analog = {'L2': 0, 'R2': 0};
  final Map<String, int> _joystick = {
    'left_x': 128,
    'left_y': 128,
    'right_x': 128,
    'right_y': 128,
  };
  final Map<String, int> _mouse = {
    'dx': 0,
    'dy': 0,
    'scroll': 0,
    'left': 0,
    'right': 0,
    'middle': 0,
  };

  Future<void> connect() async {
    if (_disposed || _sessionEnded || _connecting || connected.value) return;
    _connecting = true;
    status.value = _needsResume ? 'Reconnecting' : 'Connecting';

    try {
      if (_needsResume) {
        await _pairingService.resumeSession(session);
        _needsResume = false;
      }

      final client = _newPinnedClient(const Duration(seconds: 6));
      _client = client;
      final wsUri = session.baseUri.replace(
        scheme: 'wss',
        path: '/api/stream',
        query: null,
        fragment: null,
      );
      final socket = await WebSocket.connect(
        wsUri.toString(),
        customClient: client,
      ).timeout(const Duration(seconds: 10));
      if (_disposed) {
        await socket.close();
        client.close(force: true);
        return;
      }

      _socket = socket;
      final ready = Completer<void>();
      _subscription = socket.listen(
        (message) {
          _handleMessage(message, ready);
        },
        onError: (Object error) {
          if (!identical(_socket, socket)) return;
          if (!ready.isCompleted) {
            ready.completeError(error);
          }
          _handleClosed(error.toString());
        },
        onDone: () {
          if (!identical(_socket, socket)) return;
          if (!ready.isCompleted) {
            ready.completeError(StateError('Connection closed before ready'));
          }
          _handleClosed('Connection closed');
        },
        cancelOnError: true,
      );

      socket.add(jsonEncode({'type': 'auth', 'token': session.token}));
      await ready.future.timeout(const Duration(seconds: 6));
      if (_disposed) return;

      connected.value = true;
      status.value = 'Connected';
      _desktopStopped = false;
      _consecutiveConnectFailures = 0;
      _stableConnectionTimer?.cancel();
      _stableConnectionTimer = Timer(const Duration(seconds: 15), () {
        _reconnectAttempt = 0;
      });
      _lastPong = DateTime.now();
      _heartbeatTimer?.cancel();
      _heartbeatTimer = Timer.periodic(const Duration(seconds: 3), (_) {
        _sendHeartbeat();
      });
      if (_monitorRequested) {
        socket.add(jsonEncode({'type': 'monitor_start'}));
      }
      if (_clipboardSyncRequested) {
        socket.add(jsonEncode({'type': 'clipboard_sync_start'}));
        _startClipboardPolling();
      }
      _scheduleFlush();
    } on PairingException catch (error) {
      if (error.statusCode == HttpStatus.unauthorized) {
        _endSession('Session expired');
      } else {
        _handleClosed(error.toString());
        _scheduleReconnect();
      }
    } catch (error) {
      _consecutiveConnectFailures++;
      // After repeated failures, refresh the session through the trusted
      // resume endpoint. This also triggers bounded LAN rediscovery if the
      // desktop's IP address changed; the TLS pin is still mandatory.
      if (_consecutiveConnectFailures >= 2) _needsResume = true;
      _handleClosed(error.toString());
      _scheduleReconnect();
    } finally {
      _connecting = false;
    }
  }

  void _handleMessage(dynamic message, Completer<void> ready) {
    if (message is! String) return;
    Map<String, dynamic> packet;
    try {
      final decoded = jsonDecode(message);
      if (decoded is! Map<String, dynamic>) return;
      packet = decoded;
    } on FormatException {
      return;
    }

    if (packet['type'] == 'ready') {
      if (!ready.isCompleted) ready.complete();
      return;
    }
    if (packet['type'] == 'pong') {
      _lastPong = DateTime.now();
      return;
    }
    if (packet['type'] == 'clipboard_sync_status') {
      if (packet['enabled'] != true) {
        clipboardSyncEnabled.value = false;
        _clipboardSyncRequested = false;
        _pendingIncomingClipboard = null;
        _stopClipboardPolling();
      }
      return;
    }
    if (packet['type'] == 'clipboard_update' && packet['text'] is String) {
      final text = packet['text'] as String;
      if (text.length <= 4096) {
        clipboardUpdates.value = text;
        _pendingIncomingClipboard = text;
        unawaited(_applyIncomingClipboard(text));
      }
      return;
    }
    if (packet['type'] == 'file_transfer_request' &&
        packet['request_id'] is String) {
      final incoming = Map<String, dynamic>.from(packet)
        ..['status'] = 'waiting';
      transferRequests.value = [
        incoming,
        ...transferRequests.value.where(
          (item) => item['request_id'] != incoming['request_id'],
        ),
      ];
      return;
    }
    if (packet['type'] == 'file_transfer_decision' &&
        packet['request_id'] is String) {
      final requestId = packet['request_id'];
      transferRequests.value = transferRequests.value
          .map((item) => item['request_id'] == requestId
              ? {...item, 'status': packet['status']}
              : item)
          .toList(growable: false);
      return;
    }
    if (packet['type'] == 'monitor_data' &&
        packet['metrics'] is Map<String, dynamic>) {
      monitorData.value = Map<String, dynamic>.from(
        packet['metrics'] as Map<String, dynamic>,
      );
      return;
    }
    if (packet['type'] == 'layout_preview' &&
        packet['layout'] is Map<String, dynamic>) {
      layoutPreview.value = Map<String, dynamic>.from(
        packet['layout'] as Map<String, dynamic>,
      );
      return;
    }
    if (packet['type'] == 'layout_preview_stop') {
      layoutPreview.value = null;
      return;
    }
    if (packet['type'] == 'error') {
      final reason = packet['error']?.toString() ?? 'Remote session error';
      if (reason == 'session_expired' || reason == 'server_shutdown') {
        // A stream token is short-lived. Resume only through the existing
        // trusted-device token and the already pinned PC identity.
        _needsResume = true;
        _desktopStopped = reason == 'server_shutdown';
        connected.value = false;
        status.value = _desktopStopped ? 'Desktop stopped' : 'Reconnecting';
        _heartbeatTimer?.cancel();
        _heartbeatTimer = null;
        _stableConnectionTimer?.cancel();
        _stableConnectionTimer = null;
        _fallbackTimer?.cancel();
        _socket?.close();
      }
      if (!ready.isCompleted) {
        ready.completeError(StateError(reason));
      }
    }
  }

  void _handleClosed(String reason) {
    if (_disposed) return;
    connected.value = false;
    status.value = _sessionEnded
        ? _sessionEndStatus
        : (_desktopStopped ? 'Desktop stopped' : 'Reconnecting');
    _heartbeatTimer?.cancel();
    _heartbeatTimer = null;
    _flushTimer?.cancel();
    _flushTimer = null;
    _stableConnectionTimer?.cancel();
    _stableConnectionTimer = null;
    _subscription = null;
    _socket = null;
    _client?.close(force: true);
    _client = null;
    _resetInput();
    if (!_sessionEnded) _scheduleReconnect();
  }

  /// Cancels the pending automatic retry and starts one immediate attempt.
  /// A revoked trusted-device credential remains terminal and requires pairing.
  void retryNow() {
    if (_disposed || _sessionEnded || _connecting || connected.value) return;
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    _reconnectAttempt = 0;
    connect();
  }

  void _scheduleReconnect() {
    if (_disposed || _sessionEnded || _reconnectTimer != null) return;
    if (!_desktopStopped) status.value = 'Reconnecting';
    final exponent = _reconnectAttempt < 5 ? _reconnectAttempt : 5;
    final delaySeconds = _desktopStopped
        ? (5 * (1 << exponent)).clamp(5, 60).toInt()
        : (1 << exponent).clamp(1, 30).toInt();
    _reconnectAttempt++;
    _reconnectTimer = Timer(Duration(seconds: delaySeconds), () {
      _reconnectTimer = null;
      connect();
    });
  }

  /// Enables or disables opt-in, permission-gated two-way clipboard sync.
  void setClipboardSyncEnabled(bool enabled) {
    _clipboardSyncRequested = enabled;
    clipboardSyncEnabled.value = enabled;
    unawaited(
      _connectionChannel.invokeMethod<void>(
        'setClipboardSyncEnabled',
        {'enabled': enabled},
      ).catchError((Object _) {}),
    );
    if (!enabled) {
      _pendingIncomingClipboard = null;
      _stopClipboardPolling();
      sendProtocolMessage({'type': 'clipboard_sync_stop'});
      return;
    }
    sendProtocolMessage({'type': 'clipboard_sync_start'});
    _startClipboardPolling();
  }

  void _startClipboardPolling() {
    _clipboardPollTimer?.cancel();
    if (!_clipboardSyncRequested || !_appInForeground || _disposed) return;
    _clipboardPollTimer = Timer.periodic(
      const Duration(milliseconds: 1500),
      (_) => _pollPhoneClipboard(),
    );
    _pollPhoneClipboard();
  }

  void _stopClipboardPolling() {
    _clipboardPollTimer?.cancel();
    _clipboardPollTimer = null;
  }

  Future<void> _pollPhoneClipboard() async {
    if (!_clipboardSyncRequested || !_appInForeground || !connected.value) {
      return;
    }
    try {
      final pending = _pendingIncomingClipboard;
      if (pending != null) {
        final current = await Clipboard.getData('text/plain');
        final currentText = current?.text;
        if (currentText != null &&
            currentText.length <= 4096 &&
            currentText != _lastPhoneClipboard &&
            currentText != pending) {
          // A new local copy made while Android blocked background writes wins.
          _pendingIncomingClipboard = null;
          _lastPhoneClipboard = currentText;
          sendProtocolMessage({
            'type': 'clipboard_update',
            'text': currentText,
          });
          return;
        }
        await _applyIncomingClipboard(pending);
        if (_pendingIncomingClipboard != null) return;
      }
      final data = await Clipboard.getData('text/plain');
      final text = data?.text;
      if (text == null || text.length > 4096 || text == _lastPhoneClipboard) {
        return;
      }
      _lastPhoneClipboard = text;
      sendProtocolMessage({'type': 'clipboard_update', 'text': text});
    } on PlatformException {
      // Android may restrict clipboard reads while the app is not foregrounded.
    } on MissingPluginException {
      // Clipboard access is unavailable in non-Android tests.
    }
  }

  Future<void> _applyIncomingClipboard(String text) async {
    try {
      await Clipboard.setData(ClipboardData(text: text));
      _lastPhoneClipboard = text;
      if (_pendingIncomingClipboard == text) {
        _pendingIncomingClipboard = null;
      }
    } on PlatformException {
      _pendingIncomingClipboard = text;
    } on MissingPluginException {
      _pendingIncomingClipboard = text;
    } catch (_) {
      _pendingIncomingClipboard = text;
    }
  }

  void onAppPaused() {
    _appInForeground = false;
    _stopClipboardPolling();
  }

  /// Called when Android returns to the foreground. It discards stale retry
  /// timers, resets the heartbeat deadline and immediately verifies the stream.
  void onAppResumed() {
    _appInForeground = true;
    if (_clipboardSyncRequested) _startClipboardPolling();
    if (_disposed || _sessionEnded) return;
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    if (connected.value && _socket?.readyState == WebSocket.open) {
      _lastPong = DateTime.now();
      _sendHeartbeat();
      if (_monitorRequested) {
        _socket?.add(jsonEncode({'type': 'monitor_start'}));
      }
      if (_clipboardSyncRequested) {
        _socket?.add(jsonEncode({'type': 'clipboard_sync_start'}));
      }
      return;
    }
    connect();
  }

  void _sendHeartbeat() {
    final socket = _socket;
    if (socket == null || socket.readyState != WebSocket.open) return;
    if (DateTime.now().difference(_lastPong) > const Duration(seconds: 10)) {
      socket.close();
      return;
    }
    try {
      socket.add(jsonEncode({'type': 'ping'}));
    } catch (_) {
      socket.close();
    }
  }

  void setMode(String mode) {
    final nextMode = mode == 'mouse' ? 'mouse' : 'gamepad';
    if (_mode == nextMode) {
      if (_dirty) _scheduleFlush(immediate: true);
      return;
    }
    _mode = nextMode;
    _scheduleFlush(immediate: true);
  }

  void startMonitor() {
    _monitorRequested = true;
    final socket = _socket;
    if (connected.value &&
        socket != null &&
        socket.readyState == WebSocket.open) {
      socket.add(jsonEncode({'type': 'monitor_start'}));
    }
  }

  void stopMonitor() {
    _monitorRequested = false;
    final socket = _socket;
    if (socket != null && socket.readyState == WebSocket.open) {
      socket.add(jsonEncode({'type': 'monitor_stop'}));
    }
    monitorData.value = null;
  }

  void sendProtocolMessage(Map<String, Object?> message) {
    final socket = _socket;
    if (!connected.value ||
        socket == null ||
        socket.readyState != WebSocket.open) {
      return;
    }
    try {
      socket.add(jsonEncode(message));
    } catch (_) {
      status.value = 'Reconnecting';
    }
  }

  void setButton(String key, bool pressed) {
    if (!_buttons.containsKey(key)) return;
    final nextValue = pressed ? 1 : 0;
    final modeChanged = _mode != 'gamepad';
    if (!modeChanged && _buttons[key] == nextValue) {
      if (_dirty) _scheduleFlush(immediate: true);
      return;
    }
    _mode = 'gamepad';
    _buttons[key] = nextValue;
    _scheduleFlush(immediate: true);
  }

  void setAnalog(String key, double value, {bool immediate = false}) {
    if (!_analog.containsKey(key)) return;
    final nextValue = value.round().clamp(0, 255).toInt();
    final modeChanged = _mode != 'gamepad';
    if (!modeChanged && _analog[key] == nextValue) {
      if (immediate && _dirty) _scheduleFlush(immediate: true);
      return;
    }
    _mode = 'gamepad';
    _analog[key] = nextValue;
    _scheduleFlush(immediate: immediate);
  }

  void setStick(String stick, double x, double y) {
    if (stick != 'left' && stick != 'right') return;
    final xKey = '${stick}_x';
    final yKey = '${stick}_y';
    final nextX = MotionAxisMapper.toGamepadAxisByte(x);
    final nextY = MotionAxisMapper.toGamepadAxisByte(y);
    final modeChanged = _mode != 'gamepad';
    if (!modeChanged &&
        _joystick[xKey] == nextX &&
        _joystick[yKey] == nextY) {
      return;
    }
    _mode = 'gamepad';
    _joystick[xKey] = nextX;
    _joystick[yKey] = nextY;
    _scheduleFlush();
  }

  void moveMouse(double dx, double dy) {
    _mode = 'mouse';
    _fractionalDx += dx;
    _fractionalDy += dy;

    final integralDx = _fractionalDx.truncate();
    final integralDy = _fractionalDy.truncate();
    _fractionalDx -= integralDx;
    _fractionalDy -= integralDy;

    if (integralDx == 0 && integralDy == 0) return;

    final nextDx = (_mouse['dx']! + integralDx).clamp(-2048, 2048).toInt();
    final nextDy = (_mouse['dy']! + integralDy).clamp(-2048, 2048).toInt();
    _mouse['dx'] = nextDx;
    _mouse['dy'] = nextDy;
    if (nextDx.abs() == 2048) _fractionalDx = 0;
    if (nextDy.abs() == 2048) _fractionalDy = 0;
    // Coalesce high-frequency pointer and sensor samples into one bounded
    // frame. This prevents a full JSON state snapshot for every touch event
    // from building up in the WebSocket sink.
    _scheduleFlush();
  }

  void setMouseButton(String key, bool pressed) {
    if (!const {'left', 'right', 'middle'}.contains(key)) return;
    final nextValue = pressed ? 1 : 0;
    final modeChanged = _mode != 'mouse';
    if (!modeChanged && _mouse[key] == nextValue) {
      if (_dirty) _scheduleFlush(immediate: true);
      return;
    }
    _mode = 'mouse';
    _mouse[key] = nextValue;
    _scheduleFlush(immediate: true);
  }

  void scroll(int amount) {
    _mode = 'mouse';
    _mouse['scroll'] = (_mouse['scroll']! + amount).clamp(-20, 20).toInt();
    // Scroll deltas are accumulated and flushed with the next input frame.
    _scheduleFlush();
  }

  void releaseAll() {
    _resetInput();
    // Lifecycle/navigation cleanup is a safety edge, not a continuous sample.
    // Flush immediately so Android suspension cannot strand a held control.
    _scheduleFlush(immediate: true);
  }

  void _resetInput() {
    for (final key in _buttons.keys) {
      _buttons[key] = 0;
    }
    for (final key in _analog.keys) {
      _analog[key] = 0;
    }
    for (final key in _joystick.keys) {
      _joystick[key] = 128;
    }
    for (final key in _mouse.keys) {
      _mouse[key] = 0;
    }
    _fractionalDx = 0;
    _fractionalDy = 0;
    _mode = 'gamepad';
    _dirty = true;
  }

  void _scheduleFlush({bool immediate = false}) {
    _dirty = true;
    if (_disposed) return;
    if (immediate) {
      _flushTimer?.cancel();
      _flushTimer = null;
      _flush();
      return;
    }
    if (_flushTimer != null) return;
    _flushTimer = Timer(const Duration(milliseconds: 8), _flush);
  }

  void _flush() {
    _flushTimer = null;
    final socket = _socket;
    if (!_dirty) return;
    if (socket == null || socket.readyState != WebSocket.open) {
      if (onStateFrame != null) {
        _emitTestStateFrame();
        return;
      }
      _scheduleHttpFallback();
      return;
    }
    final payload = _stateSnapshot();

    // Consume relative movement only after the state frame was accepted by
    // the WebSocket sink. Never replay stale motion after a failed send.
    try {
      socket.add(jsonEncode({'type': 'state', 'state': payload}));
      _mouse['dx'] = 0;
      _mouse['dy'] = 0;
      _mouse['scroll'] = 0;
      _dirty = false;
    } catch (_) {
      _dirty = true;
      socket.close();
    }
  }

  void _emitTestStateFrame() {
    final payload = _stateSnapshot();
    try {
      onStateFrame?.call(payload);
      _mouse['dx'] = 0;
      _mouse['dy'] = 0;
      _mouse['scroll'] = 0;
      _dirty = false;
    } catch (_) {
      _dirty = true;
    }
  }

  /// Matches the Web Companion's HTTP fallback. One request may be in flight
  /// at a time and the client sends at most 20 snapshots per second.
  void _scheduleHttpFallback() {
    if (_disposed ||
        _sessionEnded ||
        !_dirty ||
        _fallbackSending ||
        _fallbackTimer != null) {
      return;
    }
    final lastSend = _lastFallbackSend;
    final elapsed = lastSend == null
        ? const Duration(milliseconds: 50)
        : DateTime.now().difference(lastSend);
    final wait = elapsed >= const Duration(milliseconds: 50)
        ? Duration.zero
        : const Duration(milliseconds: 50) - elapsed;
    _fallbackTimer = Timer(wait, _sendHttpFallback);
  }

  Future<void> _sendHttpFallback() async {
    _fallbackTimer = null;
    if (_disposed || _sessionEnded || !_dirty || _fallbackSending) return;
    final socket = _socket;
    if (socket != null && socket.readyState == WebSocket.open) {
      _flush();
      return;
    }

    _fallbackSending = true;
    _lastFallbackSend = DateTime.now();
    final payload = _stateSnapshot();
    _mouse['dx'] = 0;
    _mouse['dy'] = 0;
    _mouse['scroll'] = 0;
    _dirty = false;
    try {
      final client = _fallbackClient ??= _newPinnedClient(
        const Duration(seconds: 3),
      );
      final uri = session.baseUri.replace(
        scheme: 'https',
        path: '/api/state',
        query: null,
        fragment: null,
      );
      final request = await client
          .postUrl(uri)
          .timeout(const Duration(seconds: 3));
      request.headers
        ..set(HttpHeaders.authorizationHeader, 'Bearer ${session.token}')
        ..contentType = ContentType.json;
      request.add(utf8.encode(jsonEncode(payload)));
      final response = await request.close().timeout(
        const Duration(seconds: 3),
      );
      await response.drain<void>().timeout(const Duration(seconds: 3));
      if (response.statusCode == HttpStatus.unauthorized) {
        _needsResume = true;
        _scheduleReconnect();
      } else if (response.statusCode < 200 || response.statusCode >= 300) {
        status.value = 'Reconnecting';
      }
    } catch (_) {
      // Drop this relative-motion frame and wait for fresh user input.
      status.value = 'Reconnecting';
    } finally {
      _fallbackSending = false;
      if (_dirty) {
        _scheduleHttpFallback();
      }
    }
  }

  Map<String, Object> _stateSnapshot() => {
    'mode': _mode,
    'buttons': Map<String, int>.from(_buttons),
    'analog': Map<String, int>.from(_analog),
    'joystick': Map<String, int>.from(_joystick),
    'mouse': Map<String, int>.from(_mouse),
  };

  HttpClient _newPinnedClient(Duration timeout) {
    final client = HttpClient()
      ..connectionTimeout = timeout
      ..idleTimeout = const Duration(seconds: 0);
    final fingerprint = _normalize(session.fingerprint);
    client.badCertificateCallback = (certificate, host, port) {
      final actual = sha256.convert(certificate.der).toString();
      return _normalize(actual) == fingerprint;
    };
    return client;
  }

  void _endSession(String reason) {
    _sessionEnded = true;
    _sessionEndStatus = reason;
    connected.value = false;
    status.value = reason;
    _reconnectTimer?.cancel();
    _heartbeatTimer?.cancel();
    _fallbackTimer?.cancel();
    _stableConnectionTimer?.cancel();
    _socket?.close();
  }

  String _normalize(String value) {
    return value.toLowerCase().replaceAll(RegExp(r'[:\s-]'), '');
  }

  Future<void> dispose() async {
    if (_disposed) return;
    _disposed = true;
    _reconnectTimer?.cancel();
    _heartbeatTimer?.cancel();
    _flushTimer?.cancel();
    _fallbackTimer?.cancel();
    _stableConnectionTimer?.cancel();
    _stopClipboardPolling();

    final socket = _socket;
    _socket = null;
    connected.value = false;
    status.value = 'Disconnected';
    _subscription?.cancel();
    _subscription = null;

    if (socket != null && socket.readyState == WebSocket.open) {
      try {
        if (_monitorRequested) {
          socket.add(jsonEncode({'type': 'monitor_stop'}));
        }
        if (_clipboardSyncRequested) {
          socket.add(jsonEncode({'type': 'clipboard_sync_stop'}));
        }
        socket.add(
          jsonEncode({
            'type': 'state',
            'state': {
              'mode': 'gamepad',
              'buttons': {for (final key in _buttons.keys) key: 0},
              'analog': {'L2': 0, 'R2': 0},
              'joystick': {
                'left_x': 128,
                'left_y': 128,
                'right_x': 128,
                'right_y': 128,
              },
              'mouse': {
                'dx': 0,
                'dy': 0,
                'scroll': 0,
                'left': 0,
                'right': 0,
                'middle': 0,
              },
            },
          }),
        );
        await Future<void>.delayed(const Duration(milliseconds: 20));
        await socket.close();
      } catch (_) {
        // Closing the server stream also releases all held input.
      }
    }
    _client?.close(force: true);
    _client = null;
    _fallbackClient?.close(force: true);
    _fallbackClient = null;
    status.dispose();
    connected.dispose();
    monitorData.dispose();
    layoutPreview.dispose();
    clipboardSyncEnabled.dispose();
    clipboardUpdates.dispose();
    transferRequests.dispose();
  }
}
