import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:material_ui/material_ui.dart';

import '../core/theme/app_theme.dart';
import '../models/controller_layout.dart';
import '../services/remote_input_service.dart';

class ControllerLayoutEditorView extends StatefulWidget {
  const ControllerLayoutEditorView({
    required this.input,
    required this.onExit,
    super.key,
  });
  final RemoteInputService input;
  final VoidCallback onExit;

  @override
  State<ControllerLayoutEditorView> createState() =>
      _ControllerLayoutEditorViewState();
}

class _ControllerLayoutEditorViewState
    extends State<ControllerLayoutEditorView> {
  static const _storageKey = 'vpadconnect.controller_layouts.v1';
  static const _storage = FlutterSecureStorage();
  static const _colors = <String>[
    '#263C59',
    '#365E9D',
    '#326E69',
    '#68528F',
    '#8B4D58',
    '#A16A35',
    '#293648',
  ];

  List<ControllerLayout> _layouts = const [];
  ControllerLayout? _layout;
  ControllerLayout? _desktopPreview;
  String? _selectedControl;
  bool _playing = false;
  bool _loading = true;
  Timer? _saveTimer;
  Timer? _previewTimer;
  Timer? _sliderRebuildTimer;
  final Map<String, double> _sliderValues = {};

  @override
  void initState() {
    super.initState();
    widget.input.layoutPreview.addListener(_receiveDesktopPreview);
    _loadLayouts();
  }

  @override
  void dispose() {
    _saveTimer?.cancel();
    _previewTimer?.cancel();
    _sliderRebuildTimer?.cancel();
    widget.input.layoutPreview.removeListener(_receiveDesktopPreview);
    widget.input.sendProtocolMessage({'type': 'layout_preview_stop'});
    super.dispose();
  }

  String _id() => List<int>.generate(
    16,
    (_) => Random.secure().nextInt(256),
  ).map((value) => value.toRadixString(16).padLeft(2, '0')).join();

  Future<void> _loadLayouts() async {
    List<ControllerLayout> layouts = [];
    try {
      final raw = await _storage.read(key: _storageKey);
      if (raw != null) {
        final decoded = jsonDecode(raw);
        if (decoded is List) {
          layouts = decoded.map(ControllerLayout.fromJson).toList();
        }
      }
    } catch (_) {
      layouts = [];
    }
    if (layouts.isEmpty) layouts = [ControllerLayout.createDefault()];
    if (!mounted) return;
    setState(() {
      _layouts = layouts;
      _layout = layouts.first;
      _loading = false;
    });
    await _persist();
  }

  Future<void> _persist() async {
    await _storage.write(
      key: _storageKey,
      value: jsonEncode(_layouts.map((layout) => layout.toJson()).toList()),
    );
  }

  void _receiveDesktopPreview() {
    final value = widget.input.layoutPreview.value;
    if (value == null) {
      if (mounted && _desktopPreview != null) {
        setState(() => _desktopPreview = null);
      }
      return;
    }
    try {
      final layout = ControllerLayout.fromJson(value);
      if (mounted) setState(() => _desktopPreview = layout);
    } on FormatException {
      // Ignore malformed or unsupported previews without replacing saved work.
    }
  }

  void _publishPreview() {
    final layout = _layout;
    if (layout == null || _playing) return;
    _previewTimer?.cancel();
    _previewTimer = Timer(const Duration(milliseconds: 120), () {
      final current = _layout;
      if (current != null && !_playing) {
        widget.input.sendProtocolMessage({
          'type': 'layout_preview',
          'layout': current.toJson(),
        });
      }
    });
  }

  Future<void> _saveLayout() async {
    final layout = _layout;
    if (layout == null) return;
    _saveTimer?.cancel();
    setState(() {
      _layouts = [
        for (final item in _layouts)
          if (item.id != layout.id) item,
        layout,
      ];
    });
    await _persist();
    widget.input.sendProtocolMessage({
      'type': 'layout_save',
      'layout': layout.toJson(),
    });
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Layout saved and sent to the PC.')),
      );
    }
  }

  void _selectLayout(String id) {
    final match = _layouts.where((layout) => layout.id == id);
    if (match.isEmpty) return;
    setState(() {
      _layout = match.first;
      _selectedControl = null;
      _desktopPreview = null;
    });
    _publishPreview();
  }

  Future<void> _newLayout() async {
    final name = await _askText('New controller layout', 'My Controller');
    if (name == null || name.trim().isEmpty) return;
    final layout = ControllerLayout.createDefault(name: name.trim());
    setState(() {
      _layouts = [..._layouts, layout];
      _layout = layout;
      _selectedControl = null;
    });
    await _persist();
    _publishPreview();
  }

  Future<void> _renameLayout() async {
    final current = _layout;
    if (current == null) return;
    final name = await _askText('Rename controller layout', current.name);
    if (name == null || name.trim().isEmpty) return;
    _updateLayout(current.copyWith(name: name.trim()));
  }

  Future<void> _duplicateLayout() async {
    final current = _layout;
    if (current == null) return;
    final name = await _askText('Duplicate layout', '${current.name} Copy');
    if (name == null || name.trim().isEmpty) return;
    final copied = ControllerLayout.fromJson({
      ...current.toJson(),
      'id': _id(),
      'name': name.trim(),
      'controls': current.controls
          .map((control) => {...control.toJson(), 'id': _id()})
          .toList(),
    });
    setState(() {
      _layouts = [..._layouts, copied];
      _layout = copied;
      _selectedControl = null;
    });
    await _persist();
  }

  Future<void> _deleteLayout() async {
    final layout = _layout;
    if (layout == null || _layouts.length <= 1) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Delete this layout?'),
        content: Text('Remove “${layout.name}” from this phone?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    setState(() {
      _layouts = _layouts.where((item) => item.id != layout.id).toList();
      _layout = _layouts.first;
      _selectedControl = null;
    });
    await _persist();
    _publishPreview();
  }

  Future<void> _exportLayout() async {
    final layout = _layout;
    if (layout == null) return;
    await Clipboard.setData(
      ClipboardData(
        text: const JsonEncoder.withIndent('  ').convert(layout.toJson()),
      ),
    );
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Layout JSON copied to clipboard.')),
      );
    }
  }

  Future<void> _importLayout() async {
    final controller = TextEditingController();
    final accepted = await showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Import layout JSON'),
        content: TextField(
          controller: controller,
          minLines: 5,
          maxLines: 9,
          decoration: const InputDecoration(
            hintText: 'Paste a VPadConnect layout JSON object',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, controller.text),
            child: const Text('Import'),
          ),
        ],
      ),
    );
    controller.dispose();
    if (accepted == null) return;
    try {
      final imported = ControllerLayout.fromJson(jsonDecode(accepted));
      setState(() {
        _layouts = [
          ..._layouts.where((item) => item.id != imported.id),
          imported,
        ];
        _layout = imported;
        _selectedControl = null;
      });
      await _persist();
      _publishPreview();
    } catch (error) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Layout could not be imported: $error')),
        );
      }
    }
  }

  Future<String?> _askText(String title, String initial) async {
    final controller = TextEditingController(text: initial);
    final value = await showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(title),
        content: TextField(
          controller: controller,
          autofocus: true,
          maxLength: 48,
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, controller.text),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    controller.dispose();
    return value;
  }

  void _updateLayout(ControllerLayout layout) {
    setState(() {
      _layout = layout;
      _layouts = [
        for (final item in _layouts)
          if (item.id != layout.id) item,
        layout,
      ];
    });
    _saveTimer?.cancel();
    _saveTimer = Timer(const Duration(milliseconds: 500), _persist);
    _publishPreview();
  }

  void _updateControl(ControllerControl updated) {
    final layout = _layout;
    if (layout == null) return;
    _updateLayout(
      layout.copyWith(
        controls: [
          for (final control in layout.controls)
            if (control.id == updated.id) updated else control,
        ],
      ),
    );
  }

  void _addControl(String type) {
    final layout = _layout;
    if (layout == null || layout.controls.length >= 32) return;
    final (width, height, label, action) = switch (type) {
      'joystick' => (.24, .28, 'STICK', 'left'),
      'touchpad' => (.30, .24, 'TOUCH', 'left'),
      'slider' => (.10, .30, 'L2', 'L2'),
      _ => (.12, .13, 'A', 'A'),
    };
    final control = ControllerControl(
      id: _id(),
      type: type,
      x: .44,
      y: .42,
      width: width,
      height: height,
      label: label,
      action: action,
      background: _colors[0],
      foreground: '#FFFFFF',
      opacity: .88,
      config: type == 'joystick'
          ? const {'deadzone': .12, 'sensitivity': 1.0}
          : type == 'touchpad'
          ? const {'sensitivity': 1.0, 'tap_to_click': true}
          : type == 'slider'
          ? const {'orientation': 'vertical', 'min': 0, 'max': 255}
          : const {},
    );
    _updateLayout(layout.copyWith(controls: [...layout.controls, control]));
    setState(() => _selectedControl = control.id);
  }

  Future<void> _editControl(ControllerControl control) async {
    final labelController = TextEditingController(text: control.label);
    var action = control.action;
    var background = control.background;
    var foreground = control.foreground;
    var opacity = control.opacity;
    var width = control.width;
    var height = control.height;
    final config = Map<String, dynamic>.from(control.config);
    var sensitivity = (config['sensitivity'] as num?)?.toDouble() ?? 1.0;
    var deadzone = (config['deadzone'] as num?)?.toDouble() ?? .12;
    var tapToClick = config['tap_to_click'] != false;
    var sliderOrientation = config['orientation']?.toString() ?? 'vertical';
    final minController = TextEditingController(text: '${config['min'] ?? 0}');
    final maxController = TextEditingController(
      text: '${config['max'] ?? 255}',
    );
    final saved = await showModalBottomSheet<ControllerControl>(
      context: context,
      isScrollControlled: true,
      backgroundColor: AppTheme.surface,
      builder: (sheetContext) => StatefulBuilder(
        builder: (context, sheetSetState) => Padding(
          padding: EdgeInsets.fromLTRB(
            20,
            20,
            20,
            MediaQuery.viewInsetsOf(context).bottom + 24,
          ),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Edit ${control.type}',
                  style: const TextStyle(
                    fontSize: 20,
                    fontWeight: FontWeight.w900,
                  ),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: labelController,
                  maxLength: 24,
                  decoration: const InputDecoration(labelText: 'Label'),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: action,
                  decoration: const InputDecoration(labelText: 'Input mapping'),
                  items: controllerActionsFor(control.type)
                      .map(
                        (item) =>
                            DropdownMenuItem(value: item, child: Text(item)),
                      )
                      .toList(),
                  onChanged: (value) {
                    if (value != null) sheetSetState(() => action = value);
                  },
                ),
                const SizedBox(height: 12),
                const Text('Background color'),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 9,
                  children: _colors
                      .map(
                        (value) => InkWell(
                          onTap: () => sheetSetState(() => background = value),
                          child: Container(
                            width: 32,
                            height: 32,
                            decoration: BoxDecoration(
                              color: _color(value),
                              shape: BoxShape.circle,
                              border: Border.all(
                                color: background == value
                                    ? Colors.white
                                    : Colors.transparent,
                                width: 2,
                              ),
                            ),
                          ),
                        ),
                      )
                      .toList(),
                ),
                const SizedBox(height: 12),
                const Text('Text color'),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 9,
                  children: _colors
                      .map(
                        (value) => InkWell(
                          onTap: () => sheetSetState(
                            () => foreground = value == '#263C59'
                                ? '#FFFFFF'
                                : value,
                          ),
                          child: Container(
                            width: 32,
                            height: 32,
                            decoration: BoxDecoration(
                              color: _color(value),
                              shape: BoxShape.circle,
                              border: Border.all(
                                color:
                                    foreground ==
                                        (value == '#263C59' ? '#FFFFFF' : value)
                                    ? Colors.white
                                    : Colors.transparent,
                                width: 2,
                              ),
                            ),
                          ),
                        ),
                      )
                      .toList(),
                ),
                if (control.type == 'joystick') ...[
                  const SizedBox(height: 12),
                  Text('Deadzone ${(deadzone * 100).round()}%'),
                  Slider(
                    value: deadzone,
                    min: 0,
                    max: .8,
                    onChanged: (value) => sheetSetState(() => deadzone = value),
                  ),
                  Text('Sensitivity ${sensitivity.toStringAsFixed(1)}×'),
                  Slider(
                    value: sensitivity,
                    min: .1,
                    max: 3,
                    onChanged: (value) =>
                        sheetSetState(() => sensitivity = value),
                  ),
                ],
                if (control.type == 'touchpad') ...[
                  const SizedBox(height: 12),
                  Text('Sensitivity ${sensitivity.toStringAsFixed(1)}×'),
                  Slider(
                    value: sensitivity,
                    min: .1,
                    max: 5,
                    onChanged: (value) =>
                        sheetSetState(() => sensitivity = value),
                  ),
                  CheckboxListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Tap to click'),
                    value: tapToClick,
                    onChanged: (value) =>
                        sheetSetState(() => tapToClick = value ?? false),
                  ),
                ],
                if (control.type == 'slider') ...[
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: sliderOrientation,
                    decoration: const InputDecoration(
                      labelText: 'Slider orientation',
                    ),
                    items: const [
                      DropdownMenuItem(
                        value: 'vertical',
                        child: Text('Vertical'),
                      ),
                      DropdownMenuItem(
                        value: 'horizontal',
                        child: Text('Horizontal'),
                      ),
                    ],
                    onChanged: (value) {
                      if (value != null) {
                        sheetSetState(() => sliderOrientation = value);
                      }
                    },
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: minController,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(
                            labelText: 'Minimum',
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: TextField(
                          controller: maxController,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(
                            labelText: 'Maximum',
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
                const SizedBox(height: 12),
                Text('Opacity ${(opacity * 100).round()}%'),
                Slider(
                  value: opacity,
                  onChanged: (value) => sheetSetState(() => opacity = value),
                ),
                Text('Width ${(width * 100).round()}%'),
                Slider(
                  value: width.clamp(.06, 1.0),
                  min: .06,
                  max: 1.0,
                  onChanged: (value) => sheetSetState(() => width = value),
                ),
                Text('Height ${(height * 100).round()}%'),
                Slider(
                  value: height.clamp(.06, 1.0),
                  min: .06,
                  max: 1.0,
                  onChanged: (value) => sheetSetState(() => height = value),
                ),
                const SizedBox(height: 10),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    onPressed: () {
                      final minimum = int.tryParse(minController.text) ?? 0;
                      final maximum = int.tryParse(maxController.text) ?? 255;
                      if (control.type == 'slider' &&
                          (minimum < 0 ||
                              maximum > 255 ||
                              minimum >= maximum)) {
                        ScaffoldMessenger.of(sheetContext).showSnackBar(
                          const SnackBar(
                            content: Text(
                              'Slider values must satisfy 0 ≤ minimum < maximum ≤ 255.',
                            ),
                          ),
                        );
                        return;
                      }
                      Navigator.pop(
                        sheetContext,
                        control.copyWith(
                          label: labelController.text.trim().isEmpty
                              ? control.label
                              : labelController.text.trim(),
                          action: action,
                          background: background,
                          foreground: foreground,
                          opacity: opacity,
                          width: width,
                          height: height,
                          x: control.x.clamp(0.0, 1.0 - width),
                          y: control.y.clamp(0.0, 1.0 - height),
                          config: {
                            ...config,
                            if (control.type == 'joystick')
                              'deadzone': deadzone,
                            if (control.type == 'joystick' ||
                                control.type == 'touchpad')
                              'sensitivity': sensitivity,
                            if (control.type == 'touchpad')
                              'tap_to_click': tapToClick,
                            if (control.type == 'slider') ...{
                              'orientation': sliderOrientation,
                              'min': minimum,
                              'max': maximum,
                            },
                          },
                        ),
                      );
                    },
                    child: const Text('Apply properties'),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
    labelController.dispose();
    minController.dispose();
    maxController.dispose();
    if (saved != null) _updateControl(saved);
  }

  void _removeSelected() {
    final layout = _layout;
    if (layout == null || _selectedControl == null) return;
    _updateLayout(
      layout.copyWith(
        controls: layout.controls
            .where((control) => control.id != _selectedControl)
            .toList(),
      ),
    );
    setState(() => _selectedControl = null);
  }

  void _moveControl(ControllerControl control, Offset delta, Size size) {
    final width = control.width;
    final height = control.height;
    _updateControl(
      control.copyWith(
        x: (control.x + delta.dx / size.width).clamp(0.0, 1.0 - width),
        y: (control.y + delta.dy / size.height).clamp(0.0, 1.0 - height),
      ),
    );
  }

  void _resizeControl(ControllerControl control, Offset delta, Size size) {
    final width = (control.width + delta.dx / size.width).clamp(
      .06,
      1.0 - control.x,
    );
    final height = (control.height + delta.dy / size.height).clamp(
      .06,
      1.0 - control.y,
    );
    _updateControl(control.copyWith(width: width, height: height));
  }

  @override
  Widget build(BuildContext context) {
    final layout = _desktopPreview ?? _layout;
    if (_loading || layout == null) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        backgroundColor: const Color(0xFF080E18),
        leading: IconButton(
          onPressed: widget.onExit,
          icon: const Icon(Icons.arrow_back_rounded),
        ),
        title: PopupMenuButton<String>(
          tooltip: 'Choose a saved controller',
          onSelected: _selectLayout,
          itemBuilder: (context) => _layouts
              .map(
                (item) => PopupMenuItem(value: item.id, child: Text(item.name)),
              )
              .toList(),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Flexible(
                child: Text(
                  layout.name,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ),
              const Icon(Icons.arrow_drop_down_rounded),
            ],
          ),
        ),
        actions: [
          PopupMenuButton<String>(
            tooltip: 'Layout options',
            onSelected: (value) {
              switch (value) {
                case 'new':
                  _newLayout();
                  break;
                case 'rename':
                  _renameLayout();
                  break;
                case 'duplicate':
                  _duplicateLayout();
                  break;
                case 'delete':
                  _deleteLayout();
                  break;
                case 'export':
                  _exportLayout();
                  break;
                case 'import':
                  _importLayout();
                  break;
              }
            },
            itemBuilder: (context) => [
              const PopupMenuItem(
                value: 'new',
                child: Text('Create new layout'),
              ),
              const PopupMenuItem(value: 'rename', child: Text('Rename')),
              const PopupMenuItem(value: 'duplicate', child: Text('Duplicate')),
              PopupMenuItem(
                value: 'delete',
                enabled: _layouts.length > 1,
                child: const Text('Delete'),
              ),
              const PopupMenuDivider(),
              const PopupMenuItem(value: 'import', child: Text('Import JSON')),
              const PopupMenuItem(value: 'export', child: Text('Copy JSON')),
            ],
          ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: Column(
          children: [
            if (_desktopPreview != null)
              Container(
                width: double.infinity,
                margin: const EdgeInsets.fromLTRB(14, 2, 14, 8),
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 9,
                ),
                decoration: BoxDecoration(
                  color: AppTheme.elevated,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Row(
                  children: [
                    const Icon(
                      Icons.sync_rounded,
                      size: 17,
                      color: Color(0xFF55D5C6),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Live desktop preview · ${_desktopPreview!.name}',
                        style: const TextStyle(
                          fontSize: 11,
                          color: AppTheme.muted,
                        ),
                      ),
                    ),
                    TextButton(
                      onPressed: () {
                        final remote = _desktopPreview!;
                        setState(() {
                          _layout = remote;
                          _layouts = [
                            ..._layouts.where((item) => item.id != remote.id),
                            remote,
                          ];
                          _desktopPreview = null;
                        });
                        _persist();
                      },
                      child: const Text('Save here'),
                    ),
                  ],
                ),
              ),
            Padding(
              padding: const EdgeInsets.fromLTRB(14, 3, 14, 9),
              child: Row(
                children: [
                  const Icon(
                    Icons.touch_app_rounded,
                    size: 17,
                    color: Color(0xFF8FB1FF),
                  ),
                  const SizedBox(width: 7),
                  Expanded(
                    child: Text(
                      _playing
                          ? 'Using this layout · controls send input to the PC'
                          : 'Drag controls to move · tap a control to edit its properties',
                      style: const TextStyle(
                        color: Color(0xFF9AADC5),
                        fontSize: 10,
                      ),
                    ),
                  ),
                  PopupMenuButton<String>(
                    tooltip: 'Canvas orientation',
                    initialValue: layout.orientation,
                    onSelected: (value) =>
                        _updateLayout(layout.copyWith(orientation: value)),
                    itemBuilder: (context) => const [
                      PopupMenuItem(value: 'auto', child: Text('Automatic')),
                      PopupMenuItem(
                        value: 'portrait',
                        child: Text('Portrait canvas'),
                      ),
                      PopupMenuItem(
                        value: 'landscape',
                        child: Text('Landscape canvas'),
                      ),
                    ],
                    icon: const Icon(
                      Icons.screen_rotation_alt_rounded,
                      size: 20,
                    ),
                  ),
                  PopupMenuButton<String>(
                    tooltip: 'Add a control',
                    onSelected: _addControl,
                    itemBuilder: (context) => const [
                      PopupMenuItem(value: 'button', child: Text('Add button')),
                      PopupMenuItem(
                        value: 'joystick',
                        child: Text('Add joystick'),
                      ),
                      PopupMenuItem(
                        value: 'touchpad',
                        child: Text('Add touchpad'),
                      ),
                      PopupMenuItem(value: 'slider', child: Text('Add slider')),
                    ],
                    icon: const Icon(Icons.add_circle_outline_rounded),
                  ),
                ],
              ),
            ),
            Expanded(child: _buildCanvas(layout)),
            if (!_playing && _selectedControl != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(14, 4, 14, 8),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        'Selected control',
                        style: TextStyle(
                          color: AppTheme.muted,
                          fontSize: 11,
                        ),
                      ),
                    ),
                    TextButton.icon(
                      onPressed: () {
                        final selected = layout.controls.where(
                          (item) => item.id == _selectedControl,
                        );
                        if (selected.isNotEmpty) _editControl(selected.first);
                      },
                      icon: const Icon(Icons.tune_rounded, size: 17),
                      label: const Text('Properties'),
                    ),
                    IconButton(
                      onPressed: _removeSelected,
                      tooltip: 'Remove control',
                      icon: const Icon(
                        Icons.delete_outline_rounded,
                        color: Color(0xFFFF929C),
                      ),
                    ),
                  ],
                ),
              ),
            Padding(
              padding: const EdgeInsets.fromLTRB(14, 8, 14, 12),
              child: Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: _playing
                          ? () => setState(() => _playing = false)
                          : _saveLayout,
                      icon: Icon(
                        _playing ? Icons.edit_rounded : Icons.save_rounded,
                      ),
                      label: Text(_playing ? 'Edit layout' : 'Save layout'),
                      style: OutlinedButton.styleFrom(
                        minimumSize: const Size.fromHeight(48),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: FilledButton.icon(
                      onPressed: () {
                        setState(() => _playing = !_playing);
                        if (!_playing) _publishPreview();
                      },
                      icon: Icon(
                        _playing
                            ? Icons.stop_rounded
                            : Icons.sports_esports_rounded,
                      ),
                      label: Text(_playing ? 'Stop' : 'Use layout'),
                      style: FilledButton.styleFrom(
                        minimumSize: const Size.fromHeight(48),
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

  Widget _buildCanvas(ControllerLayout layout) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final orientation = layout.orientation == 'auto'
            ? MediaQuery.orientationOf(context)
            : layout.orientation == 'landscape'
            ? Orientation.landscape
            : Orientation.portrait;
        final ratio = orientation == Orientation.portrait ? 9 / 16 : 16 / 9;
        var width = constraints.maxWidth;
        var height = width / ratio;
        if (height > constraints.maxHeight) {
          height = constraints.maxHeight;
          width = height * ratio;
        }
        final size = Size(width, height);
        final shownLayout = _desktopPreview ?? layout;
        return Center(
          child: SizedBox.fromSize(
            size: size,
            child: Container(
              decoration: BoxDecoration(
                color: AppTheme.navigation,
                borderRadius: BorderRadius.circular(AppTheme.cardRadius),
                border: Border.all(color: AppTheme.outline),
              ),
              clipBehavior: Clip.hardEdge,
              child: Stack(
                children: [
                  for (final control in shownLayout.controls)
                    _buildControl(control, size),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildControl(ControllerControl control, Size canvasSize) {
    final editing = !_playing && _desktopPreview == null;
    final selected = _selectedControl == control.id && editing;
    final size = Size(
      control.width * canvasSize.width,
      control.height * canvasSize.height,
    );
    return Positioned(
      left: control.x * canvasSize.width,
      top: control.y * canvasSize.height,
      width: size.width,
      height: size.height,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: editing
            ? () {
                setState(() => _selectedControl = control.id);
                _editControl(control);
              }
            : _playing &&
                  control.type == 'touchpad' &&
                  control.config['tap_to_click'] != false
            ? () => _sendTouchClick(control.action)
            : null,
        onTapDown: _playing
            ? (details) => _handleTapDown(control, details.localPosition, size)
            : null,
        onTapUp: _playing ? (details) => _handlePlayEnd(control) : null,
        onTapCancel: _playing ? () => _handlePlayEnd(control) : null,
        onPanStart: _playing
            ? (details) => _handlePlayStart(control, details, size)
            : null,
        onPanUpdate: _playing
            ? (details) => _handlePlayUpdate(control, details, size)
            : editing
            ? (details) => _moveControl(control, details.delta, canvasSize)
            : null,
        onPanEnd: _playing ? (details) => _handlePlayEnd(control) : null,
        onPanCancel: _playing ? () => _handlePlayEnd(control) : null,
        child: Container(
          decoration: BoxDecoration(
            color: _color(
              control.background,
            ).withValues(alpha: control.opacity),
            borderRadius: BorderRadius.circular(
              control.type == 'joystick' ? size.shortestSide : 15,
            ),
            border: Border.all(
              color: selected
                  ? AppTheme.cyan
                  : AppTheme.outline.withValues(alpha: .55),
              width: selected ? 2 : 1,
            ),
          ),
          child: Stack(
            children: [
              Center(child: _controlGlyph(control, size)),
              if (editing && selected)
                Positioned(
                  right: 0,
                  bottom: 0,
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onPanUpdate: (details) =>
                        _resizeControl(control, details.delta, canvasSize),
                    child: Container(
                      width: 24,
                      height: 24,
                      alignment: Alignment.center,
                      decoration: const BoxDecoration(
                        color: AppTheme.cyan,
                        borderRadius: BorderRadius.only(
                          topLeft: Radius.circular(12),
                        ),
                      ),
                      child: const Icon(
                        Icons.open_in_full_rounded,
                        size: 12,
                        color: AppTheme.background,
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

  Widget _controlGlyph(ControllerControl control, Size size) {
    if (control.type == 'joystick') {
      return Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(
            Icons.control_camera_rounded,
            color: _color(control.foreground).withValues(alpha: .9),
            size: min(size.width, size.height) * .38,
          ),
          Text(
            control.label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(
              color: _color(control.foreground),
              fontSize: 8,
              fontWeight: FontWeight.w800,
            ),
          ),
        ],
      );
    }
    if (control.type == 'touchpad') {
      return Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(
            Icons.gesture_rounded,
            color: _color(control.foreground),
            size: min(size.width, size.height) * .27,
          ),
          Text(
            control.label,
            style: TextStyle(
              color: _color(control.foreground),
              fontSize: 9,
              fontWeight: FontWeight.w800,
            ),
          ),
        ],
      );
    }
    if (control.type == 'slider') {
      return RotatedBox(
        quarterTurns: control.config['orientation'] == 'horizontal' ? 1 : 0,
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Text(
              control.label,
              style: TextStyle(
                color: _color(control.foreground),
                fontSize: 8,
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 5),
            Container(
              width: 5,
              height: size.height * .48,
              clipBehavior: Clip.hardEdge,
              decoration: BoxDecoration(
                color: _color(control.foreground).withValues(alpha: .24),
                borderRadius: BorderRadius.circular(5),
              ),
              child: Align(
                alignment: Alignment.bottomCenter,
                child: FractionallySizedBox(
                  heightFactor: (_sliderValues[control.id] ?? 0).clamp(
                    0.0,
                    1.0,
                  ),
                  child: Container(color: _color(control.foreground)),
                ),
              ),
            ),
          ],
        ),
      );
    }
    return Center(
      child: Text(
        control.label,
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: TextStyle(
          color: _color(control.foreground),
          fontSize: 12,
          fontWeight: FontWeight.w900,
        ),
      ),
    );
  }

  void _handlePlayStart(
    ControllerControl control,
    DragStartDetails details,
    Size size,
  ) {
    if (control.type == 'joystick') {
      _handleStick(control, details.localPosition, size);
    } else if (control.type == 'slider') {
      _handleSlider(control, details.localPosition, size);
    }
  }

  void _handleTapDown(ControllerControl control, Offset local, Size size) {
    if (control.type == 'button') {
      widget.input.setButton(control.action, true);
    } else if (control.type == 'slider') {
      _handleSlider(control, local, size);
    }
  }

  Future<void> _sendTouchClick(String button) async {
    widget.input.setMouseButton(button, true);
    await Future<void>.delayed(const Duration(milliseconds: 65));
    widget.input.setMouseButton(button, false);
  }

  void _handlePlayUpdate(
    ControllerControl control,
    DragUpdateDetails details,
    Size size,
  ) {
    if (control.type == 'joystick') {
      _handleStick(control, details.localPosition, size);
    } else if (control.type == 'touchpad') {
      final sensitivity =
          (control.config['sensitivity'] as num?)?.toDouble() ?? 1.0;
      widget.input.moveMouse(
        details.delta.dx * sensitivity,
        details.delta.dy * sensitivity,
      );
    } else if (control.type == 'slider') {
      _handleSlider(control, details.localPosition, size);
    }
  }

  void _handlePlayEnd(ControllerControl control) {
    if (control.type == 'button') {
      widget.input.setButton(control.action, false);
    }
    if (control.type == 'joystick') {
      widget.input.setStick(control.action, 0, 0);
    }
    if (control.type == 'slider') {
      final minimum = (control.config['min'] as num?)?.toDouble() ?? 0;
      widget.input.setAnalog(control.action, minimum, immediate: true);
      _sliderValues[control.id] = 0;
      _queueSliderRebuild();
    }
  }

  void _handleStick(ControllerControl control, Offset local, Size size) {
    final center = Offset(size.width / 2, size.height / 2);
    var x = ((local.dx - center.dx) / center.dx).clamp(-1.0, 1.0);
    var y = -((local.dy - center.dy) / center.dy).clamp(-1.0, 1.0);
    final deadzone = ((control.config['deadzone'] as num?)?.toDouble() ?? .12)
        .clamp(0.0, .8);
    if (x.abs() < deadzone) x = 0;
    if (y.abs() < deadzone) y = 0;
    final sensitivity =
        ((control.config['sensitivity'] as num?)?.toDouble() ?? 1).clamp(
          .1,
          3.0,
        );
    widget.input.setStick(
      control.action,
      (x * sensitivity).clamp(-1.0, 1.0),
      (y * sensitivity).clamp(-1.0, 1.0),
    );
  }

  void _handleSlider(ControllerControl control, Offset local, Size size) {
    final horizontal = control.config['orientation'] == 'horizontal';
    final extent = horizontal ? size.width : size.height;
    final position = horizontal ? local.dx : size.height - local.dy;
    final minimum = (control.config['min'] as num?)?.toDouble() ?? 0;
    final maximum = (control.config['max'] as num?)?.toDouble() ?? 255;
    final value =
        minimum + (position / extent).clamp(0.0, 1.0) * (maximum - minimum);
    _sliderValues[control.id] = ((value - minimum) / (maximum - minimum)).clamp(
      0.0,
      1.0,
    );
    _queueSliderRebuild();
    widget.input.setAnalog(control.action, value, immediate: true);
  }

  void _queueSliderRebuild() {
    if (_sliderRebuildTimer?.isActive ?? false) return;
    _sliderRebuildTimer = Timer(const Duration(milliseconds: 50), () {
      if (mounted) setState(() {});
    });
  }

  static Color _color(String hex) {
    final value =
        int.tryParse(hex.replaceFirst('#', ''), radix: 16) ?? 0x263C59;
    return Color(0xFF000000 | value);
  }
}
