import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../core/theme/app_theme.dart';
import '../models/pairing_target.dart';
import '../models/paired_device.dart';
import '../services/pairing_service.dart';
import 'qr_scanner_screen.dart';

class PairingScreen extends StatefulWidget {
  const PairingScreen({super.key});

  @override
  State<PairingScreen> createState() => _PairingScreenState();
}

class _PairingScreenState extends State<PairingScreen> {
  final _service = PairingService();
  final _addressController = TextEditingController();
  final _codeController = TextEditingController();
  final _nameController = TextEditingController(text: 'VPadConnect Mobile');

  bool _busy = false;
  bool _discovering = true;
  String? _error;
  List<PairedDevice> _pairedDevices = const [];
  List<DiscoveredPc> _discoveredPcs = const [];

  @override
  void initState() {
    super.initState();
    _loadPairedDevices();
    _scanLocalNetwork();
  }

  Future<void> _loadPairedDevices() async {
    final devices = await _service.loadPairedDevices();
    if (mounted) setState(() => _pairedDevices = devices);
  }

  Future<void> _scanLocalNetwork() async {
    if (mounted) setState(() => _discovering = true);
    try {
      final found = await _service.discoverLocalPcs();
      if (mounted) setState(() => _discoveredPcs = found);
    } catch (error) {
      if (mounted) {
        setState(() => _error = 'Local network discovery failed: $error');
      }
    } finally {
      if (mounted) setState(() => _discovering = false);
    }
  }

  Future<void> _connectSaved(PairedDevice device) async {
    final matches = _discoveredPcs
        .where((item) => item.pcId == device.pcId)
        .toList();
    final discovered = matches.isEmpty ? null : matches.first;
    if (discovered != null && discovered.fingerprint != device.fingerprint) {
      setState(
        () => _error =
            'The TLS certificate for ${device.name} has changed. Re-pair it with the desktop QR code to trust the new identity.',
      );
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final session = await _service.reconnect(
        device,
        discoveredAddress: discovered?.baseUri,
      );
      if (!mounted) return;
      Navigator.of(
        context,
      ).pushReplacementNamed('/companion', arguments: session);
    } on PairingException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } catch (error) {
      if (mounted) setState(() => _error = 'Could not reconnect: $error');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _forget(PairedDevice device) async {
    final choice = await showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Manage PC trust'),
        content: Text(
          'Revoking on the PC requires it to be reachable. Removing this entry from the phone only does not revoke trust on ${device.name}.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, 'local'),
            child: const Text('Remove only here'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, 'revoke'),
            child: const Text('Revoke on PC'),
          ),
        ],
      ),
    );
    if (choice == null) return;
    if (choice == 'local') {
      await _service.removePairedDeviceLocally(device);
      await _loadPairedDevices();
      if (mounted) {
        setState(
          () => _error =
              'Removed from this phone only. The PC may still trust this device. To revoke desktop trust, use Settings > Web Companion > Manage trusted mobile devices on that PC.',
        );
      }
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _service.revokePairedDeviceTrust(device);
      await _loadPairedDevices();
      if (mounted) setState(() => _error = null);
    } on PairingException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _addressController.dispose();
    _codeController.dispose();
    _nameController.dispose();
    super.dispose();
  }

  Future<void> _scanQr() async {
    final value = await Navigator.of(
      context,
    ).push<String>(MaterialPageRoute(builder: (_) => const QrScannerScreen()));
    if (value == null || !mounted) return;

    try {
      await _connect(PairingTarget.fromQr(value));
    } on FormatException catch (error) {
      setState(() => _error = error.message);
    }
  }

  Future<void> _manualPair() async {
    final formKey = GlobalKey<FormState>();
    final accepted = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppTheme.surface,
      builder: (sheetContext) {
        return Padding(
          padding: EdgeInsets.fromLTRB(
            20,
            24,
            20,
            MediaQuery.of(sheetContext).viewInsets.bottom + 24,
          ),
          child: Form(
            key: formKey,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Enter connection details',
                  style: TextStyle(fontSize: 21, fontWeight: FontWeight.w800),
                ),
                const SizedBox(height: 8),
                const Text(
                  'Use the HTTPS address and six-digit code shown in the desktop Web Companion page.',
                  style: TextStyle(color: AppTheme.muted, height: 1.45),
                ),
                const SizedBox(height: 20),
                TextFormField(
                  controller: _addressController,
                  keyboardType: TextInputType.url,
                  decoration: const InputDecoration(
                    labelText: 'PC address',
                    hintText: '192.168.1.20:8765',
                    prefixIcon: Icon(Icons.computer_rounded),
                  ),
                  validator: (value) {
                    try {
                      PairingTarget.fromManual(
                        address: value ?? '',
                        code: '000000',
                      );
                      return null;
                    } on FormatException catch (error) {
                      return error.message;
                    }
                  },
                ),
                const SizedBox(height: 14),
                TextFormField(
                  controller: _codeController,
                  keyboardType: TextInputType.number,
                  maxLength: 6,
                  inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                  decoration: const InputDecoration(
                    labelText: 'Six-digit pairing code',
                    hintText: '000000',
                    prefixIcon: Icon(Icons.password_rounded),
                    counterText: '',
                  ),
                  validator: (value) => (value?.trim().length == 6)
                      ? null
                      : 'Enter all six digits.',
                ),
                const SizedBox(height: 18),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    onPressed: () {
                      if (formKey.currentState?.validate() ?? false) {
                        Navigator.pop(sheetContext, true);
                      }
                    },
                    child: const Text('Continue securely'),
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );

    if (accepted != true || !mounted) return;
    try {
      final target = PairingTarget.fromManual(
        address: _addressController.text,
        code: _codeController.text,
      );
      await _connect(target);
    } on FormatException catch (error) {
      setState(() => _error = error.message);
    }
  }

  Future<bool> _confirmManualFingerprint(String fingerprint) async {
    if (!mounted) return false;
    return await showDialog<bool>(
          context: context,
          barrierDismissible: false,
          builder: (dialogContext) => AlertDialog(
            title: const Text('Verify this PC'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Compare this SHA-256 fingerprint with the fingerprint displayed in VPadConnect on your PC. Continue only when every character matches.',
                  style: TextStyle(height: 1.45),
                ),
                const SizedBox(height: 16),
                SelectableText(
                  formatFingerprint(fingerprint),
                  style: const TextStyle(
                    fontFamily: 'monospace',
                    color: AppTheme.cyan,
                    fontWeight: FontWeight.w700,
                    height: 1.8,
                  ),
                ),
              ],
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dialogContext, false),
                child: const Text('Cancel'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(dialogContext, true),
                child: const Text('Fingerprint matches'),
              ),
            ],
          ),
        ) ??
        false;
  }

  Future<void> _connect(PairingTarget target) async {
    setState(() {
      _busy = true;
      _error = null;
    });

    try {
      var verifiedTarget = target;
      if (target.fingerprint == null) {
        final fingerprint = await _service.discoverFingerprint(target.baseUri);
        if (!await _confirmManualFingerprint(fingerprint)) return;
        verifiedTarget = target.withFingerprint(fingerprint);
      }

      final session = await _service.pair(
        target: verifiedTarget,
        deviceName: _nameController.text,
      );
      if (!mounted) return;
      Navigator.of(
        context,
      ).pushReplacementNamed('/companion', arguments: session);
    } on PairingException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } catch (error) {
      if (mounted) setState(() => _error = 'Could not connect: $error');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _openDesktopDownload() => _openExternalUrl(
    'https://github.com/ArvinNotDev/VPadConnect/releases/latest',
  );

  Future<void> _openGitHubRepository() =>
      _openExternalUrl('https://github.com/ArvinNotDev/VPadConnect');

  Future<void> _openExternalUrl(String url) async {
    try {
      await const MethodChannel(
        'com.arvinnotdev.vpadconnect/external',
      ).invokeMethod<void>('openUrl', {'url': url});
    } on PlatformException catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(error.message ?? 'Could not open GitHub.')),
      );
    } on MissingPluginException {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Opening GitHub is unavailable on this build.'),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 520),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(24, 28, 24, 24),
              children: [
                Row(
                  children: [
                    Container(
                      width: 42,
                      height: 42,
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(14),
                        gradient: const LinearGradient(
                          colors: [AppTheme.primary, AppTheme.cyan],
                          begin: Alignment.topLeft,
                          end: Alignment.bottomRight,
                        ),
                      ),
                      child: const Icon(
                        Icons.sports_esports_rounded,
                        color: AppTheme.background,
                        size: 24,
                      ),
                    ),
                    const SizedBox(width: 10),
                    const Expanded(
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        alignment: Alignment.centerLeft,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'VPADCONNECT',
                              style: TextStyle(
                                fontWeight: FontWeight.w900,
                                letterSpacing: 1.1,
                                fontSize: 13,
                              ),
                            ),
                            SizedBox(height: 2),
                            Text(
                              'Mobile Companion',
                              style: TextStyle(
                                color: AppTheme.muted,
                                fontSize: 11,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    OutlinedButton.icon(
                      onPressed: _openDesktopDownload,
                      icon: const Icon(Icons.download_rounded, size: 16),
                      label: const Text(
                        'Download Windows\napp',
                        textAlign: TextAlign.left,
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      style: OutlinedButton.styleFrom(
                        foregroundColor: AppTheme.text,
                        side: const BorderSide(color: AppTheme.outline),
                        padding: const EdgeInsets.symmetric(
                          horizontal: 10,
                          vertical: 10,
                        ),
                        visualDensity: VisualDensity.compact,
                      ),
                    ),
                  ],
                ),
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                    onPressed: _openGitHubRepository,
                    icon: const Icon(Icons.code_rounded, size: 16),
                    label: const Text('github.com/ArvinNotDev/VPadConnect'),
                    style: TextButton.styleFrom(
                      foregroundColor: AppTheme.muted,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 2,
                        vertical: 4,
                      ),
                      textStyle: const TextStyle(fontSize: 11),
                    ),
                  ),
                ),
                const SizedBox(height: 28),
                Text(
                  'Your PC.\nYour controls.',
                  style: AppTheme.pageTitle.copyWith(
                    fontSize: 38,
                    height: 1.08,
                    letterSpacing: -1.2,
                  ),
                ),
                const SizedBox(height: 14),
                const Text(
                  'Connect your phone to VPadConnect and turn it into a game controller, touchpad, and remote control.',
                  style: TextStyle(
                    color: AppTheme.muted,
                    height: 1.55,
                    fontSize: 15,
                  ),
                ),
                const SizedBox(height: 22),
                TextField(
                  controller: _nameController,
                  maxLength: 64,
                  decoration: const InputDecoration(
                    labelText: 'This device name',
                    prefixIcon: Icon(Icons.phone_android_rounded),
                    counterText: '',
                  ),
                ),
                const SizedBox(height: 10),
                _ConnectionCard(
                  icon: Icons.qr_code_scanner_rounded,
                  title: 'Scan desktop QR code',
                  subtitle: 'Fastest and most secure way to connect',
                  primary: true,
                  onTap: _busy ? null : _scanQr,
                ),
                const SizedBox(height: 12),
                _ConnectionCard(
                  icon: Icons.keyboard_alt_outlined,
                  title: 'Enter details manually',
                  subtitle: 'Use the PC address and six-digit code',
                  onTap: _busy ? null : _manualPair,
                ),
                const SizedBox(height: 30),
                Row(
                  children: [
                    const Expanded(
                      child: Text(
                        'PAIRED PCS',
                        style: TextStyle(
                          color: AppTheme.muted,
                          fontSize: 10,
                          fontWeight: FontWeight.w900,
                          letterSpacing: 1.5,
                        ),
                      ),
                    ),
                    if (_discovering)
                      const SizedBox(
                        width: 14,
                        height: 14,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    else
                      IconButton(
                        tooltip: 'Search local network again',
                        visualDensity: VisualDensity.compact,
                        onPressed: _busy ? null : _scanLocalNetwork,
                        icon: const Icon(Icons.refresh_rounded),
                      ),
                  ],
                ),
                if (_pairedDevices.isEmpty)
                  const Padding(
                    padding: EdgeInsets.only(bottom: 14),
                    child: Text(
                      'Your trusted PCs will appear here after the first QR pairing.',
                      style: TextStyle(
                        color: AppTheme.muted,
                        fontSize: 12,
                        height: 1.4,
                      ),
                    ),
                  )
                else
                  ..._pairedDevices.map((device) {
                    final matches = _discoveredPcs
                        .where((item) => item.pcId == device.pcId)
                        .toList();
                    final discovered = matches.isEmpty ? null : matches.first;
                    final changed =
                        discovered != null &&
                        discovered.fingerprint != device.fingerprint;
                    final subtitle = changed
                        ? 'Certificate changed · reconnect blocked'
                        : discovered != null
                        ? 'Available · ${discovered.baseUri.host}'
                        : 'Unavailable · last address ${device.baseUri.host}';
                    return Padding(
                      padding: const EdgeInsets.only(bottom: 9),
                      child: _ConnectionCard(
                        icon: discovered == null
                            ? Icons.cloud_off_rounded
                            : Icons.computer_rounded,
                        title: device.name,
                        subtitle: subtitle,
                        primary: discovered != null && !changed,
                        onTap: _busy || changed
                            ? null
                            : () => _connectSaved(device),
                        trailing: IconButton(
                          tooltip: 'Forget ${device.name}',
                          onPressed: _busy ? null : () => _forget(device),
                          icon: const Icon(
                            Icons.delete_outline_rounded,
                            color: AppTheme.danger,
                          ),
                        ),
                      ),
                    );
                  }),
                ..._discoveredPcs
                    .where(
                      (pc) => !_pairedDevices.any(
                        (device) => device.pcId == pc.pcId,
                      ),
                    )
                    .map(
                      (pc) => Padding(
                        padding: const EdgeInsets.only(bottom: 9),
                        child: _ConnectionCard(
                          icon: Icons.devices_other_rounded,
                          title: pc.name,
                          subtitle:
                              'New PC found · scan its desktop QR code to pair securely',
                          onTap: _busy ? null : _scanQr,
                        ),
                      ),
                    ),
                if (!_discovering &&
                    _pairedDevices.isEmpty &&
                    _discoveredPcs.isEmpty)
                  const Padding(
                    padding: EdgeInsets.only(bottom: 14),
                    child: Text(
                      'No VPadConnect PCs found yet. Check that the desktop server is running on this Wi-Fi network. A network firewall can block discovery; QR pairing is still available.',
                      style: TextStyle(
                        color: AppTheme.muted,
                        fontSize: 12,
                        height: 1.4,
                      ),
                    ),
                  ),
                if (_busy) ...[
                  const LinearProgressIndicator(minHeight: 3),
                  const SizedBox(height: 12),
                  const Text(
                    'Verifying the desktop identity and pairing securely…',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: AppTheme.muted, fontSize: 12),
                  ),
                ],
                if (_error != null) ...[
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: AppTheme.danger.withValues(alpha: .12),
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(
                        color: AppTheme.danger.withValues(alpha: .45),
                      ),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Icon(
                          Icons.error_outline_rounded,
                          color: AppTheme.danger,
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            _error!,
                            style: const TextStyle(
                              color: AppTheme.danger,
                              height: 1.4,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
                const SizedBox(height: 26),
                const Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(Icons.shield_outlined, color: AppTheme.cyan, size: 19),
                    SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'Local connection · HTTPS certificate verification · No account required',
                        style: TextStyle(
                          color: AppTheme.subtle,
                          fontSize: 11,
                          height: 1.5,
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _ConnectionCard extends StatelessWidget {
  const _ConnectionCard({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
    this.primary = false,
    this.trailing,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback? onTap;
  final bool primary;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final border = primary ? AppTheme.primary : AppTheme.outline;
    return Material(
      color: primary ? AppTheme.elevated : AppTheme.surface,
      borderRadius: BorderRadius.circular(AppTheme.cardRadius),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(AppTheme.cardRadius),
        child: Container(
          padding: const EdgeInsets.all(18),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(AppTheme.cardRadius),
            border: Border.all(color: border),
          ),
          child: Row(
            children: [
              Container(
                width: 46,
                height: 46,
                decoration: BoxDecoration(
                  color: primary
                      ? AppTheme.primary.withValues(alpha: 0.16)
                      : AppTheme.elevated,
                  borderRadius: BorderRadius.circular(15),
                ),
                child: Icon(
                  icon,
                  color: primary ? AppTheme.primary : AppTheme.text,
                  size: 23,
                ),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: const TextStyle(fontWeight: FontWeight.w800),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      subtitle,
                      style: const TextStyle(
                        color: AppTheme.muted,
                        fontSize: 12,
                      ),
                    ),
                  ],
                ),
              ),
              trailing ??
                  const Icon(
                    Icons.chevron_right_rounded,
                    color: AppTheme.muted,
                  ),
            ],
          ),
        ),
      ),
    );
  }
}
