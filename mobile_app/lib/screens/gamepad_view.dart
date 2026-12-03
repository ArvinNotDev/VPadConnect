import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../core/theme/app_theme.dart';
import '../core/display_motion_service.dart';
import '../core/motion_axis_mapper.dart';
import '../core/pointer_capture_gesture_recognizer.dart';
import '../core/trigger_value.dart';
import '../services/remote_input_service.dart';

const _background = AppTheme.background;
const _panel = AppTheme.surface;
const _edge = AppTheme.outline;
const _ink = AppTheme.text;
const _muted = AppTheme.muted;
const _blue = AppTheme.primary;
const _green = AppTheme.success;
const _caption = TextStyle(
  color: _muted,
  fontSize: 11,
  fontWeight: FontWeight.w800,
  letterSpacing: .65,
);

// The enum is local to the UI; the desktop still receives the existing values.
enum _Preset {
  standard('Standard'),
  driving('Driving'),
  shooter('Shooter');

  const _Preset(this.label);
  final String label;
}

class GamepadView extends StatefulWidget {
  const GamepadView({
    required this.input,
    required this.gamepadAvailable,
    this.active = true,
    this.onImmersiveModeChanged,
    super.key,
  });

  final RemoteInputService input;
  final bool gamepadAvailable;
  final bool active;
  final ValueChanged<bool>? onImmersiveModeChanged;

  @override
  State<GamepadView> createState() => _GamepadViewState();
}

class _GamepadViewState extends State<GamepadView> with WidgetsBindingObserver {
  _Preset _preset = _Preset.standard;
  bool _playStationLayout = false;
  bool _foreground = true;
  int _controlEpoch = 0;
  bool _manualLeft = false;
  bool _immersiveMode = false;

  StreamSubscription<GravitySample>? _tiltSubscription;
  int _tiltEpoch = 0;
  int _motionTick = 0;
  int _rotationRequest = 0;
  bool _tiltEnabled = false;
  bool _needsTiltCenter = true;
  double _tiltCenter = 0;
  double _tiltAngle = 0;
  double _filteredTiltAngle = 0;
  double _tiltSensitivity = 1;
  int _screenRotationDegrees = 0;
  String _tiltStatus = 'Enable tilt to steer with your phone.';

  bool get _live => widget.active && _foreground;
  bool get _driving => _preset == _Preset.driving;
  bool get _shooter => _preset == _Preset.shooter;

  bool _accepts(int epoch) => mounted && _live && epoch == _controlEpoch;

  @override
  void initState() {
    super.initState();
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    _foreground = lifecycle == null || lifecycle == AppLifecycleState.resumed;
    WidgetsBinding.instance.addObserver(this);
    unawaited(_refreshDisplayRotation());
  }

  @override
  void didChangeMetrics() => unawaited(_refreshDisplayRotation());

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final foreground = state == AppLifecycleState.resumed;
    if (_foreground == foreground) return;
    setState(() {
      _foreground = foreground;
      if (!foreground && widget.active) _clearControls(widget.input);
    });
    if (foreground) unawaited(_refreshDisplayRotation());
  }

  @override
  void didUpdateWidget(covariant GamepadView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.input, widget.input) ||
        (oldWidget.active && !widget.active)) {
      _clearControls(oldWidget.input);
    }
    if (!oldWidget.active && widget.active) {
      unawaited(_refreshDisplayRotation());
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _controlEpoch++;
    _cancelTilt();
    widget.input.releaseAll();
    super.dispose();
  }

  void _clearControls(RemoteInputService input) {
    // Ignore cleanup callbacks from the retiring subtree. Release everything
    // once on its original service, not on a newly attached service.
    _controlEpoch++;
    _manualLeft = false;
    if (_tiltEnabled) _stopTilt('Tilt steering is off.');
    input.releaseAll();
  }

  void _setImmersiveMode(bool enabled) {
    if (_immersiveMode == enabled) return;
    setState(() => _immersiveMode = enabled);
    widget.onImmersiveModeChanged?.call(enabled);
  }

  void _selectPreset(_Preset preset) {
    if (!_live || preset == _preset) return;
    setState(() {
      _clearControls(widget.input);
      _preset = preset;
    });
    widget.input.setMode('gamepad');
    _setTrigger('L2', 0);
    _setTrigger('R2', 0);
  }

  double _setTrigger(String key, double value) {
    final wireValue = TriggerValue.toWire(value, digital: _shooter).toDouble();
    widget.input.setAnalog(key, wireValue, immediate: _shooter);
    return wireValue;
  }

  Future<void> _refreshDisplayRotation() async {
    final request = ++_rotationRequest;
    final tick = _motionTick;
    try {
      final degrees = await DisplayMotionService.displayRotationDegrees();
      // Do not let a delayed method-channel reply override a newer sample.
      if (!mounted || request != _rotationRequest || tick != _motionTick) {
        return;
      }
      final rotation = DisplayQuarterTurn.fromDegrees(degrees).degrees;
      if (rotation == _screenRotationDegrees) return;
      _screenRotationDegrees = rotation;
      if (_tiltEnabled) {
        setState(() {
          _needsTiltCenter = true;
          _tiltStatus = 'Display rotated. Hold the phone neutral.';
        });
        if (!_manualLeft) widget.input.setStick('left', 0, 0);
      }
    } on MissingPluginException {
      // Previews and platforms without the native motion bridge.
    } on PlatformException {
      // Keep the most recent valid rotation.
    }
  }

  void _cancelTilt() {
    _tiltEpoch++;
    final subscription = _tiltSubscription;
    _tiltSubscription = null;
    unawaited(subscription?.cancel());
  }

  void _stopTilt(String status) {
    _cancelTilt();
    _tiltEnabled = false;
    _needsTiltCenter = true;
    _tiltStatus = status;
  }

  void _setTiltEnabled(bool enabled) {
    if (!_live || !_driving || enabled == _tiltEnabled) return;
    if (!enabled) {
      setState(() => _stopTilt('Tilt steering is off.'));
      if (!_manualLeft) widget.input.setStick('left', 0, 0);
      return;
    }

    setState(() {
      _tiltEnabled = true;
      _needsTiltCenter = true;
      _tiltStatus = 'Hold the phone neutral while tilt initializes.';
    });
    final epoch = ++_tiltEpoch;
    void unavailable() {
      if (!mounted || epoch != _tiltEpoch) return;
      setState(() => _stopTilt('Motion sensor is unavailable on this device.'));
      if (!_manualLeft) widget.input.setStick('left', 0, 0);
    }

    try {
      _tiltSubscription = DisplayMotionService.gravityEvents().listen(
        (event) {
          if (!mounted || !_live || epoch != _tiltEpoch) return;
          _motionTick++;
          final rotation = DisplayQuarterTurn.fromDegrees(
            event.rotationDegrees,
          );
          final rotated = rotation.degrees != _screenRotationDegrees;
          final angle = MotionAxisMapper.drivingTiltAngleFromGravity(
            x: event.x,
            y: event.y,
            z: event.z,
            rotation: rotation,
          );
          if (!angle.isFinite) return;
          _screenRotationDegrees = rotation.degrees;
          _tiltAngle = angle;
          if (_needsTiltCenter || rotated) {
            _centerTilt(
              rotated
                  ? 'Steering recentered after rotation.'
                  : 'Tilt steering ready.',
            );
            return;
          }
          _filteredTiltAngle = _filteredTiltAngle * .78 + angle * .22;
          if (_manualLeft) return;
          final steering = MotionAxisMapper.steeringValue(
            angle: _filteredTiltAngle,
            neutralAngle: _tiltCenter,
            sensitivity: _tiltSensitivity,
          );
          widget.input.setStick('left', steering, 0);
        },
        onError: (Object error, StackTrace stackTrace) => unavailable(),
        onDone: unavailable,
        cancelOnError: true,
      );
    } on MissingPluginException {
      unavailable();
    } on PlatformException {
      unavailable();
    }
  }

  void _centerTilt(String status) {
    _tiltCenter = _tiltAngle;
    _filteredTiltAngle = _tiltAngle;
    setState(() {
      _needsTiltCenter = false;
      _tiltStatus = status;
    });
    if (!_manualLeft) widget.input.setStick('left', 0, 0);
  }

  VoidCallback? get _calibrate => _live && _tiltEnabled && !_needsTiltCenter
      ? () => _centerTilt('Steering center calibrated.')
      : null;

  void _toggleLayout() {
    setState(() => _playStationLayout = !_playStationLayout);
  }

  Widget _stick(bool left, double size, {required bool showLabel}) {
    final epoch = _controlEpoch;
    return _AnalogStick(
      label: left ? 'LEFT STICK' : 'RIGHT STICK',
      size: size,
      showLabel: showLabel,
      onChanged: (position, held) {
        if (!_accepts(epoch)) return;
        if (left) _manualLeft = held;
        widget.input.setStick(
          left ? 'left' : 'right',
          position.dx,
          position.dy,
        );
      },
    );
  }

  ValueChanged<bool> _buttonOutput(String key) {
    final epoch = _controlEpoch;
    return (pressed) {
      if (_accepts(epoch)) widget.input.setButton(key, pressed);
    };
  }

  Widget _trigger(bool left, {required bool vertical}) {
    final epoch = _controlEpoch;
    final key = left ? 'L2' : 'R2';
    final action = _shooter
        ? (left ? 'AIM' : 'FIRE')
        : (left ? 'BRAKE' : 'THROTTLE');
    return _shooter
        ? _HoldControl(
            label: '$key  $action',
            accent: _green,
            onChanged: (pressed) {
              if (_accepts(epoch)) _setTrigger(key, pressed ? 255 : 0);
            },
          )
        : _PressureTrigger(
            key: ValueKey(key),
            label: vertical ? action : key,
            semanticLabel: vertical ? '$key $action' : key,
            vertical: vertical,
            onChanged: (value) =>
                _accepts(epoch) ? _setTrigger(key, value) : 0.0,
          );
  }

  Widget _shoulder(bool left) {
    final key = left ? 'LB' : 'RB';
    return _HoldControl(label: key, onChanged: _buttonOutput(key));
  }

  Widget _pad(bool left, double size, {required bool showLabel}) => _ButtonPad(
    directional: left,
    playStation: _playStationLayout,
    size: size,
    showLabel: showLabel,
    output: _buttonOutput,
  );

  Widget _utility({required double height}) => SizedBox(
    height: height,
    child: Row(
      children: [
        Expanded(
          child: _HoldControl(label: 'VIEW', onChanged: _buttonOutput('BACK')),
        ),
        const SizedBox(width: 4),
        Expanded(
          child: _HoldControl(
            label: _playStationLayout ? 'PS' : 'GUIDE',
            onChanged: _buttonOutput('GUIDE'),
          ),
        ),
        const SizedBox(width: 4),
        Expanded(
          child: _HoldControl(label: 'MENU', onChanged: _buttonOutput('START')),
        ),
      ],
    ),
  );

  Widget _layoutToggle() {
    final name = _playStationLayout ? 'PlayStation' : 'Xbox';
    return _ToolbarIcon(
      icon: Icons.sports_esports_rounded,
      tooltip:
          '$name button layout. Switch to ${_playStationLayout ? 'Xbox' : 'PlayStation'}.',
      selected: _playStationLayout,
      onPressed: _live ? _toggleLayout : null,
    );
  }

  Widget _tiltToggle() => _ToolbarIcon(
    icon: Icons.screen_rotation,
    tooltip:
        '${_tiltEnabled ? 'Turn off' : 'Turn on'} tilt steering. $_tiltStatus',
    selected: _tiltEnabled,
    onPressed: _live ? () => _setTiltEnabled(!_tiltEnabled) : null,
  );

  Widget _calibrateButton() => _ToolbarIcon(
    icon: Icons.center_focus_strong,
    tooltip: 'Calibrate steering. $_tiltStatus',
    onPressed: _calibrate,
  );

  Widget _presetSelector() => _PresetSelector(
    selected: _preset,
    onChanged: _live ? _selectPreset : null,
  );

  Widget _landscapeWing(bool left, {required bool short}) => _Deck(
    padding: EdgeInsets.all(short ? 4 : 8),
    child: LayoutBuilder(
      builder: (context, bounds) {
        final gap = short ? 4.0 : 8.0;
        final shoulderHeight = math.min(
          short ? 36.0 : 46.0,
          bounds.maxHeight * .31,
        );
        return Column(
          children: [
            SizedBox(
              height: shoulderHeight,
              child: _driving
                  ? SizedBox.expand(child: _shoulder(left))
                  : Row(
                      children: [
                        if (left) ...[
                          Expanded(child: _shoulder(true)),
                          SizedBox(width: gap),
                        ],
                        Expanded(
                          flex: 2,
                          child: _trigger(left, vertical: false),
                        ),
                        if (!left) ...[
                          SizedBox(width: gap),
                          Expanded(child: _shoulder(false)),
                        ],
                      ],
                    ),
            ),
            SizedBox(height: math.min(gap, bounds.maxHeight * .05)),
            Expanded(
              child: LayoutBuilder(
                builder: (context, play) {
                  final width = play.maxWidth;
                  final height = play.maxHeight;
                  final stack = width < 194 && height > 218;
                  // Stagger the groups on narrow decks. Only the empty corner
                  // of the pad overlaps the stick, never a live button.
                  if (!stack && width < 190 && height >= 120) {
                    final pad = math.min(
                      106.0,
                      math.min(width * .65, height * .68),
                    );
                    final clearance = pad * 2 / 3 + 2;
                    final stick = math.min(
                      124.0,
                      math.min(width, height) - clearance,
                    );
                    final sideBySide = (width - gap) * .54;
                    if (stick >= sideBySide) {
                      return Stack(
                        children: [
                          Positioned(
                            bottom: 0,
                            left: left ? 0 : null,
                            right: left ? null : 0,
                            child: _stick(left, stick, showLabel: false),
                          ),
                          Positioned(
                            top: 0,
                            right: left ? 0 : null,
                            left: left ? null : 0,
                            child: _pad(left, pad, showLabel: false),
                          ),
                        ],
                      );
                    }
                  }
                  final showLabels = stack || (height > 116 && width > 215);
                  final labelSpace = showLabels ? 19.0 : 0.0;
                  final cross = math.max(0.0, width - gap);
                  final pad = stack
                      ? math.min(
                          116.0,
                          math.min(width, height * .43 - labelSpace),
                        )
                      : math.min(
                          128.0,
                          math.min(cross * .46, height - labelSpace),
                        );
                  final remaining = stack ? width : cross - pad;
                  final stick = math.min(
                    178.0,
                    math.min(
                      remaining,
                      stack
                          ? height - pad - gap - labelSpace * 2
                          : height - labelSpace,
                    ),
                  );
                  if (pad <= 0 || stick <= 0) return const SizedBox.shrink();
                  final primary = _stick(left, stick, showLabel: showLabels);
                  final secondary = _pad(left, pad, showLabel: showLabels);
                  if (stack) {
                    return Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        primary,
                        SizedBox(height: gap),
                        secondary,
                      ],
                    );
                  }
                  return Row(
                    mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                    children: left
                        ? [primary, SizedBox(width: gap), secondary]
                        : [secondary, SizedBox(width: gap), primary],
                  );
                },
              ),
            ),
          ],
        );
      },
    ),
  );

  Widget _landscape() => LayoutBuilder(
    builder: (context, bounds) {
      final width = bounds.maxWidth;
      final height = bounds.maxHeight;
      final short = height < 270;
      final gap = math.min(short ? 5.0 : 8.0, height * .035);
      final wide = width >= (_driving ? 700 : 610);
      final header = math.min(short ? 36.0 : 44.0, height * .24);
      final footer = math.min(short ? 34.0 : 40.0, height * .20);
      final iconWidth = math.min(header, width * .1);
      final pedal = math.min(108.0, width * (width < 560 ? .136 : .15));
      final toolbar = <Widget>[
        SizedBox(width: iconWidth, child: _layoutToggle()),
        if (_driving) ...[
          SizedBox(width: iconWidth, child: _tiltToggle()),
          SizedBox(width: iconWidth, child: _calibrateButton()),
        ],
      ];
      final utility = SizedBox(
        width: math.min(260.0, width),
        child: _utility(height: wide ? header : footer),
      );
      return Column(
        children: [
          SizedBox(
            height: header,
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(child: _presetSelector()),
                SizedBox(width: gap),
                ...toolbar,
                if (wide) ...[SizedBox(width: gap * 2), utility],
              ],
            ),
          ),
          SizedBox(height: gap),
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (_driving) ...[
                  SizedBox(width: pedal, child: _trigger(true, vertical: true)),
                  SizedBox(width: gap),
                ],
                Expanded(child: _landscapeWing(true, short: short)),
                SizedBox(width: gap),
                Expanded(child: _landscapeWing(false, short: short)),
                if (_driving) ...[
                  SizedBox(width: gap),
                  SizedBox(
                    width: pedal,
                    child: _trigger(false, vertical: true),
                  ),
                ],
              ],
            ),
          ),
          if (!wide) ...[SizedBox(height: gap), utility],
        ],
      );
    },
  );

  Widget _portrait() => ListView(
    padding: const EdgeInsets.fromLTRB(14, 14, 14, 24),
    children: [
      Row(
        children: [
          const Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('VPADCONNECT', style: _caption),
                SizedBox(height: 3),
                Text(
                  'Virtual controller',
                  style: TextStyle(
                    color: _ink,
                    fontSize: 25,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ],
            ),
          ),
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              SizedBox(width: 48, height: 48, child: _layoutToggle()),
              const SizedBox(width: 6),
              IconButton.filledTonal(
                tooltip: _immersiveMode
                    ? 'Exit immersive gamepad'
                    : 'Immersive gamepad',
                onPressed: () => _setImmersiveMode(!_immersiveMode),
                icon: Icon(
                  _immersiveMode
                      ? Icons.close_fullscreen_rounded
                      : Icons.open_in_full_rounded,
                ),
              ),
            ],
          ),
        ],
      ),
      if (!widget.gamepadAvailable) ...[
        const SizedBox(height: 10),
        const Text(
          'Virtual gamepad unavailable. Install ViGEmBus on the PC to enable XInput.',
          style: TextStyle(color: Color(0xFFFFCE87), fontSize: 13),
        ),
      ],
      const SizedBox(height: 14),
      SizedBox(height: 48, child: _presetSelector()),
      const SizedBox(height: 12),
      _Deck(
        padding: const EdgeInsets.all(12),
        child: LayoutBuilder(
          builder: (context, bounds) {
            final size = math.min(
              152.0,
              math.max(0.0, (bounds.maxWidth - 12) / 2),
            );
            return Column(
              children: [
                SizedBox(
                  height: 46,
                  child: Row(
                    children: [
                      Expanded(child: _shoulder(true)),
                      const SizedBox(width: 12),
                      Expanded(child: _shoulder(false)),
                    ],
                  ),
                ),
                const SizedBox(height: 8),
                SizedBox(
                  height: _driving ? 146 : 48,
                  child: Row(
                    children: [
                      for (final left in [true, false]) ...[
                        if (!left) const SizedBox(width: 12),
                        Expanded(
                          child: Center(
                            child: SizedBox(
                              width: _driving ? 110 : double.infinity,
                              height: double.infinity,
                              child: _trigger(left, vertical: _driving),
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
                const SizedBox(height: 18),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceAround,
                  children: [
                    _stick(true, size, showLabel: true),
                    _stick(false, size, showLabel: true),
                  ],
                ),
                const SizedBox(height: 16),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceAround,
                  children: [
                    _pad(true, math.min(132.0, size), showLabel: true),
                    _pad(false, math.min(132.0, size), showLabel: true),
                  ],
                ),
                const SizedBox(height: 16),
                _utility(height: 42),
              ],
            );
          },
        ),
      ),
      if (_driving) ...[
        const SizedBox(height: 12),
        _Deck(
          padding: const EdgeInsets.all(10),
          child: Column(
            children: [
              SwitchListTile.adaptive(
                contentPadding: EdgeInsets.zero,
                title: const Text(
                  'Tilt steering',
                  style: TextStyle(color: _ink),
                ),
                value: _tiltEnabled,
                onChanged: _live ? _setTiltEnabled : null,
                activeThumbColor: _blue,
              ),
              Row(
                children: [
                  Expanded(
                    child: Text(
                      _tiltStatus,
                      style: const TextStyle(color: _muted, fontSize: 12),
                    ),
                  ),
                  TextButton(
                    onPressed: _calibrate,
                    child: const Text('Calibrate'),
                  ),
                ],
              ),
              Row(
                children: [
                  const Text('Sensitivity', style: _caption),
                  Expanded(
                    child: Slider(
                      min: .5,
                      max: 2.5,
                      value: _tiltSensitivity,
                      onChanged: _tiltEnabled
                          ? (value) => setState(() => _tiltSensitivity = value)
                          : null,
                    ),
                  ),
                  Text(
                    '${_tiltSensitivity.toStringAsFixed(1)}×',
                    style: _caption,
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    ],
  );

  @override
  Widget build(BuildContext context) => ColoredBox(
    color: _background,
    child: LayoutBuilder(
      builder: (context, bounds) {
        final landscape = bounds.maxWidth > bounds.maxHeight;
        return SafeArea(
          child: IgnorePointer(
            ignoring: !_live,
            child: KeyedSubtree(
              key: ValueKey(_controlEpoch),
              child: landscape
                  ? Center(
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(
                          maxWidth: 1180,
                          maxHeight: 480,
                        ),
                        child: Padding(
                          padding: const EdgeInsets.fromLTRB(6, 4, 6, 4),
                          child: _landscape(),
                        ),
                      ),
                    )
                  : Center(
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 560),
                        child: _portrait(),
                      ),
                    ),
            ),
          ),
        );
      },
    ),
  );
}

class _Deck extends StatelessWidget {
  const _Deck({required this.child, required this.padding});

  final Widget child;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: BoxDecoration(
      color: _panel,
      borderRadius: BorderRadius.circular(16),
      border: Border.all(color: const Color(0xFF29394E)),
    ),
    child: Padding(padding: padding, child: child),
  );
}

class _PresetSelector extends StatelessWidget {
  const _PresetSelector({required this.selected, required this.onChanged});

  final _Preset selected;
  final ValueChanged<_Preset>? onChanged;

  @override
  Widget build(BuildContext context) => DecoratedBox(
    decoration: BoxDecoration(
      color: _panel,
      border: Border.all(color: _edge),
      borderRadius: BorderRadius.circular(12),
    ),
    child: Padding(
      padding: const EdgeInsets.all(3),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final preset in _Preset.values)
            Expanded(
              child: Semantics(
                selected: preset == selected,
                button: true,
                child: Material(
                  color: preset == selected
                      ? const Color(0xFF304D77)
                      : Colors.transparent,
                  borderRadius: BorderRadius.circular(9),
                  clipBehavior: Clip.antiAlias,
                  child: InkWell(
                    onTap: onChanged == null ? null : () => onChanged!(preset),
                    child: Center(
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 2),
                        child: FittedBox(
                          fit: BoxFit.scaleDown,
                          child: Text(
                            preset.label,
                            maxLines: 1,
                            style: TextStyle(
                              color: preset == selected ? _ink : _muted,
                              fontSize: 13,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    ),
  );
}

class _ToolbarIcon extends StatelessWidget {
  const _ToolbarIcon({
    required this.icon,
    required this.tooltip,
    required this.onPressed,
    this.selected = false,
  });

  final IconData icon;
  final String tooltip;
  final VoidCallback? onPressed;
  final bool selected;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.all(2),
    child: Material(
      color: selected ? const Color(0xFF273E60) : _panel,
      borderRadius: BorderRadius.circular(10),
      clipBehavior: Clip.antiAlias,
      child: IconButton(
        isSelected: selected,
        padding: const EdgeInsets.all(5),
        constraints: const BoxConstraints(),
        iconSize: 21,
        tooltip: tooltip,
        color: selected ? _blue : _ink,
        onPressed: onPressed,
        icon: FittedBox(fit: BoxFit.scaleDown, child: Icon(icon)),
      ),
    ),
  );
}

// A touch surface stays in the pointer's hit-test path after it leaves the
// bounds. The capture recognizer also keeps portrait scrolling from claiming
// a drag that started on a live controller. Blank space remains scrollable.
class _CapturedSurface extends StatelessWidget {
  const _CapturedSurface({
    required this.child,
    required this.onDown,
    required this.onEnd,
    this.onMove,
    this.captureKey,
  });

  final Widget child;
  final void Function(PointerEvent) onDown;
  final void Function(PointerEvent)? onMove;
  final void Function(PointerEvent) onEnd;
  final Key? captureKey;

  @override
  Widget build(BuildContext context) => RawGestureDetector(
    key: captureKey,
    gestures: {
      PointerCaptureGestureRecognizer:
          GestureRecognizerFactoryWithHandlers<PointerCaptureGestureRecognizer>(
            PointerCaptureGestureRecognizer.new,
            (recognizer) {},
          ),
    },
    child: Listener(
      behavior: HitTestBehavior.opaque,
      onPointerDown: onDown,
      onPointerMove: onMove,
      onPointerUp: onEnd,
      onPointerCancel: onEnd,
      child: child,
    ),
  );
}

class _HoldControl extends StatefulWidget {
  const _HoldControl({
    required this.label,
    required this.onChanged,
    this.semanticLabel,
    this.accent = _blue,
    this.round = false,
    this.padButton = false,
    this.icon,
  });

  final String label;
  final String? semanticLabel;
  final ValueChanged<bool> onChanged;
  final Color accent;
  final bool round;
  final bool padButton;
  final IconData? icon;

  @override
  State<_HoldControl> createState() => _HoldControlState();
}

class _HoldControlState extends State<_HoldControl> {
  final Set<int> _pointers = {};

  void _down(PointerEvent event) {
    if (!_pointers.add(event.pointer) || _pointers.length != 1) return;
    widget.onChanged(true);
    setState(() {});
  }

  void _end(PointerEvent event) {
    if (!_pointers.remove(event.pointer) || _pointers.isNotEmpty) return;
    widget.onChanged(false);
    setState(() {});
  }

  @override
  void dispose() {
    if (_pointers.isNotEmpty) widget.onChanged(false);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final pressed = _pointers.isNotEmpty;
    final accent = widget.accent;
    return Semantics(
      label: widget.semanticLabel ?? widget.label,
      button: true,
      excludeSemantics: true,
      child: _CapturedSurface(
        onDown: _down,
        onEnd: _end,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 75),
          padding: EdgeInsets.all(widget.padButton ? 3 : 5),
          decoration: BoxDecoration(
            shape: widget.round ? BoxShape.circle : BoxShape.rectangle,
            borderRadius: widget.round
                ? null
                : BorderRadius.circular(widget.padButton ? 8 : 11),
            color: pressed
                ? Color.alphaBlend(accent.withValues(alpha: .31), _panel)
                : Color.alphaBlend(accent.withValues(alpha: .07), _panel),
            border: Border.all(color: pressed ? accent : _edge),
            boxShadow: pressed
                ? const []
                : const [
                    BoxShadow(
                      color: Color(0x45000000),
                      offset: Offset(0, 2),
                      blurRadius: 3,
                    ),
                  ],
          ),
          child: Center(
            child: FittedBox(
              fit: BoxFit.scaleDown,
              child: widget.icon != null
                  ? Icon(widget.icon, size: 23, color: pressed ? _ink : accent)
                  : Text(
                      widget.label,
                      maxLines: 1,
                      style: TextStyle(
                        color: pressed ? _ink : accent,
                        fontSize: widget.padButton ? 17 : 12,
                        fontWeight: FontWeight.w800,                        letterSpacing: .3,
                      ),
                    ),
            ),
          ),
        ),
      ),
    );
  }
}

class _PressureTrigger extends StatefulWidget {
  const _PressureTrigger({
    super.key,
    required this.label,
    required this.semanticLabel,
    required this.vertical,
    required this.onChanged,
  });

  final String label;
  final String semanticLabel;
  final bool vertical;
  final double Function(double) onChanged;

  @override
  State<_PressureTrigger> createState() => _PressureTriggerState();
}

class _PressureTriggerState extends State<_PressureTrigger> {
  int? _pointer;
  final ValueNotifier<double> _wire = ValueNotifier<double>(0);
  final ValueNotifier<int> _percent = ValueNotifier<int>(0);

  void _setWire(double value) {
    if (_wire.value == value) return;
    _wire.value = value;
    final percent = (value / 255 * 100).round();
    if (_percent.value != percent) _percent.value = percent;
  }

  void _update(PointerEvent event, Size size) {
    final vertical = widget.vertical;
    // Use the same inset as the painted chamber so both endpoints are easy
    // to reach. A drag outside the chamber remains clamped and captured.
    final extent = vertical ? size.height : size.width;
    if (extent <= 0) return;
    final inset = _pressureInset(size);
    final distance = vertical
        ? size.height - event.localPosition.dy
        : event.localPosition.dx;
    final raw = ((distance - inset) / (extent - inset * 2))
        .clamp(0.0, 1.0)
        .toDouble();
    _setWire(widget.onChanged(raw * 255));
  }

  void _end(PointerEvent event) {
    if (_pointer != event.pointer) return;
    _pointer = null;
    widget.onChanged(0);
    _setWire(0);
  }

  @override
  void dispose() {
    if (_pointer != null) widget.onChanged(0);
    _wire.dispose();
    _percent.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, bounds) {
      final size = bounds.biggest;
      final label = Text(
        widget.label,
        maxLines: 1,
        style: const TextStyle(
          color: _ink,
          fontSize: 12,
          fontWeight: FontWeight.w900,
          letterSpacing: .45,
        ),
      );
      final readout = ValueListenableBuilder<int>(
        valueListenable: _percent,
        builder: (context, percent, _) => Text(
          '$percent%',
          maxLines: 1,
          style: TextStyle(
            color: percent > 0 ? _green : _ink,
            fontSize: widget.vertical ? 19 : 12,
            fontWeight: FontWeight.w900,
          ),
        ),
      );
      final surface = _CapturedSurface(
        onDown: (event) {
          if (_pointer != null) return;
          _pointer = event.pointer;
          _update(event, size);
        },
        onMove: (event) {
          if (_pointer == event.pointer) _update(event, size);
        },
        onEnd: _end,
        child: Stack(
          fit: StackFit.expand,
          children: [
            RepaintBoundary(
              child: CustomPaint(
                painter: _PressureBasePainter(vertical: widget.vertical),
              ),
            ),
            RepaintBoundary(
              child: CustomPaint(
                painter: _PressureFillPainter(
                  _wire,
                  vertical: widget.vertical,
                ),
              ),
            ),
            RepaintBoundary(
              child: CustomPaint(
                painter: _PressureOverlayPainter(
                  _wire,
                  vertical: widget.vertical,
                ),
              ),
            ),
            Padding(
              padding: EdgeInsets.all(math.min(8.0, size.shortestSide * .12)),
              child: widget.vertical
                  ? Center(
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: DecoratedBox(
                          decoration: BoxDecoration(
                            color: const Color(0xED0A1420),
                            borderRadius: BorderRadius.circular(10),
                            border: Border.all(color: _edge),
                          ),
                          child: Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 7,
                              vertical: 5,
                            ),
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                label,
                                const SizedBox(height: 2),
                                readout,
                              ],
                            ),
                          ),
                        ),
                      ),
                    )
                  : Row(
                      children: [
                        Expanded(
                          child: Align(
                            alignment: Alignment.centerLeft,
                            child: FittedBox(
                              fit: BoxFit.scaleDown,
                              child: label,
                            ),
                          ),
                        ),
                        Expanded(
                          child: Align(
                            alignment: Alignment.centerRight,
                            child: FittedBox(
                              fit: BoxFit.scaleDown,
                              child: readout,
                            ),
                          ),
                        ),
                      ],
                    ),
            ),
          ],
        ),
      );
      return ValueListenableBuilder<int>(
        valueListenable: _percent,
        builder: (context, percent, child) => Semantics(
          label: widget.semanticLabel,
          value: '$percent%',
          excludeSemantics: true,
          child: child,
        ),
        child: surface,
      );
    },
  );
}

double _pressureInset(Size size) => math.min(4.0, size.shortestSide * .12);

const _verticalPressureFillGradient = LinearGradient(
  begin: Alignment.centerLeft,
  end: Alignment.centerRight,
  colors: [
    Color(0xFF106149),
    _green,
    Color(0xFF299C72),
    Color(0xFF104F3F),
  ],
  stops: [0, .31, .7, 1],
);

const _horizontalPressureFillGradient = LinearGradient(
  begin: Alignment.topCenter,
  end: Alignment.bottomCenter,
  colors: [
    Color(0xFF106149),
    _green,
    Color(0xFF299C72),
    Color(0xFF104F3F),
  ],
  stops: [0, .31, .7, 1],
);


/// Expensive chamber artwork is static while a trigger is being dragged.
class _PressureBasePainter extends CustomPainter {
  const _PressureBasePainter({required this.vertical});

  final bool vertical;

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty) return;
    final rect = (Offset.zero & size).deflate(_pressureInset(size));
    final radius = vertical
        ? math.min(rect.width * .42, rect.height * .24)
        : 9.0;
    final chamber = RRect.fromRectAndRadius(rect, Radius.circular(radius));
    final shell = Path()..addRRect(chamber);

    canvas.drawShadow(shell, const Color(0xB8000000), 4, false);
    canvas.save();
    canvas.clipRRect(chamber);
    canvas.drawRect(
      rect,
      Paint()
        ..shader = LinearGradient(
          begin: vertical ? Alignment.centerLeft : Alignment.topCenter,
          end: vertical ? Alignment.centerRight : Alignment.bottomCenter,
          colors: const [
            Color(0xFF0B1320),
            Color(0xFF263B53),
            Color(0xFF172538),
            Color(0xFF0D1521),
          ],
          stops: const [0, .31, .68, 1],
        ).createShader(rect),
    );
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _PressureBasePainter oldDelegate) =>
      vertical != oldDelegate.vertical;
}

/// The fill layer is the only substantial painting work during a trigger drag.
class _PressureFillPainter extends CustomPainter {
  _PressureFillPainter(this.wire, {required this.vertical})
    : super(repaint: wire);

  final ValueListenable<double> wire;
  final bool vertical;

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty) return;
    final fill = (wire.value / 255).clamp(0.0, 1.0).toDouble();
    if (fill <= 0) return;

    final rect = (Offset.zero & size).deflate(_pressureInset(size));
    final radius = vertical
        ? math.min(rect.width * .42, rect.height * .24)
        : 9.0;
    final chamber = RRect.fromRectAndRadius(rect, Radius.circular(radius));
    final liquid = vertical
        ? Rect.fromLTRB(
            rect.left,
            rect.bottom - rect.height * fill,
            rect.right,
            rect.bottom,
          )
        : Rect.fromLTRB(
            rect.left,
            rect.top,
            rect.left + rect.width * fill,
            rect.bottom,
          );

    canvas.save();
    canvas.clipRRect(chamber);
    canvas.drawRect(
      liquid,
      Paint()
        ..shader = (vertical
                ? _verticalPressureFillGradient
                : _horizontalPressureFillGradient)
            .createShader(rect),
    );
    if (vertical) {
      final cap = Rect.fromCenter(
        center: Offset(rect.center.dx, liquid.top),
        width: rect.width,
        height: math.min(rect.width * .21, liquid.height * .6),
      );
      canvas.drawOval(cap, Paint()..color = const Color(0xC99AFFD1));
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _PressureFillPainter oldDelegate) =>
      oldDelegate.wire != wire || oldDelegate.vertical != vertical;
}

/// Small static details and the horizontal readout strip stay above the fill.
class _PressureOverlayPainter extends CustomPainter {
  _PressureOverlayPainter(this.wire, {required this.vertical})
    : super(repaint: wire);

  final ValueListenable<double> wire;
  final bool vertical;

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty) return;
    final rect = (Offset.zero & size).deflate(_pressureInset(size));
    final radius = vertical
        ? math.min(rect.width * .42, rect.height * .24)
        : 9.0;
    final chamber = RRect.fromRectAndRadius(rect, Radius.circular(radius));

    if (vertical) {
      final highlight = Rect.fromLTWH(
        rect.left + rect.width * .13,
        rect.top,
        rect.width * .075,
        rect.height,
      );
      canvas.drawRRect(
        RRect.fromRectAndRadius(highlight, const Radius.circular(6)),
        Paint()..color = const Color(0x27E7F5FF),
      );
      final tick = Paint()
        ..color = const Color(0x83CAEAFF)
        ..strokeWidth = 1;
      for (final fraction in const [.15, .30, .70, .85]) {
        final y = rect.top + fraction * rect.height;
        canvas.drawLine(
          Offset(rect.right - rect.width * .20, y),
          Offset(rect.right - rect.width * .09, y),
          tick,
        );
      }
    } else {
      // Keep the text strip legible and show a fine-grained trigger meter.
      canvas.drawRect(rect, Paint()..color = const Color(0xB3091420));
      final track = Rect.fromLTWH(rect.left, rect.bottom - 4, rect.width, 4);
      canvas.drawRect(track, Paint()..color = const Color(0xFF3B506A));
      final fill = (wire.value / 255).clamp(0.0, 1.0).toDouble();
      if (fill > 0) {
        canvas.drawRect(
          Rect.fromLTWH(track.left, track.top, track.width * fill, track.height),
          Paint()..color = _green,
        );
      }
    }

    canvas.drawRRect(
      chamber,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.4
        ..color = _edge,
    );
  }

  @override
  bool shouldRepaint(covariant _PressureOverlayPainter oldDelegate) =>
      oldDelegate.wire != wire || oldDelegate.vertical != vertical;
}

class _AnalogStick extends StatefulWidget {
  const _AnalogStick({
    required this.label,
    required this.size,
    required this.showLabel,
    required this.onChanged,
  });

  final String label;
  final double size;
  final bool showLabel;
  final void Function(Offset position, bool held) onChanged;

  @override
  State<_AnalogStick> createState() => _AnalogStickState();
}

class _StickVisualState {
  const _StickVisualState({
    this.position = Offset.zero,
    this.held = false,
  });

  final Offset position;
  final bool held;
}

class _AnalogStickState extends State<_AnalogStick> {
  int? _pointer;
  final ValueNotifier<_StickVisualState> _visual =
      ValueNotifier<_StickVisualState>(const _StickVisualState());

  void _update(PointerEvent event) {
    final center = Offset(widget.size / 2, widget.size / 2);
    var next = (event.localPosition - center) / (widget.size * .37);
    final magnitude = next.distance;
    if (magnitude > 1) next /= magnitude;

    // Keep input delivery on the pointer event; only the tiny thumb layer
    // listens for visual changes, so movement never rebuilds the control tree.
    widget.onChanged(next, true);
    final current = _visual.value;
    if (current.position != next || !current.held) {
      _visual.value = _StickVisualState(position: next, held: true);
    }
  }

  void _end(PointerEvent event) {
    if (_pointer != event.pointer) return;
    _pointer = null;
    widget.onChanged(Offset.zero, false);
    _visual.value = const _StickVisualState();
  }

  @override
  void dispose() {
    if (_pointer != null) widget.onChanged(Offset.zero, false);
    _visual.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => _LabeledControl(
    label: widget.label,
    size: widget.size,
    showLabel: widget.showLabel,
    child: Semantics(
      label: widget.label,
      child: _CapturedSurface(
        captureKey: ValueKey(
          '${widget.label.toLowerCase().replaceAll(' ', '-')}-stick-capture',
        ),
        onDown: (event) {
          if (_pointer != null || widget.size <= 0) return;
          _pointer = event.pointer;
          _update(event);
        },
        onMove: (event) {
          if (_pointer == event.pointer && widget.size > 0) _update(event);
        },
        onEnd: _end,
        child: RepaintBoundary(
          child: CustomPaint(
            painter: const _StickBasePainter(),
            child: RepaintBoundary(
              child: CustomPaint(
                painter: _StickThumbPainter(_visual),
                child: const SizedBox.expand(),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

/// Static artwork is painted once and remains cached while the thumb moves.
class _StickBasePainter extends CustomPainter {
  const _StickBasePainter();

  @override
  void paint(Canvas canvas, Size size) {
    final radius = size.shortestSide / 2;
    if (radius <= 0) return;
    final center = size.center(Offset.zero);
    final base = Rect.fromCircle(center: center, radius: radius);

    canvas.drawCircle(
      center,
      radius * .97,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0xFF4C6380), Color(0xFF151E2E), Color(0xFF33465E)],
        ).createShader(base),
    );
    canvas.drawCircle(
      center,
      radius * .88,
      Paint()..color = const Color(0xFF0C1420),
    );
    canvas.drawCircle(
      center,
      radius * .74,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.2
        ..color = const Color(0xFF2B4058),
    );

    final guide = Paint()
      ..color = const Color(0xFF3A4D68)
      ..strokeWidth = 1.3;
    for (final axis in const [
      Offset(1, 0),
      Offset(-1, 0),
      Offset(0, 1),
      Offset(0, -1),
    ]) {
      canvas.drawLine(
        center + axis * (radius * .65),
        center + axis * (radius * .83),
        guide,
      );
    }
  }

  @override
  bool shouldRepaint(covariant _StickBasePainter oldDelegate) => false;
}

/// Only the thumb is repainted for each pointer update. This avoids rebuilding
/// the page and redrawing the static gradients/guides on every touch sample.
class _StickThumbPainter extends CustomPainter {
  _StickThumbPainter(this.visual) : super(repaint: visual);

  final ValueListenable<_StickVisualState> visual;

  @override
  void paint(Canvas canvas, Size size) {
    final radius = size.shortestSide / 2;
    if (radius <= 0) return;

    final state = visual.value;
    final center = size.center(Offset.zero);
    final thumb = center + state.position * (radius * .59);
    final cap = Rect.fromCircle(center: thumb, radius: radius * .31);

    // A crisp offset shade replaces the per-frame canvas.drawShadow() call.
    canvas.drawOval(
      cap.shift(Offset(0, radius * .035)),
      Paint()..color = const Color(0x66000000),
    );
    canvas.drawOval(
      cap,
      Paint()
        ..color = state.held
            ? const Color(0xFF789BC9)
            : const Color(0xFF647F9E),
    );
    canvas.drawOval(
      cap,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.2
        ..color = state.held ? _blue : const Color(0xFF819BB9),
    );
    canvas.drawCircle(
      thumb,
      radius * .22,
      Paint()..color = const Color(0x63303F52),
    );
  }

  @override
  bool shouldRepaint(covariant _StickThumbPainter oldDelegate) =>
      oldDelegate.visual != visual;
}

class _LabeledControl extends StatelessWidget {
  const _LabeledControl({
    required this.label,
    required this.size,
    required this.showLabel,
    required this.child,
  });

  final String label;
  final double size;
  final bool showLabel;
  final Widget child;

  @override
  Widget build(BuildContext context) => SizedBox(
    width: size,
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (showLabel)
          SizedBox(
            height: 19,
            child: Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: ExcludeSemantics(child: Text(label, style: _caption)),
              ),
            ),
          ),
        SizedBox.square(dimension: size, child: child),
      ],
    ),
  );
}

class _ButtonPad extends StatelessWidget {
  const _ButtonPad({
    required this.directional,
    required this.playStation,
    required this.size,
    required this.showLabel,
    required this.output,
  });

  final bool directional;
  final bool playStation;
  final double size;
  final bool showLabel;
  final ValueChanged<bool> Function(String) output;

  @override
  Widget build(BuildContext context) {
    final cell = size / 3;
    final labels = playStation
        ? const ['△', '□', '○', '×']
        : const ['Y', 'X', 'B', 'A'];
    const directions = ['Up', 'Left', 'Right', 'Down'];
    const directionKeys = ['DPAD_UP', 'DPAD_LEFT', 'DPAD_RIGHT', 'DPAD_DOWN'];
    const icons = [
      Icons.keyboard_arrow_up_rounded,
      Icons.keyboard_arrow_left_rounded,
      Icons.keyboard_arrow_right_rounded,
      Icons.keyboard_arrow_down_rounded,
    ];
    const faceKeys = ['Y', 'X', 'B', 'A'];
    const faceColors = [
      Color(0xFFF2CD7F),
      Color(0xFFB5A7FF),
      Color(0xFFFFA4BA),
      Color(0xFF82E8BA),
    ];
    const coordinates = [
      Offset(1, 0),
      Offset(0, 1),
      Offset(2, 1),
      Offset(1, 2),
    ];
    return _LabeledControl(
      label: directional ? 'D-PAD' : 'ACTION',
      size: size,
      showLabel: showLabel,
      child: Stack(
        children: [
          IgnorePointer(
            child: Align(
              alignment: Alignment.center,
              child: DecoratedBox(
                decoration: BoxDecoration(
                  color: const Color(0xFF0D1623),
                  shape: BoxShape.circle,
                  border: Border.all(color: const Color(0xFF27394D)),
                ),
                child: SizedBox.square(dimension: size * .79),
              ),
            ),
          ),
          for (var i = 0; i < coordinates.length; i++)
            Positioned(
              left: coordinates[i].dx * cell,
              top: coordinates[i].dy * cell,
              width: cell,
              height: cell,
              child: _HoldControl(
                label: directional ? directions[i] : labels[i],
                semanticLabel: directional
                    ? 'D-pad ${directions[i]}'
                    : '${labels[i]} button',
                icon: directional ? icons[i] : null,
                accent: directional ? _blue : faceColors[i],
                round: !directional,
                padButton: true,
                onChanged: output(directional ? directionKeys[i] : faceKeys[i]),
              ),
            ),
        ],
      ),
    );
  }
}