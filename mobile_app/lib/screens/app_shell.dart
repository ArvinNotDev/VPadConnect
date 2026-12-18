import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../core/theme/app_theme.dart';
import '../models/pairing_target.dart';
import '../services/connection_foreground_service.dart';
import '../services/pairing_service.dart';
import '../services/remote_input_service.dart';
import '../services/file_transfer_service.dart';
import 'gamepad_view.dart' show GamepadView;
import 'touchpad_view.dart' show TouchpadView;
import 'remote_view.dart' show RemoteView;
import 'file_transfer_view.dart' show FileTransferView;
import 'system_monitor_view.dart' show SystemMonitorView;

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
  bool _foregroundServiceStarted = false;
  bool _foregroundServiceStarting = false;
  bool _postNotificationsGranted = false;
  bool _postNotificationsPermissionAttempted = false;
  bool _notificationAccessEnabled = false;
  bool _notificationListenerConnected = false;
  bool _notificationMirroringEnabled = false;
  bool _phoneBatterySharingEnabled = false;
  final Set<String> _promptedTransferRequests = {};
  final List<Map<String, dynamic>> _transferPromptQueue = [];
  bool _transferPromptActive = false;
  static const int _fileTransferTabIndex = 4;
  static const _fileChannel = MethodChannel(
    'com.arvinnotdev.vpadconnect/files',
  );
  late final PairingService _pairingService;
  late final ConnectionForegroundService _nativeConnectionService;
  late final RemoteInputService _input;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _pairingService = PairingService();
    _nativeConnectionService = ConnectionForegroundService();
    _input = RemoteInputService(
      widget.session,
      pairingService: _pairingService,
    );
    _input.status.addListener(_handleConnectionState);
    _input.transferRequests.addListener(_handleTransferRequests);
    unawaited(
      ConnectionForegroundService.installDisconnectHandler(
        _disconnectFromNotification,
        onNavigate: _navigateFromNotification,
      ),
    );
    _loadNativePreferences();
    _input.connect();
  }

  Future<void> _loadNativePreferences() async {
    final postNotificationsGranted = await _nativeConnectionService
        .isPostNotificationsPermissionGranted();
    final notificationAccess = await _nativeConnectionService
        .isNotificationAccessEnabled();
    var notificationListenerConnected = await _nativeConnectionService
        .isNotificationListenerConnected();
    // Android may grant Notification Access before it finishes binding the
    // listener service. Recheck briefly instead of showing a false failure.
    for (
      var attempt = 0;
      notificationAccess && !notificationListenerConnected && attempt < 5;
      attempt++
    ) {
      await Future<void>.delayed(const Duration(milliseconds: 400));
      if (!mounted) return;
      notificationListenerConnected = await _nativeConnectionService
          .isNotificationListenerConnected();
    }
    final notificationMirror = await _nativeConnectionService
        .loadNotificationMirroringEnabled();
    final clipboardSync = await _nativeConnectionService
        .loadClipboardSyncEnabled();
    final batterySharing = await _nativeConnectionService
        .loadPhoneBatterySharingEnabled();
    if (!mounted) return;
    if (postNotificationsGranted) {
      _postNotificationsPermissionAttempted = true;
    }
    setState(() {
      _postNotificationsGranted = postNotificationsGranted;
      _notificationAccessEnabled = notificationAccess;
      _notificationListenerConnected = notificationListenerConnected;
      _notificationMirroringEnabled = notificationMirror;
      _phoneBatterySharingEnabled = batterySharing;
    });
    _input.setClipboardSyncEnabled(clipboardSync);
  }

  Future<void> _setNotificationMirroring(bool enabled) async {
    await _nativeConnectionService.saveNotificationMirroringEnabled(enabled);
    if (mounted) setState(() => _notificationMirroringEnabled = enabled);
    if (!enabled) return;

    final accessGranted = await _nativeConnectionService
        .isNotificationAccessEnabled();
    if (!accessGranted) {
      await _nativeConnectionService.openNotificationAccessSettings();
    } else {
      await _nativeConnectionService.requestNotificationListenerRebind();
    }
    await _refreshNotificationListenerState();
  }

  Future<void> _refreshNotificationListenerState() async {
    final accessGranted = await _nativeConnectionService
        .isNotificationAccessEnabled();
    var listenerConnected = await _nativeConnectionService
        .isNotificationListenerConnected();
    for (
      var attempt = 0;
      accessGranted && !listenerConnected && attempt < 5;
      attempt++
    ) {
      await Future<void>.delayed(const Duration(milliseconds: 400));
      if (!mounted) return;
      listenerConnected = await _nativeConnectionService
          .isNotificationListenerConnected();
    }
    if (!mounted) return;
    setState(() {
      _notificationAccessEnabled = accessGranted;
      _notificationListenerConnected = listenerConnected;
    });
  }

  Future<void> _repairNotificationListener() async {
    final accessGranted = await _nativeConnectionService
        .isNotificationAccessEnabled();
    if (!accessGranted) {
      await _nativeConnectionService.openNotificationAccessSettings();
    } else {
      await _nativeConnectionService.requestNotificationListenerRebind();
    }
    await _refreshNotificationListenerState();
  }

  Future<void> _openAppNotificationSettings() async {
    await _nativeConnectionService.openAppNotificationSettings();
  }

  Future<void> _setPhoneBatterySharing(bool enabled) async {
    await _nativeConnectionService.savePhoneBatterySharingEnabled(enabled);
    if (mounted) setState(() => _phoneBatterySharingEnabled = enabled);
  }

  void _navigateFromNotification(int index) {
    if (!mounted || index < 0 || index > 6) return;
    _selectTab(index);
  }

  void _handleConnectionState() {
    if (_input.status.value == 'Session expired' && !_terminalStatusHandled) {
      _terminalStatusHandled = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) widget.onDisconnect();
      });
    }
    unawaited(_syncForegroundNotification());
  }

  void _handleTransferRequests() {
    for (final request in _input.transferRequests.value) {
      final id = request['request_id']?.toString();
      if (id == null ||
          request['status'] != 'waiting' ||
          !_promptedTransferRequests.add(id)) {
        continue;
      }
      _transferPromptQueue.add(Map<String, dynamic>.from(request));
    }
    _showNextTransferPrompt();
  }

  void _showNextTransferPrompt() {
    if (!mounted || _transferPromptActive || _transferPromptQueue.isEmpty) {
      return;
    }
    _transferPromptActive = true;
    final request = _transferPromptQueue.removeAt(0);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) {
        _transferPromptActive = false;
        return;
      }
      unawaited(
        _promptForTransfer(request).whenComplete(() {
          _transferPromptActive = false;
          _showNextTransferPrompt();
        }),
      );
    });
  }

  Future<void> _promptForTransfer(Map<String, dynamic> request) async {
    final id = request['request_id']?.toString() ?? '';
    if (id.isEmpty || !mounted) return;
    final current = _input.transferRequests.value.where(
      (item) => item['request_id'] == id,
    );
    if (current.isEmpty || current.first['status'] != 'waiting') return;
    final transfer = FileTransferService(widget.session);
    final createdAtSeconds =
        num.tryParse(request['created_at']?.toString() ?? '')?.toInt();
    final createdAt = DateTime.fromMillisecondsSinceEpoch(
      (createdAtSeconds ?? DateTime.now().millisecondsSinceEpoch ~/ 1000) * 1000,
    );
    final expiryRemaining = createdAt
        .add(const Duration(minutes: 5))
        .difference(DateTime.now());
    Timer? expiryTimer;
    var expiryTimerStarted = false;
    var busy = false;
    var receiving = false;
    var settled = false;
    var status = 'Accept to receive this file into your selected folder.';
    StateSetter? updateDialogState;
    void handleRemoteTransferState() {
      final currentRequest = _input.transferRequests.value.where(
        (item) => item['request_id'] == id,
      );
      if (currentRequest.isEmpty) return;
      final remoteStatus = currentRequest.first['status']?.toString();
      if (!{'cancelled', 'expired', 'failed', 'declined'}.contains(remoteStatus)) {
        return;
      }
      final update = updateDialogState;
      if (update == null || !mounted) return;
      update(() {
        busy = false;
        receiving = false;
        settled = true;
        status = switch (remoteStatus) {
          'cancelled' => 'The other device cancelled this transfer.',
          'expired' => 'This request expired. Ask the PC to send it again.',
          'declined' => 'The other device declined this transfer.',
          _ => 'The transfer failed on the other device.',
        };
      });
    }
    _input.transferRequests.addListener(handleRemoteTransferState);
    try {
      await showDialog<void>(
        context: context,
        barrierDismissible: false,
        builder: (dialogContext) => StatefulBuilder(
          builder: (context, updateDialog) {
            updateDialogState = updateDialog;
            if (!expiryTimerStarted && !receiving && !settled) {
              expiryTimerStarted = true;
              expiryTimer = Timer(
                expiryRemaining.isNegative ? Duration.zero : expiryRemaining,
                () {
                  if (!context.mounted) return;
                  updateDialog(() {
                    busy = false;
                    settled = true;
                    status = 'This request expired. Ask the PC to send it again.';
                  });
                  Navigator.of(context).pop();
                },
              );
            }
            return AlertDialog(
          title: const Text('Incoming file'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                (request['name'] ?? 'File').toString(),
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 5),
              Text(
                '${request['device_name'] ?? 'PC'} · ${_transferSize(request['size'])}',
                style: const TextStyle(color: AppTheme.muted),
              ),
              const SizedBox(height: 12),
              if (busy) const LinearProgressIndicator(),
              const SizedBox(height: 8),
              Text(status, style: const TextStyle(color: AppTheme.muted)),
            ],
          ),
          actions: [
            if (!settled)
              TextButton(
                onPressed: busy && !receiving
                    ? null
                    : () async {
                      if (receiving) {
                        try {
                          await transfer.cancelActiveTransfer(id);
                          _input.updateTransferRequest(id, 'cancelled');
                          updateDialog(() {
                            busy = false;
                            receiving = false;
                            settled = true;
                            status = 'Transfer cancelled.';
                          });
                          if (dialogContext.mounted) {
                            Navigator.of(dialogContext).pop();
                          }
                        } catch (error) {
                          updateDialog(() {
                            status = error.toString();
                          });
                        }
                        return;
                      }
                      expiryTimer?.cancel();
                      updateDialog(() {
                        busy = true;
                        status = 'Declining request…';
                      });
                      try {
                        await transfer.decideRequest(id, accepted: false);
                        _input.updateTransferRequest(id, 'declined');
                        if (dialogContext.mounted) {
                          Navigator.of(dialogContext).pop();
                        }
                      } catch (error) {
                        updateDialog(() {
                          busy = false;
                          status = error.toString();
                        });
                      }
                    },
                child: Text(receiving ? 'Cancel transfer' : 'Decline'),
              ),
            FilledButton(
              onPressed: settled
                  ? () => Navigator.of(dialogContext).pop()
                  : busy
                  ? null
                  : () async {
                      expiryTimer?.cancel();
                      updateDialog(() {
                        busy = true;
                        receiving = true;
                        status = 'Waiting for the file…';
                      });
                      try {
                        final location = await transfer.acceptAndDownload(
                          request,
                          onAccepted: () {
                            if (mounted) _selectTab(_fileTransferTabIndex);
                          },
                          onProgress: (received, total) {
                            if (dialogContext.mounted) {
                              updateDialog(() {
                                status =
                                    'Receiving ${_transferSize(received)} of ${_transferSize(total)}';
                              });
                            }
                          },
                        );
                        _input.updateTransferRequest(id, 'complete');
                        await _saveMobileTransferHistory({
                          'direction': 'Received',
                          'name': (request['name'] ?? 'File').toString(),
                          'size': request['size'] ?? 0,
                          'location': location,
                          'createdAt': DateTime.now().millisecondsSinceEpoch,
                        });
                        if (dialogContext.mounted) {
                          Navigator.of(dialogContext).pop();
                        }
                      } catch (error) {
                        final cancelled = _input.transferRequests.value.any(
                          (item) =>
                              item['request_id'] == id &&
                              item['status'] == 'cancelled',
                        );
                        if (!cancelled) {
                          _input.updateTransferRequest(id, 'failed');
                        }
                        if (dialogContext.mounted) {
                          updateDialog(() {
                            busy = false;
                            receiving = false;
                            settled = true;
                            status = cancelled
                                ? 'The other device cancelled this transfer.'
                                : error.toString();
                          });
                        }
                      }
                    },
              child: Text(settled ? 'Close' : 'Accept'),
            ),
          ],
        );
          },
        ),
      );
    } finally {
      expiryTimer?.cancel();
      _input.transferRequests.removeListener(handleRemoteTransferState);
    }
  }

  Future<void> _saveMobileTransferHistory(Map<String, dynamic> entry) async {
    try {
      final raw = await _fileChannel.invokeMethod<String>('getTransferHistory');
      final decoded = jsonDecode(raw ?? '[]');
      final history = decoded is List
          ? decoded
                .whereType<Map>()
                .map((item) => Map<String, dynamic>.from(item))
                .toList()
          : <Map<String, dynamic>>[];
      await _fileChannel.invokeMethod<void>('setTransferHistory', {
        'history': jsonEncode([entry, ...history].take(100).toList()),
      });
    } catch (_) {
      // The received file is already committed; local history is best-effort.
    }
  }

  String _transferSize(dynamic value) {
    final bytes = value is int ? value : int.tryParse('$value') ?? 0;
    if (bytes < 1024) return '$bytes B';
    if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }

  Future<void> _syncForegroundNotification() async {
    if (_foregroundServiceStarting) return;
    _foregroundServiceStarting = true;
    try {
      final status = _input.status.value;
      if (status == 'Session expired' || status == 'Disconnected') {
        if (_foregroundServiceStarted) {
          _foregroundServiceStarted = false;
          if (mounted) setState(() {});
          await _nativeConnectionService.stop();
        }
        return;
      }

      if (!_input.connected.value && !_foregroundServiceStarted) return;
      final pcName = widget.session.pcName.isEmpty
          ? widget.session.baseUri.host
          : widget.session.pcName;

      if (!_foregroundServiceStarted) {
        // Check the current grant first. The runtime prompt is shown at most
        // once per paired session; after the user returns from Settings, the
        // current state is re-read without showing another prompt.
        var permissionGranted = await _nativeConnectionService
            .isPostNotificationsPermissionGranted();
        if (permissionGranted) {
          _postNotificationsPermissionAttempted = true;
        } else if (!_postNotificationsPermissionAttempted) {
          _postNotificationsPermissionAttempted = true;
          permissionGranted = await _nativeConnectionService
              .requestPostNotificationsPermission();
        }
        if (!mounted) return;
        setState(() => _postNotificationsGranted = permissionGranted);
        if (!_input.connected.value ||
            _input.status.value == 'Session expired' ||
            _input.status.value == 'Disconnected') {
          return;
        }
        final started = await _nativeConnectionService.start(
          pcName: pcName,
          status: status,
          pcHost: widget.session.baseUri.host,
          pcPort: widget.session.baseUri.port,
          token: widget.session.token,
          fingerprint: widget.session.fingerprint,
        );
        _foregroundServiceStarted = started;
        if (mounted) setState(() {});
        if (!mounted && started) {
          await _nativeConnectionService.stop();
          _foregroundServiceStarted = false;
        }
      } else {
        final updated = await _nativeConnectionService.update(
          pcName: pcName,
          status: status,
          pcHost: widget.session.baseUri.host,
          pcPort: widget.session.baseUri.port,
          token: widget.session.token,
          fingerprint: widget.session.fingerprint,
        );
        if (!updated) {
          _foregroundServiceStarted = false;
          if (mounted) setState(() {});
        }
      }
    } finally {
      _foregroundServiceStarting = false;
    }
  }

  Future<void> _retryForegroundService() async {
    if (!_input.connected.value || _disconnecting) return;
    await _syncForegroundNotification();
  }

  void _disconnectFromNotification() {
    if (mounted) unawaited(_disconnect());
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _input.status.removeListener(_handleConnectionState);
    _input.transferRequests.removeListener(_handleTransferRequests);
    _input.dispose();
    if (_foregroundServiceStarted) {
      unawaited(_nativeConnectionService.stop());
      _foregroundServiceStarted = false;
    }
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final resumed = state == AppLifecycleState.resumed;
    if (_isForeground != resumed && mounted) {
      setState(() => _isForeground = resumed);
    }
    if (resumed) {
      _input.onAppResumed();
      if (_selectedIndex == 6) _input.startMonitor();
      _loadNativePreferences();
      unawaited(_syncForegroundNotification());
    } else {
      _input.releaseAll();
      _input.onAppPaused();
      if (_selectedIndex == 6) _input.stopMonitor();
    }
  }

  Future<void> _disconnect() async {
    if (_disconnecting) return;
    setState(() => _disconnecting = true);
    await _pairingService.disconnect(widget.session);
    _foregroundServiceStarted = false;
    await _nativeConnectionService.stop();
    if (mounted) widget.onDisconnect();
  }

  @override
  Widget build(BuildContext context) {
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
      RemoteView(session: widget.session, input: _input),
      FileTransferView(session: widget.session, input: _input),
      InfoView(
        session: widget.session,
        disconnecting: _disconnecting,
        onDisconnect: _disconnect,
        notificationAccessEnabled: _notificationAccessEnabled,
        notificationListenerConnected: _notificationListenerConnected,
        notificationMirroringEnabled: _notificationMirroringEnabled,
        onNotificationMirroringChanged: _setNotificationMirroring,
        onOpenNotificationSettings: _repairNotificationListener,
        postNotificationsGranted: _postNotificationsGranted,
        foregroundServiceStarted: _foregroundServiceStarted,
        onRetryForegroundService: _retryForegroundService,
        onOpenAppNotificationSettings: _openAppNotificationSettings,
        phoneBatterySharingEnabled: _phoneBatterySharingEnabled,
        onPhoneBatterySharingChanged: _setPhoneBatterySharing,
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
                        PopupMenuItem(value: 4, child: Text('Info')),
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
                  icon: Icon(Icons.swap_horiz_rounded),
                  label: 'File Transfer',
                ),
                NavigationDestination(
                  icon: Icon(Icons.info_outline_rounded),
                  label: 'Info',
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
              final terminal = value == 'Session expired';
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
                icon: Icons.monitor_heart_rounded,
                title: 'System Monitor',
                subtitle: 'Live PC metrics and full-screen Dock Mode',
                accent: AppTheme.warning,
                onTap: () => onOpenTab(5),
              ),
            ];

            return ListView(
              padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
              children: [
                const _PageEyebrow('YOUR WORKSPACE'),
                const SizedBox(height: 8),
                const Text(
                  'Your PC,\nwithin reach.',
                  style: AppTheme.pageTitle,
                ),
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
                            label: session.gamepadAvailable
                                ? 'READY'
                                : 'LIMITED',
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

const MethodChannel _externalLinksChannel = MethodChannel(
  'com.arvinnotdev.vpadconnect/external',
);

Future<void> _openExternalLink(BuildContext context, String url) async {
  try {
    await _externalLinksChannel.invokeMethod<void>('openUrl', {'url': url});
  } on PlatformException catch (error) {
    if (!context.mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(error.message ?? 'Could not open this link.')),
    );
  } on MissingPluginException {
    if (!context.mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('External links are unavailable on this build.'),
      ),
    );
  }
}

class InfoView extends StatelessWidget {
  const InfoView({
    required this.session,
    required this.disconnecting,
    required this.onDisconnect,
    required this.notificationAccessEnabled,
    required this.notificationListenerConnected,
    required this.notificationMirroringEnabled,
    required this.onNotificationMirroringChanged,
    required this.onOpenNotificationSettings,
    required this.postNotificationsGranted,
    required this.foregroundServiceStarted,
    required this.onRetryForegroundService,
    required this.onOpenAppNotificationSettings,
    required this.phoneBatterySharingEnabled,
    required this.onPhoneBatterySharingChanged,
    super.key,
  });

  final PairedSession session;
  final bool disconnecting;
  final VoidCallback onDisconnect;
  final bool notificationAccessEnabled;
  final bool notificationListenerConnected;
  final bool notificationMirroringEnabled;
  final ValueChanged<bool> onNotificationMirroringChanged;
  final VoidCallback onOpenNotificationSettings;
  final bool postNotificationsGranted;
  final bool foregroundServiceStarted;
  final VoidCallback onRetryForegroundService;
  final VoidCallback onOpenAppNotificationSettings;
  final bool phoneBatterySharingEnabled;
  final ValueChanged<bool> onPhoneBatterySharingChanged;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppTheme.contentMaxWidth),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 18, 20, 28),
          children: [
            const _PageEyebrow('VPADCONNECT'),
            const SizedBox(height: 8),
            const Text('Info', style: AppTheme.pageTitle),
            const SizedBox(height: 8),
            const Text(
              'Connection security, this session and project links.',
              style: TextStyle(
                color: AppTheme.muted,
                fontSize: 13,
                height: 1.45,
              ),
            ),
            const SizedBox(height: 22),
            _SurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Row(
                    children: [
                      Icon(
                        Icons.verified_user_outlined,
                        color: AppTheme.success,
                      ),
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
            const SizedBox(height: 12),
            _SurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      const Icon(Icons.bolt_rounded, color: AppTheme.primary),
                      const SizedBox(width: 9),
                      const Expanded(
                        child: Text(
                          'Background connection',
                          style: TextStyle(fontWeight: FontWeight.w800),
                        ),
                      ),
                      _StatePill(
                        label: foregroundServiceStarted ? 'ACTIVE' : 'INACTIVE',
                        positive: foregroundServiceStarted,
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  const Text(
                    'VPadConnect keeps its foreground service, WebSocket heartbeat and network locks active while the app remains running. Android can still stop apps after Force Stop, device shutdown or system-level restrictions.',
                    style: TextStyle(
                      color: AppTheme.muted,
                      fontSize: 12,
                      height: 1.45,
                    ),
                  ),
                  const SizedBox(height: 14),
                  if (!foregroundServiceStarted) ...[
                    const _InfoBanner(
                      icon: Icons.warning_amber_rounded,
                      text:
                          'The Android foreground service is not confirmed as running. The app can reconnect while open, but background reliability may be reduced.',
                    ),
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: OutlinedButton.icon(
                        onPressed: onRetryForegroundService,
                        icon: const Icon(Icons.refresh_rounded),
                        label: const Text('Retry background service'),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],
                  if (!postNotificationsGranted) ...[
                    const _InfoBanner(
                      icon: Icons.notifications_off_outlined,
                      text:
                          'Android notification permission is not granted. The foreground connection can still run, but its persistent notification will not appear in the notification drawer.',
                    ),
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: OutlinedButton.icon(
                        onPressed: onOpenAppNotificationSettings,
                        icon: const Icon(Icons.settings_outlined),
                        label: const Text('Open app notification settings'),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    value: notificationMirroringEnabled,
                    onChanged: onNotificationMirroringChanged,
                    title: const Text('Mirror phone notifications'),
                    subtitle: Text(
                      !notificationAccessEnabled
                          ? 'Android Notification Access is not granted. Enable mirroring to open the system permission screen.'
                          : !notificationMirroringEnabled
                          ? 'Android access is granted. Enable this switch to start mirroring to the connected Windows PC.'
                          : notificationListenerConnected
                          ? 'Android listener is connected. The Windows device must also have Phone notification mirroring enabled.'
                          : 'Android access is granted, but its listener is disconnected. Use the repair action to rebind it.',
                      style: const TextStyle(
                        color: AppTheme.muted,
                        fontSize: 11,
                      ),
                    ),
                  ),
                  if (!notificationAccessEnabled ||
                      (notificationMirroringEnabled &&
                          !notificationListenerConnected))
                    Align(
                      alignment: Alignment.centerLeft,
                      child: OutlinedButton.icon(
                        onPressed: onOpenNotificationSettings,
                        icon: const Icon(Icons.notifications_active_outlined),
                        label: Text(
                          notificationAccessEnabled
                              ? 'Reconnect notification listener'
                              : 'Open notification access settings',
                        ),
                      ),
                    ),
                  const Divider(height: 18),
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    value: phoneBatterySharingEnabled,
                    onChanged: onPhoneBatterySharingChanged,
                    title: const Text('Share phone battery status'),
                    subtitle: const Text(
                      'Send battery percentage and charging status to the connected Windows PC once per minute.',
                      style: TextStyle(color: AppTheme.muted, fontSize: 11),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 18),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                OutlinedButton.icon(
                  onPressed: () => _openExternalLink(
                    context,
                    'https://github.com/ArvinNotDev/VPadConnect',
                  ),
                  icon: const Icon(Icons.code_rounded),
                  label: const Text('GitHub'),
                ),
                FilledButton.icon(
                  onPressed: () => _openExternalLink(
                    context,
                    'https://reymit.ir/arvinnotdev',
                  ),
                  icon: const Icon(Icons.coffee_rounded),
                  label: const Text('Buy me a coffee'),
                ),
              ],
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
                    style: const TextStyle(color: AppTheme.muted, fontSize: 10),
                  ),
                ],
              ),
            ),
            const Icon(
              Icons.arrow_forward_ios_rounded,
              color: AppTheme.subtle,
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
              color: AppTheme.muted,
              fontSize: 11,
              height: 1.45,
            ),
          ),
        ),
      ],
    ),
  );
}
