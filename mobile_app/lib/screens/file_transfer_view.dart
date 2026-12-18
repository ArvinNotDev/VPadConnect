import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart' hide PlatformException, MissingPluginException;

import '../core/theme/app_theme.dart';
import '../services/file_transfer_service.dart';
import '../services/pairing_service.dart';
import '../services/remote_input_service.dart';

class FileTransferView extends StatefulWidget {
  const FileTransferView({
    required this.session,
    required this.input,
    super.key,
  });
  final PairedSession session;
  final RemoteInputService input;

  @override
  State<FileTransferView> createState() => _FileTransferViewState();
}

class _FileTransferViewState extends State<FileTransferView> {
  static const _native = MethodChannel('com.arvinnotdev.vpadconnect/files');
  late final FileTransferService _service = FileTransferService(widget.session);
  List<RemoteFile> _files = [];
  List<Map<String, dynamic>> _history = [];
  bool _busy = false;
  String? _activeRequestId;
  String _destination = 'Downloads/VPadConnect';
  double? _progress;
  String _status = 'Choose a file to send or review an incoming request.';

  @override
  void initState() {
    super.initState();
    widget.input.transferRequests.addListener(_changed);
    unawaited(_refreshFiles());
    unawaited(_refreshDestination());
    unawaited(_refreshHistory());
  }

  @override
  void dispose() {
    widget.input.transferRequests.removeListener(_changed);
    super.dispose();
  }

  void _changed() {
    if (mounted) {
      setState(() {});
      unawaited(_refreshFiles());
      unawaited(_refreshHistory());
    }
  }

  Future<void> _refreshDestination() async {
    try {
      final result = await _native.invokeMethod<String>(
        'getTransferDestination',
      );
      if (mounted) {
        final destination = result == null || result == 'downloads'
            ? 'Downloads/VPadConnect'
            : result.startsWith('content://')
            ? 'Selected Android folder'
            : result;
        setState(() => _destination = destination);
      }
    } on PlatformException catch (error) {
      if (mounted) {
        setState(
          () => _status =
              error.message ??
              'The saved destination is unavailable. Choose another folder.',
        );
      }
    }
  }

  Future<void> _chooseDestination() async {
    try {
      final result = await _native.invokeMethod<String>(
        'pickTransferDestination',
      );
      if (result != null && mounted) {
        setState(
          () => _destination = result.startsWith('content://')
              ? 'Selected Android folder'
              : result,
        );
      }
    } on PlatformException catch (error) {
      if (mounted) {
        _message(error.message ?? 'Could not select the destination folder.');
      }
    }
  }

  Future<void> _refreshFiles() async {
    try {
      final items =
          await _native.invokeListMethod<Map<dynamic, dynamic>>(
            'listTransferFiles',
          ) ??
          [];
      if (mounted) {
        setState(
          () => _files = items
              .where((item) => item['isDirectory'] != true)
              .map(
                (item) => RemoteFile(
                  id: item['uri']?.toString() ?? '',
                  name: item['name']?.toString() ?? 'File',
                  size: item['size'] is int ? item['size'] as int : 0,
                  direction: 'received',
                ),
              )
              .toList(),
        );
      }
    } on PlatformException catch (error) {
      if (mounted) {
        _message(
          error.message ?? 'The destination is unavailable. Choose it again.',
        );
      }
    }
  }

  Future<void> _refreshHistory() async {
    try {
      final raw = await _native.invokeMethod<String>('getTransferHistory');
      final decoded = jsonDecode(raw ?? '[]');
      if (mounted && decoded is List) {
        setState(
          () => _history = decoded
              .whereType<Map>()
              .map((item) => Map<String, dynamic>.from(item))
              .toList(),
        );
      }
    } catch (error) {
      if (mounted) {
        setState(() => _status = 'Could not load transfer history: $error');
      }
    }
  }

  Future<void> _recordHistory(
    String direction,
    String name,
    int size,
    String location,
  ) async {
    final entry = {
      'direction': direction,
      'name': name,
      'size': size,
      'location': location,
      'createdAt': DateTime.now().millisecondsSinceEpoch,
    };
    final updated = [entry, ..._history].take(100).toList();
    setState(() => _history = updated);
    try {
      await _native.invokeMethod<void>('setTransferHistory', {
        'history': jsonEncode(updated),
      });
    } on PlatformException {
      if (mounted) {
        _message('Transfer completed, but its history could not be saved on this device.');
      }
    } on MissingPluginException {
      if (mounted) {
        _message('Transfer completed, but local history storage is unavailable in this build.');
      }
    }
  }

  Future<void> _sendFile() async {
    if (_busy) return;
    final selection = await FilePicker.pickFile();
    if (selection == null) return;
    setState(() {
      _busy = true;
      _progress = null;
      _status = 'Waiting for the PC to accept ${selection.name}…';
    });
    try {
      final result = await _service.upload(
        selection,
        fileName: selection.name,
        onRequestCreated: (id) {
          if (mounted) setState(() => _activeRequestId = id);
        },
        onStatus: (value) {
          if (mounted) setState(() => _status = value);
        },
        onProgress: (sent, total) {
          if (mounted) {
            setState(() => _progress = total == 0 ? 1 : sent / total);
          }
        },
      );
      if (mounted) {
        setState(() => _status = 'Sent ${result.name} successfully.');
      }
      await _recordHistory(
        'Sent',
        result.name,
        result.size,
        selection.path ?? selection.uri.toString(),
      );
    } catch (error) {
      if (mounted) setState(() => _status = error.toString());
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
          _activeRequestId = null;
        });
      }
    }
  }

  Future<void> _cancelTransfer() async {
    final id = _activeRequestId;
    if (id == null) return;
    try {
      await _service.cancelActiveTransfer(id);
      if (mounted) {
        setState(() {
          _status = 'Transfer cancelled.';
          _busy = false;
          _activeRequestId = null;
        });
      }
    } catch (error) {
      if (mounted) _message(error.toString());
    }
  }

  Future<void> _openFile(RemoteFile file) async {
    try {
      await _native.invokeMethod<void>('openTransferLocation', {
        'uri': file.id,
      });
    } on PlatformException catch (error) {
      _message(error.message ?? 'This file is no longer available.');
    }
  }

  void _message(String value) => ScaffoldMessenger.of(
    context,
  ).showSnackBar(SnackBar(content: Text(value)));

  @override
  Widget build(BuildContext context) {
    final requests = widget.input.transferRequests.value;
    final incomingCards = requests.map((request) {
      final status = (request['status'] ?? 'waiting').toString();
      return Card(
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                (request['name'] ?? 'File').toString(),
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
              Text(
                '${request['device_name'] ?? 'PC'}  ·  ${_size(request['size'])}  ·  ${status.toUpperCase()}',
                style: const TextStyle(color: AppTheme.muted, fontSize: 12),
              ),
              if (status == 'waiting')
                const Padding(
                  padding: EdgeInsets.only(top: 8),
                  child: Text(
                    'Review the incoming-file dialog to accept or decline this request.',
                    style: TextStyle(color: AppTheme.muted, fontSize: 12),
                  ),
                ),
            ],
          ),
        ),
      );
    }).toList();

    return RefreshIndicator(
      color: AppTheme.primary,
      backgroundColor: AppTheme.elevated,
      onRefresh: _refreshAll,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 24),
      children: [
        Container(
          padding: const EdgeInsets.all(18),
          decoration: BoxDecoration(
            color: AppTheme.elevated,
            borderRadius: BorderRadius.circular(20),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Expanded(
                    child: Text(
                      'File Transfer',
                      style: TextStyle(fontSize: 23, fontWeight: FontWeight.w800),
                    ),
                  ),
                  IconButton(
                    tooltip: 'Refresh files and history',
                    onPressed: _busy ? null : _refreshAll,
                    icon: const Icon(Icons.refresh_rounded),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              const Text(
                'Private, reviewed transfers between your phone and PC.',
                style: TextStyle(color: AppTheme.muted),
              ),
              const SizedBox(height: 16),
              FilledButton.icon(
                onPressed: _busy ? null : _sendFile,
                icon: const Icon(Icons.upload_file_rounded),
                label: const Text('Send a file to PC'),
              ),
              if (_busy && _activeRequestId != null)
                TextButton.icon(
                  onPressed: _cancelTransfer,
                  icon: const Icon(Icons.close_rounded),
                  label: const Text('Cancel transfer'),
                ),
              const SizedBox(height: 12),
              Text(_status, style: const TextStyle(color: AppTheme.muted)),
              if (_progress != null) ...[
                const SizedBox(height: 10),
                LinearProgressIndicator(value: _progress),
              ],
            ],
          ),
        ),
        const SizedBox(height: 14),
        _section(
          'Incoming requests · ${requests.length}',
          requests.isEmpty
              ? const Text(
                  'No pending requests.',
                  style: TextStyle(color: AppTheme.muted),
                )
              : Column(children: incomingCards),
        ),
        const SizedBox(height: 14),
        _section(
          'Shared folder · ${_files.length}',
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.folder_outlined, color: AppTheme.cyan, size: 18),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      _destination,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: AppTheme.muted, fontSize: 12),
                    ),
                  ),
                  IconButton(
                    tooltip: 'Change destination',
                    onPressed: _busy ? null : _chooseDestination,
                    icon: const Icon(Icons.folder_open_rounded),
                  ),
                ],
              ),
              if (_files.isEmpty)
                const Text(
                  'No received files in this folder yet.',
                  style: TextStyle(color: AppTheme.muted),
                ),
              ..._files.map(
                (file) => ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.insert_drive_file_outlined),
                  title: Text(
                    file.name,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  subtitle: Text(_size(file.size)),
                  onTap: () => _openFile(file),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        _section(
          'Transfer history · ${_history.length}',
          _history.isEmpty
              ? const Text(
                  'Completed transfers will appear here.',
                  style: TextStyle(color: AppTheme.muted),
                )
              : Column(
                  children: _history.map((entry) {
                    return FutureBuilder<bool>(
                      future: _locationAvailable(
                        (entry['location'] ?? '').toString(),
                      ),
                      builder: (context, snapshot) => ListTile(
                        contentPadding: EdgeInsets.zero,
                        leading: Icon(
                          entry['direction'] == 'Received'
                              ? Icons.download_done_rounded
                              : Icons.upload_rounded,
                        ),
                        title: Text(
                          (entry['name'] ?? 'File').toString(),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        subtitle: Text(
                          "${entry['direction']}  ·  ${_size(entry['size'])}  ·  ${snapshot.data == false ? 'No longer on this device' : 'Available'}",
                          style: const TextStyle(color: AppTheme.muted),
                        ),
                        trailing: Icon(
                          snapshot.data == false
                              ? Icons.cloud_off_outlined
                              : Icons.check_circle_outline_rounded,
                        ),
                        onTap: snapshot.data == false
                            ? null
                            : () => _openHistory(entry),
                      ),
                    );
                  }).toList(),
                ),
        ),
      ],
      ),
    );
  }

  Future<void> _refreshAll() async {
    await Future.wait([
      _refreshFiles(),
      _refreshDestination(),
      _refreshHistory(),
    ]);
  }

  Widget _section(String title, Widget content) => Container(
    margin: const EdgeInsets.only(bottom: 4),
    padding: const EdgeInsets.all(16),
    decoration: BoxDecoration(
      color: AppTheme.surface,
      borderRadius: BorderRadius.circular(18),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 10),
        content,
      ],
    ),
  );
  Future<bool> _locationAvailable(String location) async {
    if (location.isEmpty) return false;
    if (location.startsWith('content://')) {
      return await _native.invokeMethod<bool>('isTransferLocationAvailable', {
            'uri': location,
          }) ??
          false;
    }
    return File(location).exists();
  }

  Future<void> _openHistory(Map<String, dynamic> entry) async {
    final location = (entry['location'] ?? '').toString();
    if (location.startsWith('content://')) {
      return _openFile(
        RemoteFile(
          id: location,
          name: (entry['name'] ?? '').toString(),
          size: entry['size'] as int? ?? 0,
          direction: 'received',
        ),
      );
    }
    _message('This sent file is available at $location.');
  }

  String _size(dynamic raw) {
    final bytes = raw is int ? raw : int.tryParse('$raw') ?? 0;
    if (bytes < 1024) return '$bytes B';
    if (bytes < 1048576) return '${(bytes / 1024).toStringAsFixed(1)} KB';
    if (bytes < 1073741824) {
      return '${(bytes / 1048576).toStringAsFixed(1)} MB';
    }
    return '${(bytes / 1073741824).toStringAsFixed(2)} GB';
  }
}
