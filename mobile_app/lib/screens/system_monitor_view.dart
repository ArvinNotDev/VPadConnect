import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../core/theme/app_theme.dart';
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

class _SystemMonitorViewState extends State<SystemMonitorView> {
  static const _dockChannel = MethodChannel('com.arvinnotdev.vpadconnect/dock');
  bool _dockMode = false;
  String _orientationMode = 'auto';

  @override
  void initState() {
    super.initState();
    widget.input.startMonitor();
  }

  @override
  void dispose() {
    widget.input.stopMonitor();
    _restoreSystemUi();
    super.dispose();
  }

  Future<void> _enterDock() async {
    await _applyOrientation(_orientationMode);
    try {
      await _dockChannel.invokeMethod<void>('setKeepScreenOn', {
        'enabled': true,
      });
    } on PlatformException {
      // Other platforms may not expose an Android keep-awake flag.
    } on MissingPluginException {
      // The dashboard remains usable when a platform lacks the native bridge.
    }
    await SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
    if (mounted) setState(() => _dockMode = true);
  }

  Future<void> _leaveDock() async {
    await _restoreSystemUi();
    if (mounted) setState(() => _dockMode = false);
  }

  Future<void> _restoreSystemUi() async {
    try {
      await _dockChannel.invokeMethod<void>('setKeepScreenOn', {
        'enabled': false,
      });
    } on PlatformException {
      // No native keep-awake bridge on this platform.
    } on MissingPluginException {
      // No native keep-awake bridge on this platform.
    }
    await SystemChrome.setPreferredOrientations(const []);
    await SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
  }

  Future<void> _applyOrientation(String mode) async {
    _orientationMode = mode;
    final orientations = switch (mode) {
      'portrait' => const [DeviceOrientation.portraitUp],
      'landscape' => const [
        DeviceOrientation.landscapeLeft,
        DeviceOrientation.landscapeRight,
      ],
      _ => const <DeviceOrientation>[],
    };
    await SystemChrome.setPreferredOrientations(orientations);
  }

  @override
  Widget build(BuildContext context) {
    if (_dockMode) return _buildDock(context);
    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        backgroundColor: AppTheme.background,
        leading: IconButton(
          onPressed: widget.onExit,
          icon: const Icon(Icons.arrow_back_rounded),
        ),
        title: const Text(
          'System Monitor',
          style: TextStyle(fontWeight: FontWeight.w800),
        ),
        actions: [
          ValueListenableBuilder<String>(
            valueListenable: widget.input.status,
            builder: (context, status, _) => Padding(
              padding: const EdgeInsets.only(right: 14),
              child: Center(child: _StatusPill(label: status)),
            ),
          ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: ValueListenableBuilder<Map<String, dynamic>?>(
          valueListenable: widget.input.monitorData,
          builder: (context, data, _) => Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(
                maxWidth: AppTheme.contentMaxWidth,
              ),
              child: ListView(
                padding: const EdgeInsets.fromLTRB(18, 10, 18, 24),
                children: [
              Text(
                widget.pcName,
                style: const TextStyle(color: AppTheme.muted, fontSize: 13),
              ),
              const SizedBox(height: 6),
              const Text(
                'Live PC metrics',
                style: TextStyle(fontSize: 27, fontWeight: FontWeight.w900),
              ),
              const SizedBox(height: 5),
              Text(
                data == null
                    ? 'Waiting for the desktop monitor…'
                    : 'Updates while this screen is open.',
                style: const TextStyle(color: AppTheme.muted, fontSize: 12),
              ),
              const SizedBox(height: 18),
              _MetricGrid(data: data, landscape: false),
              const SizedBox(height: 16),
              FilledButton.icon(
                onPressed: _enterDock,
                icon: const Icon(Icons.fullscreen_rounded),
                label: const Text('Enter Dock Mode'),
                style: FilledButton.styleFrom(
                  minimumSize: const Size.fromHeight(52),
                ),
              ),
              const SizedBox(height: 10),
              const Text(
                'Dock Mode fills the display, keeps it awake, and releases those resources when you exit.',
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: Color(0xFF788AA4),
                  fontSize: 11,
                  height: 1.45,
                ),
              ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildDock(BuildContext context) {
    final landscape =
        MediaQuery.orientationOf(context) == Orientation.landscape;
    return PopScope(
      canPop: false,
      child: Scaffold(
        backgroundColor: AppTheme.navigation,
        body: SafeArea(
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 8, 8, 8),
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            widget.pcName.toUpperCase(),
                            style: const TextStyle(
                              color: AppTheme.subtle,
                              fontSize: 10,
                              fontWeight: FontWeight.w800,
                              letterSpacing: 1.4,
                            ),
                          ),
                          const SizedBox(height: 2),
                          const Text(
                            'SYSTEM STATUS',
                            style: TextStyle(
                              fontSize: 17,
                              fontWeight: FontWeight.w900,
                            ),
                          ),
                        ],
                      ),
                    ),
                    ValueListenableBuilder<String>(
                      valueListenable: widget.input.status,
                      builder: (context, status, _) =>
                          _StatusPill(label: status),
                    ),
                    PopupMenuButton<String>(
                      tooltip: 'Dashboard orientation',
                      initialValue: _orientationMode,
                      onSelected: (mode) => _applyOrientation(mode),
                      itemBuilder: (context) => const [
                        PopupMenuItem(
                          value: 'auto',
                          child: Text('Automatic orientation'),
                        ),
                        PopupMenuItem(
                          value: 'portrait',
                          child: Text('Portrait'),
                        ),
                        PopupMenuItem(
                          value: 'landscape',
                          child: Text('Landscape'),
                        ),
                      ],
                      icon: const Icon(Icons.screen_rotation_alt_rounded),
                    ),
                    IconButton(
                      tooltip: 'Exit Dock Mode',
                      onPressed: _leaveDock,
                      icon: const Icon(
                        Icons.close_rounded,
                        color: Color(0xFFFFA0AA),
                      ),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: ValueListenableBuilder<Map<String, dynamic>?>(
                  valueListenable: widget.input.monitorData,
                  builder: (context, data, _) =>
                      _MetricGrid(data: data, landscape: landscape, dock: true),
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(14, 0, 14, 10),
                child: ValueListenableBuilder<Map<String, dynamic>?>(
                  valueListenable: widget.input.monitorData,
                  builder: (context, data, _) => Text(
                    data == null
                        ? 'Waiting for the PC · reconnecting automatically'
                        : 'LOCAL CONNECTION · LIVE UPDATES',
                    style: const TextStyle(
                      color: AppTheme.subtle,
                      fontSize: 9,
                      fontWeight: FontWeight.w800,
                      letterSpacing: 1.3,
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _MetricGrid extends StatelessWidget {
  const _MetricGrid({
    required this.data,
    required this.landscape,
    this.dock = false,
  });
  final Map<String, dynamic>? data;
  final bool landscape;
  final bool dock;

  @override
  Widget build(BuildContext context) {
    final cpu = _section('cpu');
    final gpu = _section('gpu');
    final memory = _section('memory');
    final network = _section('network');
    final battery = _section('battery');
    final fps = _section('fps');
    final cards = [
      _MetricCardData(
        'CPU',
        _percent(cpu),
        cpu['name']?.toString().isNotEmpty == true
            ? cpu['name'].toString()
            : 'Usage',
        _temperature(cpu),
        const Color(0xFF6F9EFF),
      ),
      _MetricCardData(
        'GPU',
        _percent(gpu),
        _name(gpu),
        _temperature(gpu),
        const Color(0xFF59D5C7),
      ),
      _MetricCardData(
        'RAM',
        _percent(memory),
        _memory(memory),
        'Memory in use',
        const Color(0xFFB696FF),
      ),
      _MetricCardData(
        'GPU MEMORY',
        _memory(gpu),
        'Dedicated memory',
        _name(gpu),
        const Color(0xFF74D5A2),
      ),
      _MetricCardData(
        'NETWORK',
        _rate(network, 'download_bytes_s'),
        'Download',
        '↑ ${_formatRate(network['upload_bytes_s'])} upload',
        const Color(0xFFF1B86F),
      ),
      _MetricCardData(
        'BATTERY',
        battery['available'] == true ? '${_value(battery['percent'])}%' : 'N/A',
        battery['available'] == true
            ? (battery['charging'] == true ? 'Charging' : 'On battery')
            : 'No battery detected',
        '',
        const Color(0xFFF38E9D),
      ),
      _MetricCardData(
        'FPS',
        fps['available'] == true ? _value(fps['value']) : 'N/A',
        fps['available'] == true
            ? 'Frames per second'
            : 'No reliable global FPS source',
        '',
        const Color(0xFF91A6BF),
      ),
    ];
    if (!dock) {
      return LayoutBuilder(
        builder: (context, constraints) {
          final columns = constraints.maxWidth >= 900
              ? 4
              : constraints.maxWidth >= 560
              ? 3
              : 2;
          return GridView.builder(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            itemCount: cards.length,
            gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
              crossAxisCount: columns,
              crossAxisSpacing: 10,
              mainAxisSpacing: 10,
              childAspectRatio: columns == 2 ? 1.34 : 1.48,
            ),
            itemBuilder: (context, index) => _MetricCard(data: cards[index]),
          );
        },
      );
    }
    return LayoutBuilder(
      builder: (context, constraints) {
        final columns = landscape ? 4 : 2;
        final rows = (cards.length / columns).ceil();
        final height = (constraints.maxHeight - (rows - 1) * 10) / rows;
        return GridView.builder(
          padding: const EdgeInsets.fromLTRB(12, 4, 12, 10),
          physics: const NeverScrollableScrollPhysics(),
          itemCount: cards.length,
          gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
            crossAxisCount: columns,
            crossAxisSpacing: 10,
            mainAxisSpacing: 10,
            mainAxisExtent: height,
          ),
          itemBuilder: (context, index) =>
              _MetricCard(data: cards[index], dock: true),
        );
      },
    );
  }

  Map<String, dynamic> _section(String key) {
    final value = data?[key];
    return value is Map<String, dynamic> ? value : const {};
  }

  static String _percent(Map<String, dynamic> section) =>
      section['available'] == true && section['percent'] != null
      ? '${_value(section['percent'])}%'
      : 'N/A';

  static String _temperature(Map<String, dynamic> section) =>
      section['temperature_c'] == null
      ? 'Temperature N/A'
      : '${_value(section['temperature_c'])} °C';

  static String _memory(Map<String, dynamic> section) {
    final used = section['memory_used_bytes'] ?? section['used_bytes'];
    final total = section['memory_total_bytes'] ?? section['total_bytes'];
    if (used is! num || total is! num || total <= 0) return 'N/A';
    return '${_formatBytes(used)} / ${_formatBytes(total)}';
  }

  static String _name(Map<String, dynamic> section) =>
      section['available'] == true
      ? (section['name']?.toString() ?? '')
      : 'Unavailable';

  static String _rate(Map<String, dynamic> section, String key) =>
      section['available'] == true ? _formatRate(section[key]) : 'N/A';

  static String _formatRate(dynamic value) =>
      value is num ? '${_formatBytes(value)}/s' : 'N/A';

  static String _formatBytes(num value) {
    if (value < 1024) return '${value.toStringAsFixed(0)} B';
    if (value < 1024 * 1024) return '${(value / 1024).toStringAsFixed(0)} KB';
    return '${(value / (1024 * 1024)).toStringAsFixed(1)} MB';
  }

  static String _value(dynamic value) =>
      value is num ? value.toStringAsFixed(0) : 'N/A';
}

class _MetricCardData {
  const _MetricCardData(
    this.title,
    this.value,
    this.detail,
    this.extra,
    this.accent,
  );
  final String title;
  final String value;
  final String detail;
  final String extra;
  final Color accent;
}

class _MetricCard extends StatelessWidget {
  const _MetricCard({required this.data, this.dock = false});
  final _MetricCardData data;
  final bool dock;

  @override
  Widget build(BuildContext context) {
    final valueSize = dock ? 30.0 : 25.0;
    return Container(
      padding: EdgeInsets.all(dock ? 14 : 13),
      decoration: BoxDecoration(
        color: AppTheme.surface,
        borderRadius: BorderRadius.circular(dock ? 17 : 16),
        border: Border.all(color: AppTheme.outline),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Row(
            children: [
              Container(
                width: 7,
                height: 7,
                decoration: BoxDecoration(
                  color: data.accent,
                  shape: BoxShape.circle,
                ),
              ),
              const SizedBox(width: 7),
              Expanded(
                child: Text(
                  data.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    color: data.accent,
                    fontSize: 9,
                    fontWeight: FontWeight.w900,
                    letterSpacing: 1.2,
                  ),
                ),
              ),
            ],
          ),
          Text(
            data.value,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(
              fontSize: valueSize,
              fontWeight: FontWeight.w900,
              letterSpacing: -1.1,
            ),
          ),
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                data.detail,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  color: AppTheme.muted,
                  fontSize: 10,
                  fontWeight: FontWeight.w600,
                ),
              ),
              if (data.extra.isNotEmpty) ...[
                const SizedBox(height: 3),
                Text(
                  data.extra,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: Color(0xFF7588A2), fontSize: 9),
                ),
              ],
            ],
          ),
        ],
      ),
    );
  }
}

class _StatusPill extends StatelessWidget {
  const _StatusPill({required this.label});
  final String label;

  @override
  Widget build(BuildContext context) {
    final connected = label == 'Connected';
    final color = connected ? AppTheme.success : AppTheme.warning;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 6),
      decoration: BoxDecoration(
        color: color.withValues(alpha: .12),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Text(
        label.toUpperCase(),
        maxLines: 1,
        style: TextStyle(
          color: color,
          fontSize: 8,
          fontWeight: FontWeight.w900,
          letterSpacing: .5,
        ),
      ),
    );
  }
}
