import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:material_ui/material_ui.dart';

import '../core/theme/app_theme.dart';
import '../services/pairing_service.dart';
import '../services/remote_action_service.dart';
import '../services/remote_input_service.dart';
import '../services/file_transfer_service.dart';

class RemoteView extends StatefulWidget {
  const RemoteView({required this.session, required this.input, super.key});

  final PairedSession session;
  final RemoteInputService input;

  @override
  State<RemoteView> createState() => _RemoteViewState();
}

class _RemoteViewState extends State<RemoteView> {
  late final RemoteActionService _actions;
  late final FileTransferService _fileTransfers;
  List<RemoteFile> _remoteFiles = [];
  bool _loadingFiles = false;
  bool _transferringFile = false;
  final TextEditingController _textController = TextEditingController();
  final FocusNode _textFocusNode = FocusNode();
  final TextEditingController _clipboardController = TextEditingController();
  final Set<String> _capabilities = {};
  String? _lastClearedText;
  bool _liveTyping = false;
  bool _sendingText = false;
  String _liveMirroredText = '';
  int _liveRemoteCaretOffset = 0;
  Future<void> _liveActionQueue = Future<void>.value();
  bool _loading = true;
  String? _error;
  String? _lastAction;
  String _pcName = 'Windows PC';
  String _operatingSystem = 'Desktop';
  String? _selectedShortcut = 'copy';

  @override
  void initState() {
    super.initState();
    _actions = RemoteActionService(widget.session);
    _fileTransfers = FileTransferService(widget.session);
    widget.input.clipboardSyncEnabled.addListener(_handleClipboardSyncChanged);
    _textController.addListener(_handleLiveSelectionChange);
    _refreshStatus();
  }

  @override
  void dispose() {
    widget.input.clipboardSyncEnabled.removeListener(_handleClipboardSyncChanged);
    _textController.removeListener(_handleLiveSelectionChange);
    _textController.dispose();
    _textFocusNode.dispose();
    _clipboardController.dispose();
    _actions.dispose();
    super.dispose();
  }

  bool _allowed(String permission) => _capabilities.contains(permission);

  void _handleClipboardSyncChanged() {
    if (mounted) setState(() {});
  }

  Future<void> _refreshFiles() async {
    if (!_allowed('file_transfer') || _loadingFiles) return;
    setState(() => _loadingFiles = true);
    try {
      final files = await _fileTransfers.listFiles();
      if (mounted) setState(() => _remoteFiles = files);
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(error.toString())),
        );
      }
    } finally {
      if (mounted) setState(() => _loadingFiles = false);
    }
  }

  Future<void> _uploadFile() async {
    if (!_allowed('file_transfer') || _transferringFile) return;
    final selection = await FilePicker.platform.pickFiles(
      allowMultiple: false,
      withData: false,
    );
    if (selection == null || selection.files.isEmpty) return;
    final path = selection.files.single.path;
    if (path == null) {
      _showTransferMessage('This file provider did not expose a readable file path.');
      return;
    }
    setState(() => _transferringFile = true);
    try {
      final result = await _fileTransfers.upload(File(path));
      _showTransferMessage('Uploaded ${result.name} to this PC.');
      await _refreshFiles();
    } catch (error) {
      _showTransferMessage(error.toString());
    } finally {
      if (mounted) setState(() => _transferringFile = false);
    }
  }

  Future<void> _downloadFile(RemoteFile file) async {
    if (!_allowed('file_transfer') || _transferringFile) return;
    final directoryPath = await FilePicker.platform.getDirectoryPath(
      dialogTitle: 'Choose a destination folder',
    );
    if (directoryPath == null) return;
    setState(() => _transferringFile = true);
    try {
      final saved = await _fileTransfers.download(file, Directory(directoryPath));
      _showTransferMessage('Saved ${saved.path}.');
    } catch (error) {
      _showTransferMessage(error.toString());
    } finally {
      if (mounted) setState(() => _transferringFile = false);
    }
  }

  Future<void> _deleteRemoteFile(RemoteFile file) async {
    if (file.direction != 'phone_to_pc' || _transferringFile) return;
    setState(() => _transferringFile = true);
    try {
      await _fileTransfers.delete(file);
      await _refreshFiles();
    } catch (error) {
      _showTransferMessage(error.toString());
    } finally {
      if (mounted) setState(() => _transferringFile = false);
    }
  }

  void _showTransferMessage(String value) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(value)),
    );
  }

  String _formatFileSize(int bytes) {
    if (bytes < 1024) return '${bytes} B';
    if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }

  Future<void> _refreshStatus() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final result = await _actions.send('pc_status');
      final capabilities = result['capabilities'];
      if (capabilities is Map<String, dynamic>) {
        _capabilities
          ..clear()
          ..addAll(
            capabilities.entries
                .where((entry) => entry.value == true)
                .map((entry) => entry.key),
          );
      }
      if (!mounted) return;
      setState(() {
        _pcName = (result['computer_name'] ?? 'Windows PC').toString();
        _operatingSystem = (result['operating_system'] ?? 'Desktop').toString();
        _loading = false;
      });
      if (_allowed('file_transfer')) {
        _refreshFiles();
      }
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = error.toString();
      });
    }
  }

  Future<void> _run(
    String action, [
    Map<String, dynamic> payload = const {},
  ]) async {
    setState(() {
      _error = null;
      _lastAction = 'Sending…';
    });
    try {
      final result = await _actions.send(action, payload);
      if (!mounted) return;
      setState(() {
        _lastAction = '${action.replaceAll('_', ' ')} completed';
      });
      if (action == 'clipboard_get') {
        _clipboardController.text = (result['text'] ?? '').toString();
      }
      if (result['truncated'] == true && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Clipboard text was shortened to 3000 characters.')),
        );
      }
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error.toString();
        _lastAction = null;
      });
    }
  }

  Future<void> _sendBufferedText() async {
    final text = _textController.text;
    if (text.isEmpty ||
        !_allowed('keyboard') ||
        _loading ||
        _sendingText) {
      return;
    }

    setState(() => _sendingText = true);
    try {
      await _run('keyboard_text', {'text': text});
      if (!mounted || _error != null) return;

      setState(() {
        _lastClearedText = text;
        _textController.clear();
      });
    } finally {
      if (mounted) setState(() => _sendingText = false);
    }
  }

  void _restoreLastText() {
    final previous = _lastClearedText;
    if (previous == null || _textController.text.isNotEmpty || _liveTyping) {
      return;
    }
    setState(() {
      _textController.value = TextEditingValue(
        text: previous,
        selection: TextSelection.collapsed(offset: previous.length),
      );
      _lastClearedText = null;
    });
  }

  Future<void> _setLiveTyping(bool enabled) async {
    if (enabled == _liveTyping || _sendingText) return;

    setState(() {
      if (enabled) {
        // Keep any unsent draft available through Restore rather than sending
        // it unexpectedly when the user switches input modes.
        if (_textController.text.isNotEmpty) {
          _lastClearedText = _textController.text;
        }
        _textController.clear();
      } else {
        if (_liveMirroredText.isNotEmpty) {
          _lastClearedText = _liveMirroredText;
        }
        _textController.clear();
      }
      _liveTyping = enabled;
      _liveMirroredText = _textController.text;
      final selection = _textController.selection;
      _liveRemoteCaretOffset = selection.isValid
          ? selection.extentOffset.clamp(0, _textController.text.length).toInt()
          : _textController.text.length;
    });

    if (enabled) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _liveTyping) {
          FocusScope.of(context).requestFocus(_textFocusNode);
        }
      });
    }
  }

  void _handleLiveSelectionChange() {
    if (!_liveTyping) return;
    final value = _textController.value;
    if (value.text != _liveMirroredText || !value.selection.isValid) return;

    final nextOffset = value.selection.extentOffset
        .clamp(0, value.text.length)
        .toInt();
    if (nextOffset == _liveRemoteCaretOffset) return;

    _enqueueCursorMove(
      value.text,
      _liveRemoteCaretOffset,
      nextOffset,
    );
    _liveRemoteCaretOffset = nextOffset;
  }

  void _handleTextChanged(String value, {int? caretOffset}) {
    if (!_liveTyping) {
      setState(() {});
      return;
    }

    final previous = _liveMirroredText;
    if (previous == value) return;

    final prefix = _commonPrefixLength(previous, value);
    final suffix = _commonSuffixLength(previous, value, prefix);
    final oldEnd = previous.length - suffix;
    final newEnd = value.length - suffix;
    final removed = previous.substring(prefix, oldEnd);
    final inserted = value.substring(prefix, newEnd);
    final remoteCaret = _liveRemoteCaretOffset
        .clamp(0, previous.length)
        .toInt();

    if (removed.isNotEmpty) {
      final count = removed.runes.length;
      if (inserted.isEmpty && remoteCaret == oldEnd) {
        _enqueueRepeatedKey('BACKSPACE', count);
      } else if (inserted.isEmpty && remoteCaret == prefix) {
        _enqueueRepeatedKey('DELETE', count);
      } else {
        _enqueueCursorMove(previous, remoteCaret, oldEnd);
        _enqueueRepeatedKey('BACKSPACE', count);
      }
    }

    if (inserted.isNotEmpty) {
      if (removed.isEmpty) {
        _enqueueCursorMove(previous, remoteCaret, prefix);
      }
      _enqueueLiveAction('keyboard_text', {'text': inserted});
    }

    final selection = _textController.selection;
    final nextCaret = (caretOffset ??
            (selection.isValid ? selection.extentOffset : value.length))
        .clamp(0, value.length)
        .toInt();
    _liveMirroredText = value;
    _liveRemoteCaretOffset = prefix + inserted.length;
    // Keep the relative desktop caret position synchronized with the local
    // editor after ordinary typing, deletion, or replacement.
    if (nextCaret != _liveRemoteCaretOffset) {
      _enqueueCursorMove(
        value,
        _liveRemoteCaretOffset,
        nextCaret,
      );
      _liveRemoteCaretOffset = nextCaret;
    }
  }

  int _commonPrefixLength(String a, String b) {
    final limit = a.length < b.length ? a.length : b.length;
    var index = 0;
    while (index < limit && a.codeUnitAt(index) == b.codeUnitAt(index)) {
      index++;
    }
    if (index > 0 &&
        index < a.length &&
        _isHighSurrogate(a.codeUnitAt(index - 1)) &&
        _isLowSurrogate(a.codeUnitAt(index))) {
      index--;
    }
    return index;
  }

  int _commonSuffixLength(String a, String b, int prefix) {
    var count = 0;
    final maxCount = (a.length - prefix) < (b.length - prefix)
        ? a.length - prefix
        : b.length - prefix;
    while (count < maxCount &&
        a.codeUnitAt(a.length - count - 1) ==
            b.codeUnitAt(b.length - count - 1)) {
      count++;
    }
    if (count > 0) {
      final aStart = a.length - count;
      final bStart = b.length - count;
      if ((aStart > 0 &&
              _isHighSurrogate(a.codeUnitAt(aStart - 1)) &&
              _isLowSurrogate(a.codeUnitAt(aStart))) ||
          (bStart > 0 &&
              _isHighSurrogate(b.codeUnitAt(bStart - 1)) &&
              _isLowSurrogate(b.codeUnitAt(bStart)))) {
        count--;
      }
    }
    return count;
  }

  bool _isHighSurrogate(int value) => value >= 0xD800 && value <= 0xDBFF;
  bool _isLowSurrogate(int value) => value >= 0xDC00 && value <= 0xDFFF;

  void _enqueueCursorMove(String text, int from, int to) {
    if (from == to) return;
    final start = from < to ? from : to;
    final end = from < to ? to : from;
    final count = text.substring(start, end).runes.length;
    _enqueueRepeatedKey(to < from ? 'LEFT' : 'RIGHT', count);
  }

  void _enqueueRepeatedKey(String key, int count) {
    for (var index = 0; index < count; index++) {
      _enqueueLiveAction('keyboard_key', {'key': key});
    }
  }

  void _enqueueLiveAction(
    String action, [
    Map<String, dynamic> payload = const {},
  ]) {
    _liveActionQueue = _liveActionQueue.then((_) async {
      if (!mounted) return;
      try {
        await _actions.send(action, payload);
      } catch (error) {
        if (!mounted) return;
        setState(() => _error = error.toString());
      }
    });
  }

  void _sendKeyboardKey(String key) {
    if (!_liveTyping) {
      _run('keyboard_key', {'key': key});
      return;
    }

    if (key == 'ENTER') {
      _replaceLiveSelection('\n');
    } else if (key == 'BACKSPACE') {
      _deleteLiveText(forward: false);
    } else if (key == 'DELETE') {
      _deleteLiveText(forward: true);
    } else if (key == 'LEFT' ||
        key == 'RIGHT' ||
        key == 'HOME' ||
        key == 'END') {
      _moveLiveCursor(key);
    } else {
      _enqueueLiveAction('keyboard_key', {'key': key});
    }
  }

  void _moveLiveCursor(String key) {
    final value = _textController.value;
    final text = value.text;
    final selection = value.selection.isValid
        ? value.selection
        : TextSelection.collapsed(offset: text.length);
    final offset = selection.extentOffset;
    if (text.isEmpty) {
      _enqueueLiveAction('keyboard_key', {'key': key});
      return;
    }

    int nextOffset;
    if (!selection.isCollapsed) {
      nextOffset = key == 'LEFT' || key == 'HOME'
          ? selection.start
          : selection.end;
    } else if (key == 'LEFT') {
      if (offset <= 0) {
        _enqueueLiveAction('keyboard_key', {'key': key});
        return;
      }
      final rune = text.substring(0, offset).runes.last;
      nextOffset = offset - (rune > 0xFFFF ? 2 : 1);
    } else if (key == 'RIGHT') {
      if (offset >= text.length) {
        _enqueueLiveAction('keyboard_key', {'key': key});
        return;
      }
      final rune = text.substring(offset).runes.first;
      nextOffset = offset + (rune > 0xFFFF ? 2 : 1);
    } else if (key == 'HOME') {
      nextOffset = offset == 0 ? 0 : text.lastIndexOf('\n', offset - 1) + 1;
    } else {
      final lineEnd = text.indexOf('\n', offset);
      nextOffset = lineEnd < 0 ? text.length : lineEnd;
    }

    if (nextOffset == offset) {
      _enqueueLiveAction('keyboard_key', {'key': key});
      return;
    }
    _textController.selection = TextSelection.collapsed(offset: nextOffset);
  }

  void _sendKeyboardModifier(String key, bool pressed) {
    final payload = {'key': key, 'pressed': pressed};
    if (_liveTyping) {
      _enqueueLiveAction('keyboard_modifier', payload);
    } else {
      _run('keyboard_modifier', payload);
    }
  }

  void _sendKeyboardShortcut() {
    final shortcut = _selectedShortcut;
    if (shortcut == null) return;
    final payload = {'shortcut': shortcut};
    if (_liveTyping) {
      _enqueueLiveAction('keyboard_shortcut', payload);
    } else {
      _run('keyboard_shortcut', payload);
    }
  }

  void _replaceLiveSelection(String replacement) {
    final value = _textController.value;
    final selection = value.selection.isValid
        ? value.selection
        : TextSelection.collapsed(offset: value.text.length);
    final start = selection.start;
    final end = selection.end;
    final updated = value.text.replaceRange(start, end, replacement);
    final caret = start + replacement.length;
    _textController.value = TextEditingValue(
      text: updated,
      selection: TextSelection.collapsed(offset: caret),
    );
    _handleTextChanged(updated, caretOffset: caret);
  }

  void _deleteLiveText({required bool forward}) {
    final value = _textController.value;
    final selection = value.selection.isValid
        ? value.selection
        : TextSelection.collapsed(offset: value.text.length);
    var start = selection.start;
    var end = selection.end;

    if (selection.isCollapsed) {
      if (forward) {
        if (end >= value.text.length) {
          _enqueueLiveAction('keyboard_key', {'key': 'DELETE'});
          return;
        }
        final rune = value.text.substring(end).runes.first;
        end += rune > 0xFFFF ? 2 : 1;
      } else {
        if (start <= 0) {
          _enqueueLiveAction('keyboard_key', {'key': 'BACKSPACE'});
          return;
        }
        final rune = value.text.substring(0, start).runes.last;
        start -= rune > 0xFFFF ? 2 : 1;
      }
    }

    final updated = value.text.replaceRange(start, end, '');
    _textController.value = TextEditingValue(
      text: updated,
      selection: TextSelection.collapsed(offset: start),
    );
    _handleTextChanged(updated, caretOffset: start);
  }

  Future<void> _confirmPower(String command) async {
    final destructive = const {'logoff', 'restart', 'shutdown', 'sleep'}.contains(command);
    if (destructive) {
      final confirmed = await showDialog<bool>(
            context: context,
            builder: (dialogContext) => AlertDialog(
              title: Text('${_powerTitle(command)}?'),
              content: Text('This action will be sent to $_pcName. Continue?'),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(dialogContext, false),
                  child: const Text('Cancel'),
                ),
                FilledButton(
                  onPressed: () => Navigator.pop(dialogContext, true),
                  child: const Text('Confirm'),
                ),
              ],
            ),
          ) ??
          false;
      if (!confirmed) return;
    }
    await _run('power_action', {'command': command});
  }

  String _powerTitle(String command) {
    switch (command) {
      case 'restart':
        return 'Restart PC';
      case 'shutdown':
        return 'Shut down PC';
      case 'sleep':
        return 'Put PC to sleep';
      case 'logoff':
        return 'Sign out';
      case 'display_off':
        return 'Turn display off';
      default:
        return 'Lock PC';
    }
  }

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppTheme.contentMaxWidth),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 16, 18, 28),
          children: [
        const _Eyebrow('DESKTOP TOOLS'),
        const SizedBox(height: 5),
        const Text('PC Remote', style: TextStyle(fontSize: 26, fontWeight: FontWeight.w900)),
        const SizedBox(height: 5),
        const Text(
          'Send commands to your connected Windows PC.',
          style: TextStyle(color: AppTheme.muted, fontSize: 12),
        ),
        const SizedBox(height: 16),
        _RemoteCard(
          title: 'Connected PC',
          subtitle: 'Desktop identity and permission status.',
          child: Row(
            children: [
              const Icon(Icons.computer_rounded, color: AppTheme.primary, size: 24),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(_pcName, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 13)),
                    const SizedBox(height: 3),
                    Text(_operatingSystem, style: const TextStyle(color: AppTheme.muted, fontSize: 10)),
                  ],
                ),
              ),
              IconButton(
                onPressed: _loading ? null : _refreshStatus,
                icon: _loading
                    ? const SizedBox(width: 17, height: 17, child: CircularProgressIndicator(strokeWidth: 2))
                    : const Icon(Icons.refresh_rounded),
                tooltip: 'Refresh permissions',
              ),
            ],
          ),
        ),
        if (_error != null) ...[
          const SizedBox(height: 10),
          _Notice(_error!, warning: true),
        ],
        if (_lastAction != null) ...[
          const SizedBox(height: 10),
          _Notice(_lastAction!),
        ],
        if (!_loading && _capabilities.isEmpty) ...[
          const SizedBox(height: 10),
          const _Notice(
            'No optional PC Remote permissions are enabled on the desktop. Enable the required permissions in VPadConnect settings.',
            warning: true,
          ),
        ],
        const SizedBox(height: 14),
        _RemoteCard(
          title: 'Keyboard & text',
          subtitle: _liveTyping
              ? 'Live typing is active · every change is sent to the PC.'
              : 'Draft text first, or enable live typing to send each change.',
          enabled: _allowed('keyboard') && !_loading,
          child: Column(
            children: [
              SwitchListTile.adaptive(
                contentPadding: EdgeInsets.zero,
                value: _liveTyping,
                onChanged: _loading || !_allowed('keyboard') || _sendingText
                    ? null
                    : _setLiveTyping,
                title: const Text(
                  'Live typing',
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w800),
                ),
                subtitle: Text(
                  _liveTyping
                      ? 'Characters, edits and new lines go to the PC immediately.'
                      : 'Each keystroke is sent as you type; no Send text button.',
                  style: const TextStyle(fontSize: 10),
                ),
                activeThumbColor: AppTheme.primary,
              ),
              Stack(
                children: [
                  TextField(
                    controller: _textController,
                    focusNode: _textFocusNode,
                    minLines: 2,
                    maxLines: 4,
                    maxLength: 4096,
                    keyboardType: TextInputType.multiline,
                    textInputAction: TextInputAction.newline,
                    onChanged: _handleTextChanged,
                    decoration: InputDecoration(
                      contentPadding: const EdgeInsets.fromLTRB(12, 12, 52, 12),
                      hintText: _liveTyping
                          ? 'Type here — changes are sent live to your PC…'
                          : 'Type text to send to your PC…',
                      counterText: '',
                    ),
                  ),
                  Positioned(
                    top: 2,
                    right: 2,
                    child: IconButton(
                      tooltip: 'Backspace on PC',
                      onPressed: !_allowed('keyboard') || _loading || _sendingText
                          ? null
                          : () => _sendKeyboardKey('BACKSPACE'),
                      icon: const Icon(Icons.backspace_outlined),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              if (_liveTyping)
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 10,
                  ),
                  decoration: BoxDecoration(
                    color: AppTheme.success.withValues(alpha: .09),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(
                      color: AppTheme.success.withValues(alpha: .3),
                    ),
                  ),
                  child: const Row(
                    children: [
                      Icon(
                        Icons.bolt_rounded,
                        color: AppTheme.success,
                        size: 17,
                      ),
                      SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          'LIVE · No manual send required',
                          style: TextStyle(
                            color: AppTheme.success,
                            fontSize: 11,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                    ],
                  ),
                )
              else
                Row(
                  children: [
                    Expanded(
                      child: FilledButton.icon(
                        onPressed: !_allowed('keyboard') ||
                                _loading ||
                                _sendingText ||
                                _textController.text.isEmpty
                            ? null
                            : _sendBufferedText,
                        icon: _sendingText
                            ? const SizedBox(
                                width: 16,
                                height: 16,
                                child: CircularProgressIndicator(strokeWidth: 2),
                              )
                            : const Icon(Icons.send_rounded),
                        label: Text(_sendingText ? 'Sending…' : 'Send text'),
                      ),
                    ),
                    if (_lastClearedText != null &&
                        _textController.text.isEmpty) ...[
                      const SizedBox(width: 8),
                      OutlinedButton.icon(
                        onPressed: _restoreLastText,
                        icon: const Icon(Icons.undo_rounded),
                        label: const Text('Restore'),
                      ),
                    ],
                  ],
                ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 7,
                runSpacing: 7,
                children: [
                  _ActionButton('Enter', Icons.keyboard_return_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('ENTER')),
                  _ActionButton('Tab', Icons.keyboard_tab_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('TAB')),
                  _ActionButton('Esc', Icons.cancel_outlined, !_allowed('keyboard'), () => _sendKeyboardKey('ESCAPE')),
                  _ActionButton('Backspace', Icons.backspace_outlined, !_allowed('keyboard'), () => _sendKeyboardKey('BACKSPACE')),
                  _ActionButton('↑', Icons.keyboard_arrow_up_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('UP')),
                  _ActionButton('↓', Icons.keyboard_arrow_down_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('DOWN')),
                  _ActionButton('←', Icons.keyboard_arrow_left_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('LEFT')),
                  _ActionButton('→', Icons.keyboard_arrow_right_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('RIGHT')),
                  _ActionButton('Delete', Icons.delete_outline_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('DELETE')),
                  _ActionButton('Home', Icons.first_page_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('HOME')),
                  _ActionButton('End', Icons.last_page_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('END')),
                  _ActionButton('PgUp', Icons.keyboard_double_arrow_up_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('PAGE_UP')),
                  _ActionButton('PgDn', Icons.keyboard_double_arrow_down_rounded, !_allowed('keyboard'), () => _sendKeyboardKey('PAGE_DOWN')),
                ],
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 7,
                runSpacing: 7,
                children: [
                  _ModifierButton(label: 'CTRL', keyName: 'CTRL', onChanged: (pressed) => _sendKeyboardModifier('CTRL', pressed)),
                  _ModifierButton(label: 'SHIFT', keyName: 'SHIFT', onChanged: (pressed) => _sendKeyboardModifier('SHIFT', pressed)),
                  _ModifierButton(label: 'ALT', keyName: 'ALT', onChanged: (pressed) => _sendKeyboardModifier('ALT', pressed)),
                  _ModifierButton(label: 'WIN', keyName: 'WIN', onChanged: (pressed) => _sendKeyboardModifier('WIN', pressed)),
                ],
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: DropdownButtonFormField<String>(
                      initialValue: _selectedShortcut,
                      decoration: const InputDecoration(labelText: 'Shortcut'),
                      items: const [
                        DropdownMenuItem(value: 'copy', child: Text('Copy')),
                        DropdownMenuItem(value: 'paste', child: Text('Paste')),
                        DropdownMenuItem(value: 'cut', child: Text('Cut')),
                        DropdownMenuItem(value: 'undo', child: Text('Undo')),
                        DropdownMenuItem(value: 'redo', child: Text('Redo')),
                        DropdownMenuItem(value: 'select_all', child: Text('Select all')),
                        DropdownMenuItem(value: 'save', child: Text('Save')),
                        DropdownMenuItem(value: 'find', child: Text('Find')),
                        DropdownMenuItem(value: 'alt_tab', child: Text('Switch window')),
                        DropdownMenuItem(value: 'show_desktop', child: Text('Show desktop')),
                      ],
                      onChanged: (value) => setState(() => _selectedShortcut = value),
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    onPressed: !_allowed('keyboard') || _loading || _selectedShortcut == null
                        ? null
                        : _sendKeyboardShortcut,
                    child: const Text('Run'),
                  ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),
        _RemoteCard(
          title: 'Media & volume',
          subtitle: 'Playback controls and system volume.',
          enabled: _allowed('media') && !_loading,
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _ActionButton('Previous', Icons.skip_previous_rounded, !_allowed('media'), () => _run('media', {'command': 'previous_track'})),
              _ActionButton('Play / pause', Icons.play_arrow_rounded, !_allowed('media'), () => _run('media', {'command': 'play_pause'})),
              _ActionButton('Next', Icons.skip_next_rounded, !_allowed('media'), () => _run('media', {'command': 'next_track'})),
              _ActionButton('Volume −', Icons.volume_down_rounded, !_allowed('media'), () => _run('media', {'command': 'volume_down'})),
              _ActionButton('Mute', Icons.volume_off_rounded, !_allowed('media'), () => _run('media', {'command': 'mute'})),
              _ActionButton('Volume +', Icons.volume_up_rounded, !_allowed('media'), () => _run('media', {'command': 'volume_up'})),
              _ActionButton('Stop', Icons.stop_rounded, !_allowed('media'), () => _run('media', {'command': 'stop'})),
            ],
          ),
        ),
        const SizedBox(height: 10),
        _RemoteCard(
          title: 'Clipboard',
          subtitle: 'Transfer text between your phone and PC.',
          enabled: _allowed('clipboard') && !_loading,
          child: Column(
            children: [
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: widget.input.clipboardSyncEnabled.value,
                onChanged: !_allowed('clipboard_sync') || _loading
                    ? null
                    : widget.input.setClipboardSyncEnabled,
                title: const Text('Automatic two-way sync'),
                subtitle: Text(
                  _allowed('clipboard_sync')
                      ? 'Keep phone and PC text in sync while permitted by Android.'
                      : 'Enable this permission for this phone in the Windows app.',
                  style: const TextStyle(color: AppTheme.muted, fontSize: 11),
                ),
              ),
              TextField(
                controller: _clipboardController,
                minLines: 2,
                maxLines: 4,
                maxLength: 4096,
                onChanged: (_) => setState(() {}),
                decoration: const InputDecoration(hintText: 'Clipboard text…', counterText: ''),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: !_allowed('clipboard') || _loading
                          ? null
                          : () => _run('clipboard_set', {'text': _clipboardController.text}),
                      child: const Text('Send to PC'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: FilledButton(
                      onPressed: !_allowed('clipboard') || _loading
                          ? null
                          : () => _run('clipboard_get'),
                      child: const Text('Read PC clipboard'),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),
        _RemoteCard(
          title: 'File transfer',
          subtitle: 'Send files to the PC and download files from its shared folder (100 MB limit).',
          enabled: _allowed('file_transfer') && !_loading,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: FilledButton.icon(
                      onPressed: !_allowed('file_transfer') || _transferringFile
                          ? null
                          : _uploadFile,
                      icon: _transferringFile
                          ? const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.upload_file_rounded),
                      label: const Text('Send to PC'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  IconButton(
                    tooltip: 'Refresh PC files',
                    onPressed: !_allowed('file_transfer') || _loadingFiles
                        ? null
                        : _refreshFiles,
                    icon: _loadingFiles
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.refresh_rounded),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              if (_remoteFiles.isEmpty && !_loadingFiles)
                const Text(
                  'No files are available. Place PC-to-phone files in the VPadConnect shared transfer folder.',
                  style: TextStyle(color: AppTheme.muted, fontSize: 11),
                ),
              ..._remoteFiles.map((file) => ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: Icon(
                      file.direction == 'pc_to_phone'
                          ? Icons.download_rounded
                          : Icons.upload_rounded,
                    ),
                    title: Text(
                      file.name,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    subtitle: Text(
                      '${_formatFileSize(file.size)} · ${file.direction == 'pc_to_phone' ? 'From PC' : 'Sent from phone'}',
                      style: const TextStyle(color: AppTheme.muted, fontSize: 10),
                    ),
                    trailing: Wrap(
                      spacing: 0,
                      children: [
                        IconButton(
                          tooltip: 'Download',
                          onPressed: _transferringFile
                              ? null
                              : () => _downloadFile(file),
                          icon: const Icon(Icons.download_rounded),
                        ),
                        if (file.direction == 'phone_to_pc')
                          IconButton(
                            tooltip: 'Delete from PC',
                            onPressed: _transferringFile
                                ? null
                                : () => _deleteRemoteFile(file),
                            icon: const Icon(Icons.delete_outline_rounded),
                          ),
                      ],
                    ),
                  )),
            ],
          ),
        ),
        const SizedBox(height: 10),
        _RemoteCard(
          title: 'Quick launch',
          subtitle: 'Open supported desktop applications.',
          enabled: _allowed('app_launch') && !_loading,
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _ActionButton('Browser', Icons.language_rounded, !_allowed('app_launch'), () => _run('launch_app', {'app': 'browser'})),
              _ActionButton('Explorer', Icons.folder_open_rounded, !_allowed('app_launch'), () => _run('launch_app', {'app': 'explorer'})),
              _ActionButton('Calculator', Icons.calculate_rounded, !_allowed('app_launch'), () => _run('launch_app', {'app': 'calculator'})),
              _ActionButton('Notepad', Icons.notes_rounded, !_allowed('app_launch'), () => _run('launch_app', {'app': 'notepad'})),
              _ActionButton('Downloads', Icons.download_rounded, !_allowed('app_launch'), () => _run('launch_app', {'app': 'downloads'})),
            ],
          ),
        ),
        const SizedBox(height: 10),
        _RemoteCard(
          title: 'Presentation',
          subtitle: 'Navigate and control slide presentations.',
          enabled: _allowed('presentation') && !_loading,
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _ActionButton('Previous', Icons.arrow_back_rounded, !_allowed('presentation'), () => _run('presentation', {'command': 'previous'})),
              _ActionButton('Next', Icons.arrow_forward_rounded, !_allowed('presentation'), () => _run('presentation', {'command': 'next'})),
              _ActionButton('Start', Icons.play_arrow_rounded, !_allowed('presentation'), () => _run('presentation', {'command': 'start'})),
              _ActionButton('End', Icons.stop_rounded, !_allowed('presentation'), () => _run('presentation', {'command': 'end'})),
              _ActionButton('Black screen', Icons.visibility_off_rounded, !_allowed('presentation'), () => _run('presentation', {'command': 'black_screen'})),
            ],
          ),
        ),
        const SizedBox(height: 10),
        _RemoteCard(
          title: 'Power actions',
          subtitle: 'These operations run on the Windows PC.',
          enabled: _allowed('power') && !_loading,
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _ActionButton('Lock', Icons.lock_rounded, !_allowed('power'), () => _confirmPower('lock')),
              _ActionButton('Sleep', Icons.bedtime_rounded, !_allowed('power'), () => _confirmPower('sleep')),
              _ActionButton('Log off', Icons.logout_rounded, !_allowed('power'), () => _confirmPower('logoff')),
              _ActionButton('Display off', Icons.monitor_rounded, !_allowed('power'), () => _confirmPower('display_off')),
              _ActionButton('Restart', Icons.restart_alt_rounded, !_allowed('power'), () => _confirmPower('restart'), danger: true),
              _ActionButton('Shut down', Icons.power_settings_new_rounded, !_allowed('power'), () => _confirmPower('shutdown'), danger: true),
            ],
          ),
        ),
        const SizedBox(height: 12),
        const _Notice('Controls are enabled only when the matching permission is granted in the VPadConnect desktop app.'),
          ],
        ),
      ),
    );
  }
}

class _ModifierButton extends StatefulWidget {
  const _ModifierButton({
    required this.label,
    required this.keyName,
    required this.onChanged,
  });

  final String label;
  final String keyName;
  final ValueChanged<bool> onChanged;

  @override
  State<_ModifierButton> createState() => _ModifierButtonState();
}

class _ModifierButtonState extends State<_ModifierButton> {
  final Set<int> _pointers = {};
  bool _pressed = false;

  void _down(PointerEvent event) {
    if (!_pointers.add(event.pointer) || _pressed) return;
    setState(() => _pressed = true);
    widget.onChanged(true);
  }

  void _up(PointerEvent event) {
    if (!_pointers.remove(event.pointer) || _pointers.isNotEmpty) return;
    setState(() => _pressed = false);
    widget.onChanged(false);
  }

  @override
  void dispose() {
    if (_pressed) widget.onChanged(false);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Listener(
        behavior: HitTestBehavior.opaque,
        onPointerDown: _down,
        onPointerUp: _up,
        onPointerCancel: _up,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 80),
          constraints: const BoxConstraints(minHeight: 48),
          padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 10),
          decoration: BoxDecoration(
            color: _pressed ? AppTheme.primary.withValues(alpha: .28) : AppTheme.elevated,
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: _pressed ? AppTheme.primary : AppTheme.outline),
          ),
          child: Text(
            widget.label,
            style: TextStyle(
              color: AppTheme.text,
              fontSize: 10,
              fontWeight: FontWeight.w900,
            ),
          ),
        ),
      );
}

class _RemoteCard extends StatelessWidget {
  const _RemoteCard({
    required this.title,
    required this.subtitle,
    required this.child,
    this.enabled = true,
  });

  final String title;
  final String subtitle;
  final Widget child;
  final bool enabled;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(15),
        decoration: BoxDecoration(
          color: AppTheme.surface,
          borderRadius: BorderRadius.circular(AppTheme.cardRadius),
          border: Border.all(color: AppTheme.outline),
        ),
        child: Opacity(
          opacity: enabled ? 1 : .48,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w800)),
              const SizedBox(height: 3),
              Text(subtitle, style: const TextStyle(color: AppTheme.muted, fontSize: 10)),
              const SizedBox(height: 13),
              child,
            ],
          ),
        ),
      );
}

class _ActionButton extends StatelessWidget {
  const _ActionButton(
    this.label,
    this.icon,
    this.disabled,
    this.onPressed, {
    this.danger = false,
  });

  final String label;
  final IconData icon;
  final bool disabled;
  final VoidCallback onPressed;
  final bool danger;

  @override
  Widget build(BuildContext context) => OutlinedButton.icon(
        onPressed: disabled ? null : onPressed,
        icon: Icon(icon, size: 16),
        label: Text(label, style: const TextStyle(fontSize: 10)),
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(48, 48),
          padding: const EdgeInsets.symmetric(horizontal: 12),
          foregroundColor: danger ? AppTheme.danger : AppTheme.text,
          side: BorderSide(color: danger ? AppTheme.danger.withValues(alpha: .45) : AppTheme.outline),
        ),
      );
}

class _Eyebrow extends StatelessWidget {
  const _Eyebrow(this.label);
  final String label;

  @override
  Widget build(BuildContext context) => Text(
        label,
        style: const TextStyle(color: AppTheme.cyan, fontSize: 9, fontWeight: FontWeight.w900, letterSpacing: 1.8),
      );
}

class _Notice extends StatelessWidget {
  const _Notice(this.text, {this.warning = false});
  final String text;
  final bool warning;

  @override
  Widget build(BuildContext context) {
    final color = warning ? AppTheme.warning : AppTheme.primary;
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: color.withValues(alpha: .09),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: color.withValues(alpha: .25)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(warning ? Icons.info_outline_rounded : Icons.shield_outlined, color: color, size: 17),
          const SizedBox(width: 9),
          Expanded(child: Text(text, style: const TextStyle(color: AppTheme.muted, fontSize: 11, height: 1.45))),
        ],
      ),
    );
  }
}
