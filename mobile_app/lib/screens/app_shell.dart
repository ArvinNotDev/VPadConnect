import 'package:material_ui/material_ui.dart';

import '../core/theme/app_theme.dart';
import '../models/pairing_target.dart';
import '../services/pairing_service.dart';
import '../services/remote_input_service.dart';
import 'gamepad_view.dart' show GamepadView;
import 'touchpad_view.dart' show TouchpadView;
import 'remote_view.dart' show RemoteView;
import 'system_monitor_view.dart' show SystemMonitorView;
import 'controller_layout_editor_view.dart' show ControllerLayoutEditorView;

class AppShell extends StatefulWidget {
  const AppShell({
    required this.session,
    required this.onDisconnect,
    super.key,
  });

  final PairedSession session;
  final VoidCallback onDisconnect;

  @override
  State<AppShell> createState() => _AppShellState();
}

class _AppShellState extends State<AppShell> with WidgetsBindingObserver {
  int _selectedIndex = 0;
  bool _disconnecting = false;
  bool _terminalStatusHandled = false;
  bool _isForeground = true;
  bool _touchpadFocusMode = false;
  bool _gamepadImmersiveMode = false;
  late final RemoteInputService _input;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _input = RemoteInputService(widget.session);
    _input.status.addListener(_handleTerminalConnection);
    _input.layoutPreview.addListener(_handleLayoutPreview);
    _input.connect();
  }

  void _handleLayoutPreview() {
    if (!mounted) return;
    if (_input.layoutPreview.value != null && _selectedIndex != 5) {
      _input.releaseAll();
      setState(() => _selectedIndex = 5);
    }
  }

  void _handleTerminalConnection() {
    if (_terminalStatusHandled ||
        (_input.status.value != 'Session expired' &&
            _input.status.value != 'Desktop stopped')) {
      return;
    }
    _terminalStatusHandled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) widget.onDisconnect();
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _input.status.removeListener(_handleTerminalConnection);
    _input.layoutPreview.removeListener(_handleLayoutPreview);
    _input.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final resumed = state == AppLifecycleState.resumed;
    if (_isForeground != resumed && mounted) {
      setState(() => _isForeground = resumed);
    }
    if (resumed) {
      _input.connect();
      if (_selectedIndex == 6) _input.startMonitor();
    } else {
      _input.releaseAll();
      if (_selectedIndex == 6) _input.stopMonitor();
    }
  }

  Future<void> _disconnect() async {
    if (_disconnecting) return;
    setState(() => _disconnecting = true);
    await PairingService().disconnect(widget.session);
    if (mounted) widget.onDisconnect();
  }

  @override
  Widget build(BuildContext context) {
    if (_selectedIndex == 5) {
      return ControllerLayoutEditorView(
        input: _input,
        onExit: () => _selectTab(0),
      );
    }
    if (_selectedIndex == 6) {
      return SystemMonitorView(
        input: _input,
        pcName: widget.session.pcName.isEmpty
            ? widget.session.baseUri.host
            : widget.session.pcName,
        onExit: () => _selectTab(0),
      );
    }
    final pages = [
      HomeView(session: widget.session, onOpenTab: _selectTab),
      GamepadView(
        input: _input,
        gamepadAvailable: widget.session.gamepadAvailable,
        active: _isForeground && _selectedIndex == 1,
        onImmersiveModeChanged: (enabled) {
          if (mounted && _gamepadImmersiveMode != enabled) {
            setState(() => _gamepadImmersiveMode = enabled);
          }
        },
      ),
      TouchpadView(
        input: _input,
        active: _isForeground && _selectedIndex == 2,
        onFocusModeChanged: (enabled) {
          if (mounted && _touchpadFocusMode != enabled) {
            setState(() => _touchpadFocusMode = enabled);
          }
        },
      ),
      RemoteView(session: widget.session),
      SettingsView(
        session: widget.session,
        disconnecting: _disconnecting,
        onDisconnect: _disconnect,
        onOpenTab: _selectTab,
      ),
    ];

    final compactGamepadLandscape =
        _selectedIndex == 1 &&
        MediaQuery.orientationOf(context) == Orientation.landscape;
    final immersiveTouchpad = _selectedIndex == 2 && _touchpadFocusMode;
    final immersiveGamepad =
        _selectedIndex == 1 &&
        _gamepadImmersiveMode &&
        MediaQuery.orientationOf(context) == Orientation.portrait;

    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: Column(
          children: [
            if (compactGamepadLandscape)
              Padding(
                padding: const EdgeInsets.fromLTRB(8, 2, 8, 2),
                child: Row(
                  children: [
                    IconButton(
                      visualDensity: VisualDensity.compact,
                      tooltip: 'Home',
                      onPressed: () => _selectTab(0),
                      icon: const Icon(Icons.arrow_back_rounded),
                    ),
                    const Expanded(
                      child: Text(
                        'VPADCONNECT',
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.w900,
                          letterSpacing: 1.2,
                        ),
                      ),
                    ),
                    ValueListenableBuilder<String>(
                      valueListenable: _input.status,
                      builder: (context, value, _) => _StatePill(
                        label: value.toUpperCase(),
                        positive: value == 'Connected',
                      ),
                    ),
                    PopupMenuButton<int>(
                      tooltip: 'Navigate',
                      onSelected: _selectTab,
                      itemBuilder: (context) => const [
                        PopupMenuItem(value: 0, child: Text('Home')),
                        PopupMenuItem(value: 2, child: Text('Touchpad')),
                        PopupMenuItem(value: 3, child: Text('PC Remote')),
                        PopupMenuItem(value: 4, child: Text('Settings')),
                      ],
                    ),
                  ],
                ),
              )
            else if (!immersiveTouchpad && !immersiveGamepad)
              _ConnectionHeader(input: _input),
            Expanded(
              child: IndexedStack(index: _selectedIndex, children: pages),
            ),
          ],
        ),
      ),
      bottomNavigationBar:
          compactGamepadLandscape || immersiveTouchpad || immersiveGamepad
          ? null
          : NavigationBar(
              selectedIndex: _selectedIndex,
              onDestinationSelected: _selectTab,
              destinations: const [
                NavigationDestination(
                  icon: Icon(Icons.space_dashboard_rounded),
                  label: 'Home',
                ),
                NavigationDestination(
                  icon: Icon(Icons.sports_esports_rounded),
                  label: 'Gaming',
                ),
                NavigationDestination(
                  icon: Icon(Icons.mouse_rounded),
                  label: 'Touchpad',
                ),
                NavigationDestination(
                  icon: Icon(Icons.desktop_windows_rounded),
                  label: 'PC Remote',
                ),
                NavigationDestination(
                  icon: Icon(Icons.tune_rounded),
                  label: 'Settings',
                ),
              ],
            ),
    );
  }

  void _selectTab(int index) {
    if (index != _selectedIndex) _input.releaseAll();
    setState(() => _selectedIndex = index);
  }
}

class _ConnectionHeader extends StatelessWidget {
  const _ConnectionHeader({required this.input});

  final RemoteInputService input;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 12, 20, 14),
      child: Row(
        children: [
          Container(
            height: 38,
            width: 38,
            decoration: BoxDecoration(
              color: AppTheme.elevated,
              borderRadius: BorderRadius.circular(13),
            ),
            child: const Icon(
              Icons.sports_esports_rounded,
              color: AppTheme.primary,
            ),
          ),
          const SizedBox(width: 11),
          const Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'VPADCONNECT',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w900,
                    letterSpacing: 1.2,
                  ),
                ),
                SizedBox(height: 2),
                Text(
                  'Mobile Companion',
                  style: TextStyle(color: AppTheme.muted, fontSize: 10),
                ),
              ],
            ),
          ),
          ValueListenableBuilder<String>(
            valueListenable: input.status,
            builder: (context, value, _) {
              final terminal =
                  value == 'Session expired' || value == 'Desktop stopped';
              return Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  _StatePill(
                    label: value.toUpperCase(),
                    positive: value == 'Connected',
                  ),
                  if (!input.connected.value &&
                      !terminal &&
                      value != 'Connecting')
                    IconButton(
                      tooltip: 'Retry connection now',
                      visualDensity: VisualDensity.compact,
                      onPressed: input.retryNow,
                      icon: const Icon(Icons.refresh_rounded, size: 19),
                    ),
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}

class HomeView extends StatelessWidget {
  const HomeView({required this.session, required this.onOpenTab, super.key});

  final PairedSession session;
  final ValueChanged<int> onOpenTab;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppTheme.contentMaxWidth),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final wide = constraints.maxWidth >= 560;
            final tools = <Widget>[
              _ToolCard(
                icon: Icons.sports_esports_rounded,
                title: 'Gaming controller',
                subtitle: 'Dual sticks, triggers and game presets',
                accent: AppTheme.primary,
                onTap: () => onOpenTab(1),
              ),
              _ToolCard(
                icon: Icons.mouse_rounded,
                title: 'Touchpad & Air Mouse',
                subtitle: 'Control the pointer with touch or motion',
                accent: AppTheme.cyan,
                onTap: () => onOpenTab(2),
              ),
              _ToolCard(
                icon: Icons.desktop_windows_rounded,
                title: 'PC Remote',
                subtitle: 'Keyboard, media, clipboard and desktop tools',
                accent: const Color(0xFFBAA2FF),
                onTap: () => onOpenTab(3),
              ),
              _ToolCard(
                icon: Icons.dashboard_customize_rounded,
                title: 'Controller layouts',
                subtitle: 'Build and save a custom touch controller',
                accent: AppTheme.success,
                onTap: () => onOpenTab(5),
              ),
              _ToolCard(
                icon: Icons.monitor_heart_rounded,
                title: 'System Monitor',
                subtitle: 'Live PC metrics and full-screen Dock Mode',
                accent: AppTheme.warning,
                onTap: () => onOpenTab(6),
              ),
            ];

            return ListView(
              padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
              children: [
                const _PageEyebrow('YOUR WORKSPACE'),
                const SizedBox(height: 8),
                const Text('Your PC,\nwithin reach.', style: AppTheme.pageTitle),
                const SizedBox(height: 8),
                const Text(
                  'Gaming, touch controls and desktop tools in one place.',
                  style: TextStyle(
                    color: AppTheme.muted,
                    fontSize: 13,
                    height: 1.45,
                  ),
                ),
                const SizedBox(height: 20),
                _SurfaceCard(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            width: 38,
                            height: 38,
                            decoration: BoxDecoration(
                              color: AppTheme.primary.withValues(alpha: .13),
                              borderRadius: BorderRadius.circular(12),
                            ),
                            child: const Icon(
                              Icons.computer_rounded,
                              color: AppTheme.primary,
                              size: 21,
                            ),
                          ),
                          const SizedBox(width: 11),
                          const Expanded(
                            child: Text(
                              'Connected PC',
                              style: TextStyle(fontWeight: FontWeight.w800),
                            ),
                          ),
                          _StatePill(
                            label: session.gamepadAvailable ? 'READY' : 'LIMITED',
                            positive: session.gamepadAvailable,
                          ),
                        ],
                      ),
                      const SizedBox(height: 15),
                      Text(
                        session.pcName.isEmpty
                            ? session.baseUri.host
                            : session.pcName,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          color: AppTheme.text,
                          fontSize: 21,
                          fontWeight: FontWeight.w900,
                        ),
                      ),
                      const SizedBox(height: 5),
                      Text(
                        'Paired phone · ${session.deviceName}',
                        style: const TextStyle(
                          color: AppTheme.muted,
                          fontSize: 12,
                        ),
                      ),
                      if (!session.gamepadAvailable) ...[
                        const SizedBox(height: 13),
                        const _InfoBanner(
                          icon: Icons.info_outline_rounded,
                          text:
                              'ViGEmBus is unavailable on this PC. Touchpad and PC Remote are still available.',
                        ),
                      ],
                    ],
                  ),
                ),
                const SizedBox(height: 24),
                const _SectionHeading(
                  title: 'TOOLS',
                  subtitle: 'Choose a control surface to continue.',
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 10,
                  runSpacing: 10,
                  children: [
                    for (final tool in tools)
                      SizedBox(
                        width: wide
                            ? (constraints.maxWidth - 10) / 2
                            : constraints.maxWidth,
                        child: tool,
                      ),
                  ],
                ),
                const SizedBox(height: 22),
                const _InfoBanner(
                  icon: Icons.shield_outlined,
                  text:
                      'This device is paired over HTTPS with a verified desktop certificate. Use trusted local networks.',
                ),
              ],
            );
          },
        ),
      ),
    );
  }
}

class SettingsView extends StatelessWidget {
  const SettingsView({
    required this.session,
    required this.disconnecting,
    required this.onDisconnect,
    required this.onOpenTab,
    super.key,
  });

  final PairedSession session;
  final bool disconnecting;
  final VoidCallback onDisconnect;
  final ValueChanged<int> onOpenTab;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppTheme.contentMaxWidth),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
          children: [
            const _PageEyebrow('PREFERENCES & SECURITY'),
            const SizedBox(height: 8),
            const Text('Settings', style: AppTheme.pageTitle),
            const SizedBox(height: 8),
            const Text(
              'Manage your control surfaces and review this paired connection.',
              style: TextStyle(color: AppTheme.muted, fontSize: 13, height: 1.45),
            ),
            const SizedBox(height: 22),
            const _SectionHeading(
              title: 'CONTROL SURFACES',
              subtitle: 'Open a tool to change its available options.',
            ),
            const SizedBox(height: 12),
            _ToolCard(
              icon: Icons.sports_esports_rounded,
              title: 'Controller',
              subtitle: 'Button style, presets and motion steering',
              accent: AppTheme.primary,
              onTap: () => onOpenTab(1),
            ),
            const SizedBox(height: 10),
            _ToolCard(
              icon: Icons.dashboard_customize_rounded,
              title: 'Custom layout editor',
              subtitle: 'Arrange and resize your touch controls',
              accent: AppTheme.success,
              onTap: () => onOpenTab(5),
            ),
            const SizedBox(height: 10),
            _ToolCard(
              icon: Icons.mouse_rounded,
              title: 'Touchpad & Air Mouse',
              subtitle: 'Pointer gestures, scroll and motion settings',
              accent: AppTheme.cyan,
              onTap: () => onOpenTab(2),
            ),
            const SizedBox(height: 22),
            const _SectionHeading(
              title: 'CONNECTION',
              subtitle: 'Security details for the paired desktop.',
            ),
            const SizedBox(height: 12),
            _SurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Row(
                    children: [
                      Icon(Icons.verified_user_outlined, color: AppTheme.success),
                      SizedBox(width: 9),
                      Expanded(
                        child: Text(
                          'Secure connection',
                          style: TextStyle(fontWeight: FontWeight.w800),
                        ),
                      ),
                      _StatePill(label: 'VERIFIED', positive: true),
                    ],
                  ),
                  const SizedBox(height: 14),
                  Text(
                    session.pcName.isEmpty
                        ? session.baseUri.host
                        : session.pcName,
                    style: const TextStyle(
                      color: AppTheme.text,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  const SizedBox(height: 5),
                  SelectableText(
                    session.baseUri.toString(),
                    style: const TextStyle(color: AppTheme.muted, fontSize: 12),
                  ),
                  const SizedBox(height: 14),
                  const Text(
                    'TLS SHA-256 FINGERPRINT',
                    style: AppTheme.sectionTitle,
                  ),
                  const SizedBox(height: 7),
                  SelectableText(
                    formatFingerprint(session.fingerprint),
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      color: AppTheme.cyan,
                      fontSize: 11,
                      height: 1.7,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 12),
            _SurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Row(
                    children: [
                      Icon(Icons.devices_rounded, color: AppTheme.primary),
                      SizedBox(width: 9),
                      Text(
                        'This session',
                        style: TextStyle(fontWeight: FontWeight.w800),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    session.deviceName,
                    style: const TextStyle(color: AppTheme.muted, fontSize: 12),
                  ),
                  const SizedBox(height: 16),
                  SizedBox(
                    width: double.infinity,
                    child: OutlinedButton.icon(
                      onPressed: disconnecting ? null : onDisconnect,
                      icon: disconnecting
                          ? const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.link_off_rounded),
                      label: Text(
                        disconnecting
                            ? 'Disconnecting…'
                            : 'Disconnect this device',
                      ),
                      style: OutlinedButton.styleFrom(
                        foregroundColor: AppTheme.danger,
                        side: BorderSide(
                          color: AppTheme.danger.withValues(alpha: .45),
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _PageEyebrow extends StatelessWidget {
  const _PageEyebrow(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Text(
    text,
    style: const TextStyle(
      color: AppTheme.cyan,
      fontSize: 9,
      fontWeight: FontWeight.w900,
      letterSpacing: 1.8,
    ),
  );
}

class _SectionHeading extends StatelessWidget {
  const _SectionHeading({required this.title, required this.subtitle});
  final String title;
  final String subtitle;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(
        title,
        style: const TextStyle(
          fontSize: 10,
          fontWeight: FontWeight.w900,
          letterSpacing: 1.5,
          color: AppTheme.muted,
        ),
      ),
      const SizedBox(height: 5),
      Text(
        subtitle,
        style: const TextStyle(color: AppTheme.muted, fontSize: 12),
      ),
    ],
  );
}

class _SurfaceCard extends StatelessWidget {
  const _SurfaceCard({required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(18),
    decoration: BoxDecoration(
      color: AppTheme.surface,
      borderRadius: BorderRadius.circular(AppTheme.cardRadius),
      border: Border.all(color: AppTheme.outline),
    ),
    child: child,
  );
}

class _StatePill extends StatelessWidget {
  const _StatePill({required this.label, required this.positive});
  final String label;
  final bool positive;

  @override
  Widget build(BuildContext context) {
    final color = positive ? AppTheme.success : AppTheme.warning;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 6),
      decoration: BoxDecoration(
        color: color.withValues(alpha: .12),
        borderRadius: BorderRadius.circular(30),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: color,
          fontSize: 9,
          fontWeight: FontWeight.w900,
        ),
      ),
    );
  }
}

class _ToolCard extends StatelessWidget {
  const _ToolCard({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.accent,
    required this.onTap,
  });
  final IconData icon;
  final String title;
  final String subtitle;
  final Color accent;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Material(
    color: AppTheme.surface,
    borderRadius: BorderRadius.circular(AppTheme.cardRadius),
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(AppTheme.cardRadius),
      child: Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(AppTheme.cardRadius),
          border: Border.all(color: AppTheme.outline),
        ),
        child: Row(
          children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(
                color: accent.withValues(alpha: .13),
                borderRadius: BorderRadius.circular(14),
              ),
              child: Icon(icon, color: accent, size: 23),
            ),
            const SizedBox(width: 13),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    title,
                    style: const TextStyle(
                      fontWeight: FontWeight.w800,
                      fontSize: 13,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    subtitle,
                    style: const TextStyle(
                      color: Color(0xFF879AB5),
                      fontSize: 10,
                    ),
                  ),
                ],
              ),
            ),
            const Icon(
              Icons.arrow_forward_ios_rounded,
              color: Color(0xFF7185A1),
              size: 15,
            ),
          ],
        ),
      ),
    ),
  );
}

class _InfoBanner extends StatelessWidget {
  const _InfoBanner({required this.icon, required this.text});
  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(13),
    decoration: BoxDecoration(
      color: AppTheme.elevated,
      borderRadius: BorderRadius.circular(15),
      border: Border.all(color: AppTheme.outline),
    ),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, color: AppTheme.primary, size: 18),
        const SizedBox(width: 10),
        Expanded(
          child: Text(
            text,
            style: const TextStyle(
              color: Color(0xFFB3C2D8),
              fontSize: 11,
              height: 1.45,
            ),
          ),
        ),
      ],
    ),
  );
}
