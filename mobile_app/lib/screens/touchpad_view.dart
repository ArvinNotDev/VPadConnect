import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:material_ui/material_ui.dart';
import 'package:sensors_plus/sensors_plus.dart';

import '../core/theme/app_theme.dart';
import '../services/remote_input_service.dart';
import '../core/motion_axis_mapper.dart';
import '../core/display_motion_service.dart';
import '../core/pointer_capture_gesture_recognizer.dart';

class TouchpadView extends StatefulWidget {
  const TouchpadView({
    required this.input,
    this.active = true,
    this.onFocusModeChanged,
    super.key,
  });

  final RemoteInputService input;
  final bool active;
  final ValueChanged<bool>? onFocusModeChanged;

  @override
  State<TouchpadView> createState() => _TouchpadViewState();
}

class _TouchpadViewState extends State<TouchpadView>
    with WidgetsBindingObserver {
  static const FlutterSecureStorage _settingsStorage =
      FlutterSecureStorage();
  static const String _tapRecognitionDelayStorageKey =
      'touchpad.tapRecognitionDelayMs';
  static const String _reverseScrollStorageKey = 'touchpad.reverseScroll';

  final Map<int, _TouchPoint> _active = {};
  final List<_TouchPoint> _gesturePoints = [];
  final AirMouseMotionProcessor _airMouseProcessor = AirMouseMotionProcessor(
    sensitivity: 2.0,
  );
  final List<MotionRates> _calibrationSamples = [];
  final Set<String> _pressedClickButtons = {};

  StreamSubscription<GyroscopeEvent>? _gyroSubscription;
  final Map<String, Timer> _clickReleaseTimers = {};
  DateTime? _lastTapAt;
  DateTime? _lastGyroscopeAt;
  Offset? _lastTapPosition;

  int? _tapDragPointer;
  int? _draggingPointer;
  Timer? _tapDragTimer;
  Timer? _pendingTapTimer;
  Timer? _secondClickTimer;
  int _screenRotationDegrees = 0;
  bool _gestureHadMultiple = false;
  bool _twoFingerTapCandidate = false;
  bool _airMouseEnabled = false;
  bool _calibrating = false;
  bool _tapToClick = true;
  bool _reverseScroll = false;
  int _tapRecognitionDelayMs = 450;
  bool _focusMode = false;

  double _scrollAccumulator = 0;
  double _sensitivity = 1.7;
  double _scrollSensitivity = 2.0;
  double _airSensitivity = 2.0;
  String _airStatus = 'Air Mouse is off';

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _refreshDisplayRotation();
    _loadTapRecognitionDelay();
    _loadReverseScroll();
  }

  Future<void> _loadReverseScroll() async {
    try {
      final stored = await _settingsStorage.read(
        key: _reverseScrollStorageKey,
      );
      if (!mounted || stored == null) return;
      final enabled = stored == 'true';
      if (enabled != _reverseScroll) {
        setState(() => _reverseScroll = enabled);
      }
    } catch (_) {
      // Keep the default direction if secure storage is unavailable.
    }
  }

  Future<void> _persistReverseScroll(bool enabled) async {
    try {
      await _settingsStorage.write(
        key: _reverseScrollStorageKey,
        value: enabled.toString(),
      );
    } catch (_) {
      // The in-memory setting remains usable when storage is unavailable.
    }
  }

  Future<void> _loadTapRecognitionDelay() async {
    try {
      final stored = await _settingsStorage.read(
        key: _tapRecognitionDelayStorageKey,
      );
      final parsed = int.tryParse(stored ?? '');
      if (parsed == null || !mounted) return;
      final normalized = parsed.clamp(100, 500).toInt();
      if (normalized == _tapRecognitionDelayMs) return;
      setState(() => _tapRecognitionDelayMs = normalized);
      if (_pendingTapTimer?.isActive ?? false) {
        _schedulePendingSingleTap();
      }
    } catch (_) {
      // Keep the backward-compatible default if secure storage is unavailable.
    }
  }

  Future<void> _persistTapRecognitionDelay(int milliseconds) async {
    try {
      await _settingsStorage.write(
        key: _tapRecognitionDelayStorageKey,
        value: milliseconds.clamp(100, 500).toString(),
      );
    } catch (_) {
      // The in-memory setting remains usable when storage is unavailable.
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _refreshDisplayRotation();
  }

  @override
  void didChangeMetrics() => _refreshDisplayRotation();

  Future<void> _refreshDisplayRotation() async {
    try {
      final nextRotation = await DisplayMotionService.displayRotationDegrees();
      if (!mounted || nextRotation == _screenRotationDegrees) return;
      _screenRotationDegrees = nextRotation;
      _airMouseProcessor.clearCalibration();
      _lastGyroscopeAt = null;
      _calibrationSamples.clear();
      _calibrating = false;
      if (_airMouseEnabled) {
        _airStatus = 'Display rotated. Hold the phone still and recalibrate.';
      }
    } on MissingPluginException {
      // Non-Android widget tests and previews have no native motion bridge.
    } on PlatformException {
      // Keep the last known rotation on platform errors.
    }
  }

  @override
  void didUpdateWidget(covariant TouchpadView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.active && !widget.active) {
      _stopAirMouse();
      _releaseGestureState();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _gyroSubscription?.cancel();
    _tapDragTimer?.cancel();
    _pendingTapTimer?.cancel();
    _secondClickTimer?.cancel();
    for (final timer in _clickReleaseTimers.values) {
      timer.cancel();
    }
    _clickReleaseTimers.clear();
    widget.input.releaseAll();
    super.dispose();
  }

  void _pointerDown(PointerDownEvent event) {
    final now = DateTime.now();
    if (_active.isEmpty) {
      _gesturePoints.clear();
      _gestureHadMultiple = false;
      _twoFingerTapCandidate = false;
      _scrollAccumulator = 0;
      _draggingPointer = null;

      final isSecondTap =
          _tapToClick &&
          (_pendingTapTimer?.isActive ?? false) &&
          _lastTapAt != null &&
          _lastTapPosition != null &&
          (event.localPosition - _lastTapPosition!).distance <= 36;

      if (isSecondTap) {
        _pendingTapTimer?.cancel();
        _pendingTapTimer = null;
        _tapDragPointer = event.pointer;
      } else {
        if (_pendingTapTimer?.isActive ?? false) {
          _pendingTapTimer?.cancel();
          _pendingTapTimer = null;
          _click('left');
        }
        _lastTapAt = null;
        _lastTapPosition = null;
        _tapDragPointer = null;
      }
    } else {
      _gestureHadMultiple = true;
      if (_tapDragPointer != null) {
        _pendingTapTimer?.cancel();
        _pendingTapTimer = null;
        _click('left');
        _lastTapAt = null;
        _lastTapPosition = null;
      }
      _tapDragPointer = null;
      final first = _active.values.first;
      _twoFingerTapCandidate =
          _active.length == 1 &&
          now.difference(first.startedAt).inMilliseconds <= 150 &&
          !first.moved;
    }

    final point = _TouchPoint(
      start: event.localPosition,
      current: event.localPosition,
      startedAt: now,
    );
    _active[event.pointer] = point;
    _gesturePoints.add(point);
    if (_tapDragPointer == event.pointer) {
      _tapDragTimer?.cancel();
      _tapDragTimer = Timer(const Duration(milliseconds: 150), () {
        if (_tapDragPointer != event.pointer ||
            _active.length != 1 ||
            !_active.containsKey(event.pointer)) {
          return;
        }
        _tapDragTimer = null;
        _tapDragPointer = null;
        _lastTapAt = null;
        _lastTapPosition = null;
        _draggingPointer = event.pointer;
        _clickReleaseTimers.remove('left')?.cancel();
        if (_pressedClickButtons.add('left')) {
          widget.input.setMouseButton('left', true);
        }
      });
    }
    widget.input.setMode('mouse');
  }

  @visibleForTesting
  void dispatchTestPointerDown(int pointer, Offset position) {
    _pointerDown(PointerDownEvent(pointer: pointer, position: position));
  }

  @visibleForTesting
  void dispatchTestPointerMove(int pointer, Offset position) {
    _pointerMove(PointerMoveEvent(pointer: pointer, position: position));
  }

  @visibleForTesting
  void dispatchTestPointerUp(int pointer, Offset position) {
    _pointerUp(PointerUpEvent(pointer: pointer, position: position));
  }

  @visibleForTesting
  void dispatchTestPointerCancel(int pointer, Offset position) {
    _pointerCancel(PointerCancelEvent(pointer: pointer, position: position));
  }

  @visibleForTesting
  void setTapRecognitionDelayForTesting(int milliseconds) {
    _tapRecognitionDelayMs = milliseconds.clamp(100, 500).toInt();
  }

  void _pointerMove(PointerMoveEvent event) {
    final point = _active[event.pointer];
    if (point == null) return;

    final previous = point.current;
    final delta = event.localPosition - previous;
    point.current = event.localPosition;
    if ((event.localPosition - point.start).distance > 8) {
      point.moved = true;
    }

    if (_active.length >= 2) {
      _gestureHadMultiple = true;
      if ((event.localPosition - point.start).distance > 8) {
        _twoFingerTapCandidate = false;
      }
      if (!_twoFingerTapCandidate) {
        _scrollAccumulator +=
            -delta.dy *
            _scrollSensitivity *
            (_reverseScroll ? -1 : 1) /
            _active.length;
        final steps = _scrollAccumulator < 0
            ? _scrollAccumulator.ceil()
            : _scrollAccumulator.floor();
        if (steps != 0) {
          _scrollAccumulator -= steps;
          widget.input.scroll(steps.clamp(-20, 20).toInt());
        }
      }
      return;
    }

    // Once a gesture becomes multi-touch, the remaining finger must not turn
    // into an accidental one-finger pointer drag.
    if (_gestureHadMultiple || _airMouseEnabled) return;

    if (_draggingPointer == event.pointer) {
      widget.input.moveMouse(delta.dx * _sensitivity, delta.dy * _sensitivity);
      return;
    }

    if (_tapDragPointer == event.pointer) {
      if (!point.moved) return;
      _tapDragTimer?.cancel();
      _tapDragTimer = null;
      _tapDragPointer = null;
      _lastTapAt = null;
      _lastTapPosition = null;
      _draggingPointer = event.pointer;
      _clickReleaseTimers.remove('left')?.cancel();
      if (_pressedClickButtons.add('left')) {
        widget.input.setMouseButton('left', true);
      }
    }

    widget.input.moveMouse(delta.dx * _sensitivity, delta.dy * _sensitivity);
  }

  void _pointerUp(PointerEvent event) {
    final point = _active[event.pointer];
    if (point == null) return;
    point.endedAt = DateTime.now();

    final wasDragging = _draggingPointer == event.pointer;
    _active.remove(event.pointer);

    if (wasDragging) {
      _draggingPointer = null;
      _pressedClickButtons.remove('left');
      widget.input.setMouseButton('left', false);
      _tapDragPointer = null;
      _lastTapAt = null;
    }

    if (_active.isNotEmpty) return;

    if (_gestureHadMultiple) {
      final validTwoFingerTap =
          _twoFingerTapCandidate &&
          _gesturePoints.length == 2 &&
          _gesturePoints.every((item) {
            final ended = item.endedAt;
            return ended != null &&
                !item.moved &&
                ended.difference(item.startedAt).inMilliseconds <= 280;
          }) &&
          _gesturePoints[0].startedAt
                  .difference(_gesturePoints[1].startedAt)
                  .inMilliseconds
                  .abs() <=
              150 &&
          _gesturePoints[0].endedAt!
                  .difference(_gesturePoints[1].endedAt!)
                  .inMilliseconds
                  .abs() <=
              180;
      if (validTwoFingerTap) {
        _click('right');
      }
      _lastTapAt = null;
      _lastTapPosition = null;
    } else if (!wasDragging) {
      final duration = point.endedAt!
          .difference(point.startedAt)
          .inMilliseconds;
      final isTap = !point.moved && duration < 280;
      if (isTap && _tapToClick) {
        if (_tapDragPointer == event.pointer) {
          _click('left');
          _secondClickTimer?.cancel();
          _secondClickTimer = Timer(const Duration(milliseconds: 100), () {
            _secondClickTimer = null;
            _click('left');
          });
          _lastTapAt = null;
          _lastTapPosition = null;
        } else {
          _lastTapAt = point.endedAt;
          _lastTapPosition = point.start;
          _schedulePendingSingleTap();
        }
      } else {
        _lastTapAt = null;
        _lastTapPosition = null;
      }
    }

    _resetGestureTracking();
  }

  void _schedulePendingSingleTap() {
    _pendingTapTimer?.cancel();
    final tapAt = _lastTapAt;
    if (tapAt == null) return;

    final elapsed = DateTime.now().difference(tapAt).inMilliseconds;
    final remaining = _tapRecognitionDelayMs - elapsed;
    if (remaining <= 0) {
      _dispatchPendingSingleTap();
      return;
    }

    _pendingTapTimer = Timer(
      Duration(milliseconds: remaining),
      _dispatchPendingSingleTap,
    );
  }

  void _dispatchPendingSingleTap() {
    _pendingTapTimer = null;
    _lastTapAt = null;
    _lastTapPosition = null;
    _click('left');
  }

  void _pointerCancel(PointerCancelEvent event) {
    if (!_active.containsKey(event.pointer)) return;
    _tapDragTimer?.cancel();
    _tapDragTimer = null;
    _active.clear();
    if (_draggingPointer != null || _pressedClickButtons.contains('left')) {
      _pressedClickButtons.remove('left');
      _clickReleaseTimers.remove('left')?.cancel();
      widget.input.setMouseButton('left', false);
    }
    for (final button in _pressedClickButtons.toList(growable: false)) {
      _clickReleaseTimers.remove(button)?.cancel();
      widget.input.setMouseButton(button, false);
    }
    _pressedClickButtons.clear();
    _tapDragPointer = null;
    _lastTapAt = null;
    _lastTapPosition = null;
    _gestureHadMultiple = true;
    _twoFingerTapCandidate = false;
    if (_active.isEmpty) _resetGestureTracking();
  }

  void _resetGestureTracking() {
    _tapDragTimer?.cancel();
    _tapDragTimer = null;
    _gesturePoints.clear();
    _gestureHadMultiple = false;
    _twoFingerTapCandidate = false;
    _scrollAccumulator = 0;
    _tapDragPointer = null;
    _draggingPointer = null;
  }

  void _releaseGestureState() {
    _pendingTapTimer?.cancel();
    _pendingTapTimer = null;
    _secondClickTimer?.cancel();
    _secondClickTimer = null;
    _tapDragTimer?.cancel();
    _tapDragTimer = null;
    for (final timer in _clickReleaseTimers.values) {
      timer.cancel();
    }
    _clickReleaseTimers.clear();
    _pressedClickButtons.clear();
    _active.clear();
    _resetGestureTracking();
    widget.input.setMouseButton('left', false);
    widget.input.setMouseButton('right', false);
    widget.input.setMouseButton('middle', false);
  }

  void _click(String button) {
    if (button == 'right') {
      widget.input.setMouseButton('left', false);
    }
    _clickReleaseTimers.remove(button)?.cancel();
    if (_pressedClickButtons.remove(button)) {
      // Separate rapid taps with an explicit up edge so a double click cannot
      // collapse into one long button hold in the current state snapshot.
      widget.input.setMouseButton(button, false);
    }
    _pressedClickButtons.add(button);
    widget.input.setMouseButton(button, true);
    _clickReleaseTimers[button] = Timer(const Duration(milliseconds: 100), () {
      _clickReleaseTimers.remove(button);
      _pressedClickButtons.remove(button);
      widget.input.setMouseButton(button, false);
    });
  }

  void _toggleAirMouse() {
    if (!widget.active) return;
    if (_airMouseEnabled) {
      _stopAirMouse();
      return;
    }

    _airMouseProcessor
      ..sensitivity = _airSensitivity
      ..clearCalibration();
    _calibrationSamples.clear();
    _lastGyroscopeAt = null;
    _calibrating = false;
    setState(() {
      _airMouseEnabled = true;
      _airStatus =
          'Air Mouse enabled. Hold still and calibrate for best accuracy.';
    });
    widget.input.setMode('mouse');
    _gyroSubscription =
        gyroscopeEventStream(
          samplingPeriod: SensorInterval.fastestInterval,
        ).listen(
          _onGyroscope,
          onError: (Object error) {
            if (!mounted) return;
            _stopAirMouse();
            setState(() {
              _airStatus = 'Motion sensor is unavailable on this device.';
            });
          },
          cancelOnError: true,
        );
  }

  void _stopAirMouse() {
    _gyroSubscription?.cancel();
    _gyroSubscription = null;
    _calibrating = false;
    _lastGyroscopeAt = null;
    if (_airMouseEnabled && mounted) {
      setState(() {
        _airMouseEnabled = false;
        _airStatus = 'Air Mouse is off';
      });
    } else {
      _airMouseEnabled = false;
    }
    _airMouseProcessor.resetFilters();
    widget.input.setMouseButton('left', false);
    widget.input.setMouseButton('right', false);
    widget.input.setMouseButton('middle', false);
  }

  void _onGyroscope(GyroscopeEvent event) {
    if (!mounted || !_airMouseEnabled || !widget.active) return;

    final rates = MotionAxisMapper.airMouseFromAndroidGyroscope(
      x: event.x,
      y: event.y,
      z: event.z,
      rotation: DisplayQuarterTurn.fromDegrees(_screenRotationDegrees),
    );

    if (_calibrating) {
      _calibrationSamples.add(rates);
      if (_calibrationSamples.length >= 30) {
        _airMouseProcessor.calibrate(_calibrationSamples);
        _calibrationSamples.clear();
        _calibrating = false;
        _lastGyroscopeAt = event.timestamp;
        setState(() {
          _airStatus =
              'Air Mouse calibrated. Rotate the phone to move the pointer.';
        });
      }
      return;
    }

    final now = event.timestamp;
    final dt = _lastGyroscopeAt == null
        ? 1 / 60
        : now.difference(_lastGyroscopeAt!).inMicroseconds / 1000000.0;
    _lastGyroscopeAt = now;

    final movement = _airMouseProcessor..sensitivity = _airSensitivity;
    final delta = movement.update(rates, dt);
    if (delta.dx != 0 || delta.dy != 0) {
      widget.input.moveMouse(delta.dx.toDouble(), delta.dy.toDouble());
    }

    if (_airStatus.startsWith('Air Mouse enabled')) {
      setState(() {
        _airStatus =
            'Air Mouse active · gyro tracking · calibrated motion acceleration';
      });
    }
  }

  void _calibrateAirMouse() {
    if (!_airMouseEnabled) {
      setState(() => _airStatus = 'Enable Air Mouse before calibration.');
      return;
    }
    _calibrationSamples.clear();
    _lastGyroscopeAt = null;
    _calibrating = true;
    setState(() {
      _airStatus = 'Hold the phone still while 30 gyro samples are collected…';
    });
  }

  void _setFocusMode(bool enabled) {
    if (_focusMode == enabled) return;
    setState(() => _focusMode = enabled);
    widget.onFocusModeChanged?.call(enabled);
  }

  @override
  Widget build(BuildContext context) {
    final screenHeight = MediaQuery.sizeOf(context).height;
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppTheme.contentMaxWidth),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 12, 18, 24),
      children: [
        Row(
          children: [
            const Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  _Eyebrow('POINTER CONTROL'),
                  SizedBox(height: 5),
                  Text(
                    'Touchpad',
                    style: TextStyle(fontSize: 26, fontWeight: FontWeight.w900),
                  ),
                ],
              ),
            ),
            IconButton.filledTonal(
              tooltip: _focusMode ? 'Exit touchpad focus' : 'Touchpad focus',
              onPressed: () => _setFocusMode(!_focusMode),
              icon: Icon(
                _focusMode
                    ? Icons.close_fullscreen_rounded
                    : Icons.open_in_full_rounded,
              ),
            ),
          ],
        ),
        if (!_focusMode) ...[
          const SizedBox(height: 5),
          const Text(
            'Laptop-style gestures for precise desktop control.',
            style: TextStyle(color: AppTheme.muted, fontSize: 12),
          ),
        ],
        const SizedBox(height: 16),
        Container(
          height: _focusMode ? (screenHeight * .68).clamp(300.0, 700.0) : 260,
          clipBehavior: Clip.antiAlias,
          decoration: BoxDecoration(
            color: AppTheme.navigation,
            borderRadius: BorderRadius.circular(24),
            border: Border.all(color: AppTheme.outline),
          ),
          child: RawGestureDetector(
            key: const ValueKey('touchpad-surface'),
            behavior: HitTestBehavior.opaque,
            gestures: {
              PointerCaptureGestureRecognizer:
                  GestureRecognizerFactoryWithHandlers<
                    PointerCaptureGestureRecognizer
                  >(PointerCaptureGestureRecognizer.new, (recognizer) {}),
            },
            child: Listener(
              behavior: HitTestBehavior.opaque,
              onPointerDown: _pointerDown,
              onPointerMove: _pointerMove,
              onPointerUp: _pointerUp,
              onPointerCancel: _pointerCancel,
              child: Stack(
                children: [
                  const Positioned.fill(
                    child: CustomPaint(painter: _TouchGridPainter()),
                  ),
                  Center(
                    child: IgnorePointer(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            _airMouseEnabled
                                ? Icons.explore_rounded
                                : Icons.touch_app_rounded,
                            color: AppTheme.primary,
                            size: 38,
                          ),
                          const SizedBox(height: 9),
                          Text(
                            _airMouseEnabled
                                ? 'AIR MOUSE ACTIVE'
                                : 'TOUCH SURFACE',
                            style: const TextStyle(
                              color: AppTheme.subtle,
                              fontWeight: FontWeight.w900,
                              letterSpacing: 1.5,
                              fontSize: 10,
                            ),
                          ),
                          const SizedBox(height: 5),
                          const Text(
                            'One finger: move · Two fingers: scroll · Two-finger tap: right-click',
                            textAlign: TextAlign.center,
                            style: TextStyle(
                              color: AppTheme.subtle,
                              fontSize: 10,
                            ),
                          ),
                          const SizedBox(height: 3),
                          const Text(
                            'Double-tap and hold to drag',
                            style: TextStyle(
                              color: AppTheme.subtle,
                              fontSize: 10,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        if (_focusMode) ...[
          const SizedBox(height: 10),
          Center(
            child: TextButton.icon(
              onPressed: () => _setFocusMode(false),
              icon: const Icon(Icons.close_fullscreen_rounded, size: 18),
              label: const Text('Exit focus'),
            ),
          ),
        ] else ...[
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: _MouseButton(
                  label: 'Left click',
                  icon: Icons.mouse_rounded,
                  onTap: () => _click('left'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: _MouseButton(
                  label: 'Right click',
                  icon: Icons.more_horiz_rounded,
                  onTap: () => _click('right'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: _MouseButton(
                  label: 'Middle',
                  icon: Icons.circle_outlined,
                  onTap: () => _click('middle'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          _SettingsCard(
            title: 'Air Mouse',
            subtitle:
                'Low-latency gyro tracking with screen-rotation-aware axes.',
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: FilledButton.tonalIcon(
                        onPressed: widget.active ? _toggleAirMouse : null,
                        icon: Icon(
                          _airMouseEnabled
                              ? Icons.pause_rounded
                              : Icons.motion_photos_on_rounded,
                        ),
                        label: Text(
                          _airMouseEnabled
                              ? 'Disable Air Mouse'
                              : 'Enable Air Mouse',
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    OutlinedButton(
                      onPressed: _airMouseEnabled ? _calibrateAirMouse : null,
                      child: const Text('Calibrate'),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                Text(
                  _airStatus,
                  style: const TextStyle(
                    color: AppTheme.muted,
                    fontSize: 11,
                  ),
                ),
                const SizedBox(height: 8),
                _ValueSlider(
                  label: 'Air Mouse sensitivity',
                  value: _airSensitivity,
                  min: .5,
                  max: 5,
                  onChanged: (value) {
                    _airSensitivity = value;
                    _airMouseProcessor.sensitivity = value;
                    setState(() {});
                  },
                ),
              ],
            ),
          ),
          const SizedBox(height: 12),
          _SettingsCard(
            title: 'Touchpad preferences',
            subtitle: 'Adjust pointer speed, click timing and scrolling behavior.',
            child: Column(
              children: [
                _ValueSlider(
                  label: 'Pointer sensitivity',
                  value: _sensitivity,
                  min: .5,
                  max: 4,
                  onChanged: (value) => setState(() => _sensitivity = value),
                ),
                _ValueSlider(
                  label: 'Scroll sensitivity',
                  value: _scrollSensitivity,
                  min: .5,
                  max: 3,
                  onChanged: (value) =>
                      setState(() => _scrollSensitivity = value),
                ),
                _ValueSlider(
                  label: 'Tap recognition delay',
                  value: _tapRecognitionDelayMs.toDouble(),
                  min: 100,
                  max: 500,
                  divisions: 40,
                  valueSuffix: ' ms',
                  decimalPlaces: 0,
                  onChanged: (value) {
                    setState(() {
                      _tapRecognitionDelayMs = value.round();
                    });
                    if (_pendingTapTimer?.isActive ?? false) {
                      _schedulePendingSingleTap();
                    }
                  },
                  onChangeEnd: (value) =>
                      unawaited(_persistTapRecognitionDelay(value.round())),
                ),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: _tapToClick,
                  onChanged: (value) => setState(() => _tapToClick = value),
                  title: const Text(
                    'Tap to click',
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
                  ),
                  activeThumbColor: AppTheme.primary,
                ),
                SwitchListTile.adaptive(
                  contentPadding: EdgeInsets.zero,
                  value: _reverseScroll,
                  onChanged: (value) {
                    setState(() => _reverseScroll = value);
                    unawaited(_persistReverseScroll(value));
                  },
                  title: const Text(
                    'Reverse scrolling',
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
                  ),
                  activeThumbColor: AppTheme.primary,
                ),
              ],
            ),
          ),
        ],
          ],
        ),
      ),
    );
  }
}

class _TouchPoint {
  _TouchPoint({
    required this.start,
    required this.current,
    required this.startedAt,
  });

  final Offset start;
  final DateTime startedAt;
  Offset current;
  DateTime? endedAt;
  bool moved = false;
}

class _ValueSlider extends StatelessWidget {
  const _ValueSlider({
    required this.label,
    required this.value,
    required this.min,
    required this.max,
    required this.onChanged,
    this.divisions,
    this.onChangeEnd,
    this.valueSuffix = '×',
    this.decimalPlaces = 1,
  });

  final String label;
  final double value;
  final double min;
  final double max;
  final ValueChanged<double> onChanged;
  final int? divisions;
  final ValueChanged<double>? onChangeEnd;
  final String valueSuffix;
  final int decimalPlaces;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Row(
        children: [
          Expanded(
            child: Text(
              label,
              style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700),
            ),
          ),
          Text(
            '${value.toStringAsFixed(decimalPlaces)}$valueSuffix',
            style: const TextStyle(
              color: AppTheme.primary,
              fontSize: 11,
              fontWeight: FontWeight.w800,
            ),
          ),
        ],
      ),
      Slider(
        min: min,
        max: max,
        value: value,
        divisions: divisions,
        onChanged: onChanged,
        onChangeEnd: onChangeEnd,
      ),
    ],
  );
}

class _MouseButton extends StatelessWidget {
  const _MouseButton({
    required this.label,
    required this.icon,
    required this.onTap,
  });

  final String label;
  final IconData icon;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => OutlinedButton.icon(
    onPressed: onTap,
    icon: Icon(icon, size: 16),
    label: Text(label, style: const TextStyle(fontSize: 9)),
    style: OutlinedButton.styleFrom(
      minimumSize: const Size(48, 48),
      padding: const EdgeInsets.symmetric(horizontal: 5),
    ),
  );
}

class _SettingsCard extends StatelessWidget {
  const _SettingsCard({
    required this.title,
    required this.subtitle,
    required this.child,
  });

  final String title;
  final String subtitle;
  final Widget child;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(15),
    decoration: BoxDecoration(
      color: AppTheme.surface,
      borderRadius: BorderRadius.circular(AppTheme.cardRadius),
      border: Border.all(color: AppTheme.outline),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13),
        ),
        const SizedBox(height: 3),
        Text(
          subtitle,
          style: const TextStyle(color: AppTheme.muted, fontSize: 10),
        ),
        const SizedBox(height: 12),
        Material(type: MaterialType.transparency, child: child),
      ],
    ),
  );
}

class _Eyebrow extends StatelessWidget {
  const _Eyebrow(this.label);
  final String label;

  @override
  Widget build(BuildContext context) => Text(
    label,
    style: const TextStyle(
      color: AppTheme.cyan,
      fontSize: 9,
      fontWeight: FontWeight.w900,
      letterSpacing: 1.8,
    ),
  );
}

class _TouchGridPainter extends CustomPainter {
  const _TouchGridPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = AppTheme.outline.withValues(alpha: .23)
      ..strokeWidth = .6;
    const step = 28.0;
    for (double x = 0; x <= size.width; x += step) {
      canvas.drawLine(Offset(x, 0), Offset(x, size.height), paint);
    }
    for (double y = 0; y <= size.height; y += step) {
      canvas.drawLine(Offset(0, y), Offset(size.width, y), paint);
    }
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
