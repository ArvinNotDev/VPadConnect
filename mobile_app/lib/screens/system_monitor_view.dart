import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:material_ui/material_ui.dart';

import '../services/remote_input_service.dart';

class SystemMonitorView extends StatefulWidget {
  const SystemMonitorView({
    required this.input,
    required this.pcName,
    required this.onExit,
    super.key,
  });

  final RemoteInputService input;
  final String pcName;
  final VoidCallback onExit;

  @override
  State<SystemMonitorView> createState() => _SystemMonitorViewState();
}

class _SystemMonitorViewState extends State<SystemMonitorView>
    with SingleTickerProviderStateMixin, WidgetsBindingObserver {
  static const _dockChannel = MethodChannel('com.arvinnotdev.vpadconnect/dock');
  static const _storage = FlutterSecureStorage();
  static const _storageKey = 'com.arvinnotdev.vpadconnect.system_monitor.v1';
  static Future<void> _preferenceWrites = Future<void>.value();

  final _scroll = ScrollController();
  late final AnimationController _phase;
  Future<void> _dockWork = Future<void>.value();
  bool _dockMode = false;
  bool _changingDock = false;
  bool _showSettings = false;
  _DockOrientation _orientation = _DockOrientation.automatic;

  _DashboardTheme _appearance = _DashboardTheme.obsidian;
  _LightingEffect _effect = _LightingEffect.steady;
  bool _rgb = true;
  double _intensity = .55;
  double _speed = .45;
  bool _preferencesEdited = false;
  bool _foreground = true;
  bool _motionAllowed = true;
  Duration? _lightingPeriod;

  @override
  void initState() {
    super.initState();
    final binding = WidgetsBinding.instance;
    final lifecycle = binding.lifecycleState;
    _foreground = lifecycle == null || lifecycle == AppLifecycleState.resumed;
    _phase = AnimationController(vsync: this);
    binding.addObserver(this);
    widget.input.startMonitor();
    unawaited(_loadPreferences());
  }

  @override
  void didUpdateWidget(covariant SystemMonitorView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.input != widget.input) {
      oldWidget.input.stopMonitor();
      widget.input.startMonitor();
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _updateMotionPolicy();
  }

  @override
  void didChangeAccessibilityFeatures() {
    if (!mounted) return;
    final wasAllowed = _motionAllowed;
    _updateMotionPolicy();
    if (wasAllowed != _motionAllowed) setState(() {});
  }

  void _updateMotionPolicy() {
    final accessibility =
        WidgetsBinding.instance.platformDispatcher.accessibilityFeatures;
    _motionAllowed =
        TickerMode.of(context) &&
        !MediaQuery.disableAnimationsOf(context) &&
        !accessibility.reduceMotion;
    _syncLighting();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    _syncLighting();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _phase.dispose();
    _scroll.dispose();
    widget.input.stopMonitor();
    // Do not reset the host app's system UI unless Dock Mode was entered or
    // is still being changed. Wait for in-flight platform calls before cleanup.
    if (_dockMode || _changingDock) {
      unawaited(_restoreAfterDockWork(_dockWork));
    }
    super.dispose();
  }

  Future<void> _loadPreferences() async {
    try {
      await _preferenceWrites;
      final raw = await _storage.read(key: _storageKey);
      if (raw == null || !mounted || _preferencesEdited) return;
      final decoded = jsonDecode(raw);
      if (decoded is! Map<String, dynamic>) return;
      setState(() {
        _appearance = _readEnum(
          _DashboardTheme.values,
          decoded['theme'],
          _appearance,
        );
        _effect = _readEnum(_LightingEffect.values, decoded['effect'], _effect);
        final rgb = decoded['rgb'];
        if (rgb is bool) _rgb = rgb;
        _intensity = _unitInterval(decoded['intensity'], _intensity);
        _speed = _unitInterval(decoded['speed'], _speed);
      });
      _syncLighting();
    } catch (_) {
      // Corrupt preferences or an inaccessible keystore leave the defaults intact.
    }
  }

  static T _readEnum<T extends Enum>(List<T> values, Object? key, T fallback) {
    for (final value in values) {
      if (value.name == key) return value;
    }
    return fallback;
  }

  static double _unitInterval(Object? value, double fallback) =>
      value is num && value.isFinite ? value.clamp(0, 1).toDouble() : fallback;

  void _editPreferences(VoidCallback edit, {bool save = true}) {
    _preferencesEdited = true;
    setState(edit);
    _syncLighting();
    if (save) _savePreferences();
  }

  void _savePreferences() {
    final snapshot = jsonEncode({
      'theme': _appearance.name,
      'effect': _effect.name,
      'rgb': _rgb,
      'intensity': _intensity,
      'speed': _speed,
    });
    // Keep snapshots ordered even when the screen is closed and reopened.
    _preferenceWrites = _preferenceWrites.then((_) async {
      try {
        await _storage.write(key: _storageKey, value: snapshot);
      } catch (_) {
        // Controls still work for the current session.
      }
    });
  }

  void _syncLighting() {
    if (!_foreground ||
        !_motionAllowed ||
        !_rgb ||
        _intensity == 0 ||
        _effect == _LightingEffect.steady) {
      _phase.stop();
      return;
    }
    final period = Duration(milliseconds: (12000 - 9500 * _speed).round());
    if (_phase.isAnimating && period == _lightingPeriod) return;
    _lightingPeriod = period;
    _phase.repeat(period: period);
  }

  void _toggleSettings() {
    setState(() => _showSettings = !_showSettings);
    if (_showSettings && _scroll.hasClients) _scroll.jumpTo(0);
  }

  Future<void> _changeDock(Future<void> Function() change, {bool? dock}) async {
    if (!mounted || _changingDock) return;
    setState(() => _changingDock = true);

    final task = () async {
      try {
        await change();
        if (!mounted) return;
        if (dock != null) setState(() => _dockMode = dock);
      } catch (error, stackTrace) {
        FlutterError.reportError(
          FlutterErrorDetails(
            exception: error,
            stack: stackTrace,
            library: 'VPadConnect System Monitor',
            context: ErrorDescription('while changing Dock Mode'),
          ),
        );
        // Entering Dock Mode is a multi-step operation. Roll back any partial
        // platform changes if one of those steps fails.
        if (dock == true) {
          try {
            await _restoreSystemUi();
          } catch (restoreError, restoreStack) {
            FlutterError.reportError(
              FlutterErrorDetails(
                exception: restoreError,
                stack: restoreStack,
                library: 'VPadConnect System Monitor',
                context: ErrorDescription('while rolling back Dock Mode'),
              ),
            );
          }
        }
        if (mounted) {
          ScaffoldMessenger.maybeOf(context)?.showSnackBar(
            const SnackBar(
              content: Text('Could not update Dock Mode. Please try again.'),
            ),
          );
        }
      } finally {
        if (mounted) setState(() => _changingDock = false);
      }
    }();

    // Keep a handle for dispose(), but never leave a failed Future chained into
    // the next Dock operation. The task above contains its own error handling.
    _dockWork = task;
    await task;
  }

  static Future<void> _restoreAfterDockWork(Future<void> pending) async {
    try {
      await pending;
    } catch (_) {
      // Cleanup must still run if an in-flight platform operation failed.
    }
    try {
      await _restoreSystemUi();
    } catch (_) {
      // Best-effort cleanup during widget disposal.
    }
  }

  Future<void> _enterDock() => _changeDock(() async {
    if (!mounted) return;
    await _applyOrientation(_orientation);
    if (!mounted) return;
    await _keepAwake(true);
    if (!mounted) return;
    await _platform(
      () => SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky),
    );
  }, dock: true);

  Future<void> _leaveDock() => _changeDock(_restoreSystemUi, dock: false);

  Future<void> _selectOrientation(_DockOrientation mode) async {
    if (!mounted || !_dockMode || _changingDock) return;
    setState(() => _orientation = mode);
    await _changeDock(() => _applyOrientation(mode));
  }

  static Future<void> _platform(Future<void> Function() call) async {
    try {
      await call();
    } on PlatformException {
      // A failed native operation must not prevent the rest of the cleanup.
    } on MissingPluginException {
      // The monitor can also be rendered without the Android bridge.
    }
  }

  static Future<void> _keepAwake(bool enabled) => _platform(() async {
    await _dockChannel.invokeMethod<void>('setKeepScreenOn', {
      'enabled': enabled,
    });
  });

  static Future<void> _applyOrientation(_DockOrientation orientation) =>
      _platform(
        () => SystemChrome.setPreferredOrientations(orientation.orientations),
      );

  static Future<void> _restoreSystemUi() async {
    await _keepAwake(false);
    await _applyOrientation(_DockOrientation.automatic);
    await _platform(
      () => SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge),
    );
  }

  @override
  Widget build(BuildContext context) {
    final palette = _appearance.palette;
    final light = palette.brightness == Brightness.light;
    return PopScope(
      canPop: !_dockMode && !_changingDock,
      child: Theme(
        data: palette.theme,
        child: AnnotatedRegion<SystemUiOverlayStyle>(
          value: SystemUiOverlayStyle(
            statusBarColor: Colors.transparent,
            statusBarIconBrightness: light ? Brightness.dark : Brightness.light,
            statusBarBrightness: palette.brightness,
            systemNavigationBarColor: Colors.transparent,
            systemNavigationBarIconBrightness: light
                ? Brightness.dark
                : Brightness.light,
          ),
          child: Scaffold(
            backgroundColor: palette.backdrop.last,
            body: Stack(
              fit: StackFit.expand,
              children: [
                DecoratedBox(
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: palette.backdrop,
                    ),
                  ),
                ),
                IgnorePointer(
                  child: RepaintBoundary(
                    child: CustomPaint(painter: _BackdropPainter(_appearance)),
                  ),
                ),
                if (_rgb && _intensity > 0)
                  IgnorePointer(
                    child: RepaintBoundary(
                      child: CustomPaint(
                        painter: _CornerLights(
                          phase: _phase,
                          animate:
                              _motionAllowed &&
                              _effect != _LightingEffect.steady,
                          effect: _effect,
                          intensity: _intensity,
                          palette: palette,
                        ),
                      ),
                    ),
                  ),
                SafeArea(
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 1320),
                      child: Column(
                        children: [
                          _buildHeader(palette),
                          Expanded(child: _buildBody(palette)),
                        ],
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildHeader(_Palette palette) => LayoutBuilder(
    builder: (context, constraints) {
      final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
      final wide = constraints.maxWidth >= 640 * math.max(1.0, scale);
      final status = ValueListenableBuilder<String>(
        valueListenable: widget.input.status,
        builder: (context, label, _) =>
            _ConnectionBadge(label: label, palette: palette),
      );
      return Padding(
        padding: EdgeInsets.fromLTRB(wide ? 20 : 6, 4, wide ? 20 : 6, 8),
        child: Row(
          children: [
            if (!_dockMode)
              IconButton(
                tooltip: 'Back',
                onPressed: _changingDock ? null : widget.onExit,
                icon: const Icon(Icons.arrow_back_rounded),
              )
            else
              const SizedBox(width: 8),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _dockMode ? 'Dock Mode' : 'System Monitor',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: wide ? 21 : 17,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  if (widget.pcName.trim().isNotEmpty)
                    Text(
                      widget.pcName,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(color: palette.muted, fontSize: 12),
                    ),
                  if (!wide) status,
                ],
              ),
            ),
            if (wide) ...[
              ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 175),
                child: status,
              ),
              const SizedBox(width: 10),
            ],
            IconButton(
              tooltip: _showSettings
                  ? 'Hide appearance settings'
                  : 'Appearance and RGB lighting',
              isSelected: _showSettings,
              onPressed: _toggleSettings,
              color: palette.muted,
              selectedIcon: Icon(Icons.tune_rounded, color: palette.primary),
              icon: const Icon(Icons.tune_rounded),
            ),
            if (_dockMode) ...[
              PopupMenuButton<_DockOrientation>(
                tooltip: 'Dashboard orientation',
                initialValue: _orientation,
                enabled: !_changingDock,
                color: palette.panel,
                onSelected: _selectOrientation,
                itemBuilder: (context) => [
                  for (final mode in _DockOrientation.values)
                    CheckedPopupMenuItem(
                      value: mode,
                      checked: mode == _orientation,
                      child: Text(mode.label),
                    ),
                ],
                icon: const Icon(Icons.screen_rotation_alt_rounded),
              ),
              IconButton(
                tooltip: 'Exit Dock Mode',
                onPressed: _changingDock ? null : _leaveDock,
                icon: const Icon(Icons.close_rounded),
                color: palette.alert,
              ),
            ] else if (wide)
              FilledButton.tonalIcon(
                onPressed: _changingDock ? null : _enterDock,
                icon: const Icon(Icons.fullscreen_rounded),
                label: const Text('Enter Dock Mode'),
              )
            else
              IconButton.filledTonal(
                tooltip: 'Enter Dock Mode',
                onPressed: _changingDock ? null : _enterDock,
                icon: const Icon(Icons.fullscreen_rounded),
              ),
          ],
        ),
      );
    },
  );

  Widget _buildBody(_Palette palette) => LayoutBuilder(
    builder: (context, viewport) {
      final inset = viewport.maxWidth >= 640 ? 22.0 : 12.0;
      final insets = EdgeInsets.fromLTRB(inset, 4, inset, _dockMode ? 12 : 20);
      final dockHeight = _dockMode && !_showSettings
          ? math.max(0.0, viewport.maxHeight - insets.vertical)
          : null;
      return SingleChildScrollView(
        controller: _scroll,
        padding: insets,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_showSettings) ...[
              _buildSettings(palette),
              const SizedBox(height: 12),
            ],
            if (!_dockMode) ...[
              _SectionLabel('HARDWARE TELEMETRY', color: palette.muted),
              const SizedBox(height: 8),
            ],
            ValueListenableBuilder<Map<String, dynamic>?>(
              valueListenable: widget.input.monitorData,
              builder: (context, data, _) => _MetricBoard(
                metrics: _Metric.fromSnapshot(data),
                palette: palette,
                waiting: data == null,
                dockHeight: dockHeight,
              ),
            ),
          ],
        ),
      );
    },
  );

  Widget _buildSettings(_Palette palette) => DecoratedBox(
    decoration: palette.surface(palette.primary),
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _SectionLabel('DASHBOARD THEME', color: palette.muted),
          const SizedBox(height: 6),
          Wrap(
            spacing: 8,
            runSpacing: 2,
            children: [
              for (final appearance in _DashboardTheme.values)
                ChoiceChip(
                  label: Text(appearance.label),
                  avatar: CircleAvatar(
                    backgroundColor: appearance.palette.lights.first,
                  ),
                  showCheckmark: false,
                  selected: appearance == _appearance,
                  onSelected: (selected) {
                    if (selected)
                      _editPreferences(() => _appearance = appearance);
                  },
                ),
            ],
          ),
          Divider(color: palette.line, height: 18),
          SwitchListTile(
            title: const Text('RGB corner lighting'),
            contentPadding: EdgeInsets.zero,
            value: _rgb,
            onChanged: (enabled) => _editPreferences(() => _rgb = enabled),
          ),
          Wrap(
            spacing: 8,
            runSpacing: 2,
            children: [
              for (final effect in _LightingEffect.values)
                ChoiceChip(
                  label: Text(effect.label),
                  selected: effect == _effect,
                  onSelected: _rgb
                      ? (selected) {
                          if (selected)
                            _editPreferences(() => _effect = effect);
                        }
                      : null,
                ),
            ],
          ),
          const SizedBox(height: 8),
          LayoutBuilder(
            builder: (context, constraints) {
              final brightness = _LightingSlider(
                label: 'Intensity',
                value: _intensity,
                onChanged: _rgb
                    ? (value) => _editPreferences(
                        () => _intensity = value,
                        save: false,
                      )
                    : null,
                onCommit: _savePreferences,
              );
              final speed = _LightingSlider(
                label: 'Speed',
                value: _speed,
                onChanged: _rgb && _effect != _LightingEffect.steady
                    ? (value) =>
                          _editPreferences(() => _speed = value, save: false)
                    : null,
                onCommit: _savePreferences,
                note: _effect == _LightingEffect.steady
                    ? 'Static effect'
                    : null,
              );
              if (constraints.maxWidth < 570) {
                return Column(children: [brightness, speed]);
              }
              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: brightness),
                  const SizedBox(width: 18),
                  Expanded(child: speed),
                ],
              );
            },
          ),
        ],
      ),
    ),
  );
}

enum _DockOrientation {
  automatic('Automatic orientation', []),
  portrait('Portrait', [DeviceOrientation.portraitUp]),
  landscape('Landscape', [
    DeviceOrientation.landscapeLeft,
    DeviceOrientation.landscapeRight,
  ]);

  const _DockOrientation(this.label, this.orientations);
  final String label;
  final List<DeviceOrientation> orientations;
}

enum _LightingEffect {
  steady('Static'),
  breathing('Breathing'),
  flow('Wave / Flow'),
  spectrum('Rainbow Spectrum');

  const _LightingEffect(this.label);
  final String label;
}

class _LightingSlider extends StatelessWidget {
  const _LightingSlider({
    required this.label,
    required this.value,
    required this.onChanged,
    required this.onCommit,
    this.note,
  });

  final String label;
  final double value;
  final ValueChanged<double>? onChanged;
  final VoidCallback onCommit;
  final String? note;

  @override
  Widget build(BuildContext context) {
    final description = note ?? '${(value * 100).round()}%';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '$label · $description',
          style: Theme.of(context).textTheme.labelMedium,
        ),
        Slider(
          value: value,
          divisions: 20,
          label: description,
          semanticFormatterCallback: (v) =>
              '$label ${(v * 100).round()} percent',
          onChanged: onChanged,
          onChangeEnd: onChanged == null ? null : (_) => onCommit(),
        ),
      ],
    );
  }
}

enum _DashboardTheme {
  obsidian(
    'Obsidian',
    _Palette(
      backdrop: [Color(0xFF1C252D), Color(0xFF11161C), Color(0xFF090D11)],
      surfaces: [Color(0xFF202A32), Color(0xFF111820)],
      primary: Color(0xFF8CE1EC),
      ink: Color(0xFFEFF7FB),
      muted: Color(0xFFABBCC8),
      line: Color(0xFF37444F),
      good: Color(0xFF80E3B1),
      alert: Color(0xFFFFBD87),
      lights: [
        Color(0xFF45D9F7),
        Color(0xFF527AFF),
        Color(0xFF885CFF),
        Color(0xFF28DEC1),
      ],
      accents: [
        Color(0xFF8AB9FF),
        Color(0xFF70E1D8),
        Color(0xFFBCA5FF),
        Color(0xFF96E2B0),
        Color(0xFFFFBF80),
        Color(0xFFFFA8AE),
        Color(0xFFC3D6E9),
      ],
      radius: 14,
      tint: .08,
    ),
  ),
  aurora(
    'Aurora',
    _Palette(
      backdrop: [Color(0xFF143B36), Color(0xFF092727), Color(0xFF05171C)],
      surfaces: [Color(0xFF16413A), Color(0xFF0A2526)],
      primary: Color(0xFF7BF5C4),
      ink: Color(0xFFE4FFF6),
      muted: Color(0xFFA5CEC5),
      line: Color(0xFF39635D),
      good: Color(0xFF89F6B3),
      alert: Color(0xFFF9D590),
      lights: [
        Color(0xFF37FFAE),
        Color(0xFF25CFEA),
        Color(0xFF51D77D),
        Color(0xFF549AFB),
      ],
      accents: [
        Color(0xFF91C9FF),
        Color(0xFF6DF2CB),
        Color(0xFFB6B9FF),
        Color(0xFFBAEF88),
        Color(0xFFFFD39F),
        Color(0xFFFFACB8),
        Color(0xFF8FE3F0),
      ],
      radius: 24,
      tint: .09,
    ),
  ),
  cyberpunk(
    'Cyberpunk',
    _Palette(
      backdrop: [Color(0xFF301745), Color(0xFF1B1030), Color(0xFF100B1B)],
      surfaces: [Color(0xFF35204C), Color(0xFF1C122D)],
      primary: Color(0xFFFF9AE9),
      ink: Color(0xFFFFF1FF),
      muted: Color(0xFFD1B9DF),
      line: Color(0xFF624778),
      good: Color(0xFF7FF4DC),
      alert: Color(0xFFFFBA93),
      lights: [
        Color(0xFFFF48D1),
        Color(0xFF944AFF),
        Color(0xFF425DFF),
        Color(0xFFFF4B94),
      ],
      accents: [
        Color(0xFFA7B8FF),
        Color(0xFFFF9FE7),
        Color(0xFFD2A1FF),
        Color(0xFF8CEBE9),
        Color(0xFFFFD080),
        Color(0xFFEEA7AC),
        Color(0xFFB8EC8A),
      ],
      radius: 8,
      tint: .12,
    ),
  ),
  arctic(
    'Arctic',
    _Palette(
      backdrop: [Color(0xFFF8FCFF), Color(0xFFE5F0F9), Color(0xFFCBDBEA)],
      surfaces: [Color(0xFFFFFFFF), Color(0xFFF0F6FB)],
      primary: Color(0xFF075D9C),
      ink: Color(0xFF152C42),
      muted: Color(0xFF425C71),
      line: Color(0xFFB4C9DA),
      good: Color(0xFF18654F),
      alert: Color(0xFF8B420F),
      lights: [
        Color(0xFF38AAFA),
        Color(0xFF77CFF9),
        Color(0xFF6A89FF),
        Color(0xFF51CFD6),
      ],
      accents: [
        Color(0xFF215CAB),
        Color(0xFF076C73),
        Color(0xFF6846A6),
        Color(0xFF267259),
        Color(0xFF8F4D15),
        Color(0xFF9A3A60),
        Color(0xFF415A80),
      ],
      brightness: Brightness.light,
      radius: 18,
      tint: .045,
    ),
  );

  const _DashboardTheme(this.label, this.palette);
  final String label;
  final _Palette palette;
}

class _Palette {
  const _Palette({
    required this.backdrop,
    required this.surfaces,
    required this.primary,
    required this.ink,
    required this.muted,
    required this.line,
    required this.good,
    required this.alert,
    required this.lights,
    required this.accents,
    required this.radius,
    required this.tint,
    this.brightness = Brightness.dark,
  });

  final List<Color> backdrop, surfaces, lights, accents;
  final Color primary, ink, muted, line, good, alert;
  final double radius, tint;
  final Brightness brightness;

  static final _themes = <_Palette, ThemeData>{};
  Color get panel => surfaces.first;

  ThemeData get theme => _themes.putIfAbsent(this, () {
    final scheme =
        ColorScheme.fromSeed(
          seedColor: primary,
          brightness: brightness,
        ).copyWith(
          primary: primary,
          onPrimary: brightness == Brightness.light
              ? Colors.white
              : const Color(0xFF111821),
          secondaryContainer: Color.alphaBlend(
            primary.withValues(alpha: .17),
            panel,
          ),
          onSecondaryContainer: ink,
          surface: panel,
          onSurface: ink,
          onSurfaceVariant: muted,
          outline: line,
        );
    return ThemeData(useMaterial3: true, colorScheme: scheme);
  });

  BoxDecoration surface(Color accent) => BoxDecoration(
    gradient: LinearGradient(
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
      colors: [
        Color.alphaBlend(accent.withValues(alpha: tint), panel),
        surfaces.last,
      ],
    ),
    border: Border.all(color: Color.lerp(line, accent, .21)!),
    borderRadius: BorderRadius.circular(radius),
    boxShadow: [
      BoxShadow(
        color: (brightness == Brightness.light ? line : Colors.black)
            .withValues(alpha: brightness == Brightness.light ? .32 : .23),
        blurRadius: 11,
        offset: const Offset(0, 4),
      ),
    ],
  );
}

class _BackdropPainter extends CustomPainter {
  const _BackdropPainter(this.appearance);
  final _DashboardTheme appearance;

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = appearance.palette.primary.withValues(alpha: .075)
      ..strokeWidth = 1
      ..style = PaintingStyle.stroke;
    switch (appearance) {
      case _DashboardTheme.obsidian:
        for (var y = 0.0; y < size.height; y += 16) {
          canvas.drawLine(Offset(0, y), Offset(size.width, y), paint);
        }
      case _DashboardTheme.aurora:
        final origin = Offset(size.width * .13, -size.height * .36);
        for (var i = 0; i < 9; i++) {
          final r = size.longestSide * (.44 + i * .055);
          canvas.drawOval(
            Rect.fromCenter(center: origin, width: r * 2, height: r * 1.45),
            paint,
          );
        }
      case _DashboardTheme.cyberpunk:
        for (var y = 0.0; y < size.height; y += 36) {
          canvas.drawLine(Offset(0, y), Offset(size.width, y), paint);
        }
        for (var x = 0.0; x < size.width; x += 36) {
          canvas.drawLine(Offset(x, 0), Offset(x, size.height), paint);
        }
      case _DashboardTheme.arctic:
        paint.strokeWidth = 2;
        for (var x = 0.0; x < size.width + size.height; x += 88) {
          canvas.drawLine(
            Offset(x, 0),
            Offset(x - size.height, size.height),
            paint,
          );
        }
    }
  }

  @override
  bool shouldRepaint(covariant _BackdropPainter oldDelegate) =>
      appearance != oldDelegate.appearance;
}

class _CornerLights extends CustomPainter {
  _CornerLights({
    required this.phase,
    required this.animate,
    required this.effect,
    required this.intensity,
    required this.palette,
  }) : super(repaint: animate ? phase : null);

  final Animation<double> phase;
  final bool animate;
  final _LightingEffect effect;
  final double intensity;
  final _Palette palette;

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty) return;
    final t = animate ? phase.value : 0.0;
    final light = palette.brightness == Brightness.light;
    final radius = (size.shortestSide * .43).clamp(90.0, 270.0).toDouble();
    final paint = Paint();
    canvas.save();
    canvas.clipRect(Offset.zero & size);
    for (var i = 0; i < 4; i++) {
      final color = palette.lights[i];
      final travel = (t - i / 4) * 2 * math.pi;
      final power = switch (effect) {
        _LightingEffect.breathing => .66 + .34 * math.cos(t * 2 * math.pi),
        _LightingEffect.flow => .64 + .36 * math.cos(travel),
        _ => 1.0,
      };
      final hue = switch (effect) {
        _LightingEffect.flow => Color.lerp(
          color,
          palette.lights[(i + 1) % 4],
          .29 - .29 * math.cos(travel),
        )!,
        _LightingEffect.spectrum => HSVColor.fromAHSV(
          1,
          ((t + i / 4) * 360) % 360,
          light ? .66 : .77,
          .98,
        ).toColor(),
        _ => color,
      };
      final corner = Offset(
        i == 1 || i == 2 ? size.width - 3 : 3,
        i >= 2 ? size.height - 3 : 3,
      );
      final strength = intensity * power * (light ? .72 : 1.0);
      _glow(canvas, paint, corner, radius, hue, .32 * strength);
      _glow(canvas, paint, corner, radius * .46, hue, .42 * strength);
      _glow(
        canvas,
        paint,
        corner,
        radius * .14,
        Color.lerp(hue, Colors.white, .36)!,
        .52 * strength,
      );
    }
    canvas.restore();
  }

  void _glow(
    Canvas canvas,
    Paint paint,
    Offset center,
    double radius,
    Color hue,
    double alpha,
  ) {
    paint.shader = RadialGradient(
      colors: [
        hue.withValues(alpha: alpha),
        hue.withValues(alpha: alpha * .34),
        hue.withValues(alpha: 0),
      ],
      stops: const [0, .44, 1],
    ).createShader(Rect.fromCircle(center: center, radius: radius));
    canvas.drawCircle(center, radius, paint);
  }

  @override
  bool shouldRepaint(covariant _CornerLights oldDelegate) =>
      oldDelegate.phase != phase ||
      oldDelegate.animate != animate ||
      oldDelegate.effect != effect ||
      oldDelegate.intensity != intensity ||
      oldDelegate.palette != palette;
}

class _ConnectionBadge extends StatelessWidget {
  const _ConnectionBadge({required this.label, required this.palette});
  final String label;
  final _Palette palette;

  @override
  Widget build(BuildContext context) {
    final color = label == 'Connected' ? palette.good : palette.alert;
    return Container(
      margin: const EdgeInsets.only(top: 3),
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
      decoration: BoxDecoration(
        color: Color.alphaBlend(color.withValues(alpha: .13), palette.panel),
        border: Border.all(color: Color.lerp(palette.line, color, .28)!),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.circle, color: color, size: 6),
          const SizedBox(width: 5),
          Flexible(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontSize: 10,
                fontWeight: FontWeight.w800,
                color: color,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _SectionLabel extends StatelessWidget {
  const _SectionLabel(this.label, {required this.color});
  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) => Text(
    label,
    style: TextStyle(
      color: color,
      fontSize: 10,
      letterSpacing: 1.25,
      fontWeight: FontWeight.w800,
    ),
  );
}

enum _MetricKind {
  cpu('CPU', Icons.memory_rounded),
  gpu('GPU', Icons.developer_board_rounded),
  ram('RAM', Icons.storage_rounded),
  vram('VRAM Usage', Icons.sd_storage_rounded),
  network('Network', Icons.swap_vert_rounded),
  battery('Battery', Icons.battery_charging_full_rounded),
  fps('FPS', Icons.speed_rounded);

  const _MetricKind(this.label, this.icon);
  final String label;
  final IconData icon;
}

class _Metric {
  const _Metric(
    this.kind,
    this.value, {
    this.caption,
    this.detail,
    this.model,
    this.level,
  });
  final _MetricKind kind;
  final String value;
  final String? caption, detail, model;
  final double? level;

  static List<_Metric> fromSnapshot(Map<String, dynamic>? data) {
    Map<String, dynamic> section(String key) {
      final raw = data?[key];
      if (raw is Map<String, dynamic> && raw['available'] != false) return raw;
      return const {};
    }

    final cpu = section('cpu');
    final gpu = section('gpu');
    final ram = section('memory');
    final network = section('network');
    final battery = section('battery');
    final fps = section('fps');
    final cpuMetric = _processor(_MetricKind.cpu, cpu);
    final gpuMetric = _processor(_MetricKind.gpu, gpu);
    final ramMetric = _memory(_MetricKind.ram, ram);
    final vramMetric = _memory(_MetricKind.vram, gpu);
    final down = _number(network['download_bytes_s']);
    final up = _number(network['upload_bytes_s']);
    final batteryPercent = _number(battery['percent'], max: 100);
    final frames = _number(fps['value']);
    final charging = battery['charging'];
    return [
      if (cpuMetric != null) cpuMetric,
      if (gpuMetric != null) gpuMetric,
      if (ramMetric != null) ramMetric,
      if (vramMetric != null) vramMetric,
      if (down != null || up != null)
        _Metric(
          _MetricKind.network,
          _rate((down ?? up)!),
          caption: down != null ? '↓ Download' : '↑ Upload',
          detail: down != null && up != null ? '↑ Upload · ${_rate(up)}' : null,
        ),
      if (batteryPercent != null)
        _Metric(
          _MetricKind.battery,
          _percent(batteryPercent),
          level: batteryPercent / 100,
          caption: charging is bool
              ? (charging ? 'Charging' : 'On battery')
              : null,
        ),
      if (frames != null)
        _Metric(
          _MetricKind.fps,
          frames.toStringAsFixed(0),
          caption: 'Frames per second',
        ),
    ];
  }

  static _Metric? _processor(_MetricKind kind, Map<String, dynamic> section) {
    final percent = _number(section['percent'], max: 100);
    final temperature = _number(
      section['temperature_c'],
      min: -273.15,
      max: 250,
    );
    if (percent == null && temperature == null) return null;
    final temp = temperature == null
        ? null
        : '${temperature.toStringAsFixed(0)} °C';
    return _Metric(
      kind,
      percent == null ? temp! : _percent(percent),
      caption: percent == null ? 'Temperature' : 'Utilization',
      detail: percent != null && temp != null ? 'Temperature · $temp' : null,
      model: _name(section['name']),
      level: percent == null ? null : percent / 100,
    );
  }

  static _Metric? _memory(_MetricKind kind, Map<String, dynamic> section) {
    final graphics = kind == _MetricKind.vram;
    final rawTotal = _number(
      section[graphics ? 'memory_total_bytes' : 'total_bytes'],
    );
    final total = rawTotal != null && rawTotal > 0 ? rawTotal : null;
    final used = _number(
      section[graphics ? 'memory_used_bytes' : 'used_bytes'],
      max: total,
    );
    final percent = graphics ? null : _number(section['percent'], max: 100);
    if (used == null && total == null && percent == null) return null;

    final capacity = total == null ? null : _bytes(total);
    final usedLabel = used == null ? null : _bytes(used);
    final allocation = usedLabel != null && capacity != null
        ? '$usedLabel / $capacity'
        : usedLabel;
    final level = percent != null
        ? percent / 100
        : (used != null && total != null ? used / total : null);
    if (graphics) {
      return _Metric(
        kind,
        allocation ?? capacity!,
        caption: allocation == null
            ? 'Total graphics memory'
            : (capacity == null ? 'Graphics memory in use' : null),
        detail: allocation != null && capacity != null
            ? 'Total graphics memory · $capacity'
            : null,
        model: _name(section['name']),
        level: level,
      );
    }
    return _Metric(
      kind,
      percent != null ? _percent(percent) : (allocation ?? capacity!),
      caption: percent != null || used != null
          ? 'System memory in use'
          : 'Total system memory',
      detail: percent != null
          ? (allocation ??
                (capacity == null ? null : 'Total system memory · $capacity'))
          : null,
      level: level,
    );
  }

  static double? _number(Object? raw, {double min = 0, double? max}) {
    if (raw is! num || !raw.isFinite) return null;
    final value = raw.toDouble();
    if (!value.isFinite || value < min || (max != null && value > max))
      return null;
    return value == 0 ? 0.0 : value;
  }

  static String? _name(Object? raw) {
    if (raw is! String) return null;
    final name = raw.trim();
    return const {
          '',
          'n/a',
          'na',
          'not available',
          'unavailable',
          'unknown',
          'none',
          '-',
          'not supported',
          '[not supported]',
        }.contains(name.toLowerCase())
        ? null
        : name;
  }

  static String _percent(double value) => '${value.toStringAsFixed(0)}%';
  static String _rate(double value) => '${_bytes(value)}/s';

  static String _bytes(double value) {
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    var unit = 0;
    while (value >= 1024 && unit < units.length - 1) {
      value /= 1024;
      unit++;
    }
    return '${value.toStringAsFixed(unit < 2 ? 0 : 1)} ${units[unit]}';
  }
}

class _MetricBoard extends StatelessWidget {
  const _MetricBoard({
    required this.metrics,
    required this.palette,
    required this.waiting,
    this.dockHeight,
  });
  final List<_Metric> metrics;
  final _Palette palette;
  final bool waiting;
  final double? dockHeight;

  @override
  Widget build(BuildContext context) {
    if (metrics.isEmpty) {
      return Container(
        constraints: BoxConstraints(
          minHeight: math.max(170.0, dockHeight ?? 0.0),
        ),
        decoration: palette.surface(palette.primary),
        alignment: Alignment.center,
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              Icons.monitor_heart_outlined,
              color: palette.primary,
              size: 28,
            ),
            const SizedBox(height: 10),
            Text(
              waiting ? 'Waiting for telemetry' : 'No readings yet',
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 5),
            Text(
              waiting
                  ? 'Readings will appear when the desktop monitor sends its first update.'
                  : 'Hardware readings will appear as the desktop reports them.',
              textAlign: TextAlign.center,
              style: TextStyle(color: palette.muted, fontSize: 13),
            ),
          ],
        ),
      );
    }
    return LayoutBuilder(
      builder: (context, constraints) {
        const gap = 10.0;
        final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
        final minWidth = 154.0 * math.max(1.0, scale);
        final available = (constraints.maxWidth + gap) ~/ (minWidth + gap);
        final maxColumns = constraints.maxWidth >= 840
            ? 4
            : (constraints.maxWidth >= 550 ? 3 : 2);
        final columns = math.min(maxColumns, math.max(1, available));
        final rows = (metrics.length / columns).ceil();
        final rowMinimum = dockHeight == null
            ? 112.0
            : ((dockHeight! - (rows - 1) * gap) / rows)
                  .clamp(96.0, 228.0)
                  .toDouble();
        // Distribute cards evenly between rows; the last row never has blank cells.
        final perRow = metrics.length ~/ rows;
        final extra = metrics.length % rows;
        var offset = 0;
        final children = <Widget>[];
        for (var row = 0; row < rows; row++) {
          final count = perRow + (row < extra ? 1 : 0);
          if (row > 0) children.add(const SizedBox(height: gap));
          children.add(
            IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (var col = 0; col < count; col++) ...[
                    if (col > 0) const SizedBox(width: gap),
                    Expanded(
                      child: _MetricTile(
                        metric: metrics[offset + col],
                        palette: palette,
                        minHeight: rowMinimum,
                        dock: dockHeight != null,
                      ),
                    ),
                  ],
                ],
              ),
            ),
          );
          offset += count;
        }
        final grid = Column(mainAxisSize: MainAxisSize.min, children: children);
        if (dockHeight == null) return grid;
        return ConstrainedBox(
          constraints: BoxConstraints(minHeight: dockHeight!),
          child: Center(child: grid),
        );
      },
    );
  }
}

class _MetricTile extends StatelessWidget {
  const _MetricTile({
    required this.metric,
    required this.palette,
    required this.minHeight,
    required this.dock,
  });
  final _Metric metric;
  final _Palette palette;
  final double minHeight;
  final bool dock;

  @override
  Widget build(BuildContext context) {
    final accent = palette.accents[metric.kind.index];
    final caption = metric.caption;
    final detail = metric.detail;
    final model = metric.model;
    final level = metric.level;
    final valueSize = metric.value.length > 14
        ? (dock ? 22.0 : 20.0)
        : (dock ? 30.0 : 27.0);
    final small = TextStyle(fontSize: 11, height: 1.25, color: palette.muted);
    return Container(
      constraints: BoxConstraints(minHeight: minHeight),
      decoration: palette.surface(accent),
      padding: EdgeInsets.all(dock ? 11 : 12),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              DecoratedBox(
                decoration: BoxDecoration(
                  color: accent.withValues(alpha: .12),
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Padding(
                  padding: const EdgeInsets.all(4),
                  child: Icon(metric.kind.icon, size: 14, color: accent),
                ),
              ),
              const SizedBox(width: 7),
              Expanded(
                child: _SectionLabel(
                  metric.kind.label.toUpperCase(),
                  color: accent,
                ),
              ),
            ],
          ),
          Padding(
            padding: const EdgeInsets.only(top: 5),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  metric.value,
                  style: TextStyle(
                    fontSize: valueSize,
                    fontWeight: FontWeight.w800,
                    height: 1.08,
                    letterSpacing: -.55,
                    color: palette.ink,
                    fontFeatures: [FontFeature.tabularFigures()],
                  ),
                ),
                if (caption != null) Text(caption, style: small),
                if (detail != null) Text(detail, style: small),
                if (model != null)
                  Text(
                    model,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: small,
                  ),
                if (level != null) ...[
                  const SizedBox(height: 7),
                  ExcludeSemantics(
                    child: LinearProgressIndicator(
                      value: level,
                      minHeight: 3,
                      color: accent,
                      backgroundColor: accent.withValues(alpha: .18),
                      borderRadius: BorderRadius.circular(8),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}