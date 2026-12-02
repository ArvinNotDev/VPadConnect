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
    if (!mounted || name == null || name.trim().isEmpty) return;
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
    if (!mounted || name == null || name.trim().isEmpty) return;
    _updateLayout(current.copyWith(name: name.trim()));
  }

  Future<void> _duplicateLayout() async {
    final current = _layout;
    if (current == null) return;
    final name = await _askText('Duplicate layout', '${current.name} Copy');
    if (!mounted || name == null || name.trim().isEmpty) return;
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
        scrollable: true,
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        content: Text('Remove “${layout.name}” from this phone?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            style: FilledButton.styleFrom(
              backgroundColor: AppTheme.danger,
              foregroundColor: AppTheme.background,
            ),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true) return;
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
    var json = '';
    final accepted = await showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Import layout JSON'),
        scrollable: true,
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        content: SizedBox(
          width: 440,
          child: TextFormField(
            onChanged: (value) => json = value,
            minLines: 3,
            maxLines: 8,
            decoration: const InputDecoration(
              labelText: 'Layout JSON',
              hintText: 'Paste a VPadConnect layout JSON object',
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, json),
            child: const Text('Import'),
          ),
        ],
      ),
    );
    if (!mounted || accepted == null) return;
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
    var name = initial;
    return showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(title),
        scrollable: true,
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
        content: TextFormField(
          initialValue: initial,
          autofocus: true,
          maxLength: 48,
          decoration: const InputDecoration(labelText: 'Layout name'),
          textInputAction: TextInputAction.done,
          onChanged: (value) => name = value,
          onFieldSubmitted: (value) => Navigator.pop(dialogContext, value),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, name),
            child: const Text('Save'),
          ),
        ],
      ),
    );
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
    var label = control.label;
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
    var minimumText = '${config['min'] ?? 0}';
    var maximumText = '${config['max'] ?? 255}';
    String? rangeError;
    final saved = await showModalBottomSheet<ControllerControl>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: false,
      constraints: const BoxConstraints(maxWidth: 600),
      backgroundColor: AppTheme.surface,
      builder: (sheetContext) => StatefulBuilder(
        builder: (context, sheetSetState) => Padding(
          padding: EdgeInsets.only(
            bottom: MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: SafeArea(
            top: false,
            child: SingleChildScrollView(
              keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
              padding: const EdgeInsets.fromLTRB(20, 12, 20, 20),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(_controlIcon(control.type), color: AppTheme.primary),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              'CONTROL PROPERTIES',
                              style: AppTheme.eyebrow,
                            ),
                            Text(
                              _controlName(control.type),
                              style: AppTheme.pageTitle.copyWith(fontSize: 22),
                            ),
                          ],
                        ),
                      ),
                      IconButton(
                        tooltip: 'Cancel changes',
                        onPressed: () => Navigator.pop(sheetContext),
                        icon: const Icon(Icons.close_rounded),
                      ),
                    ],
                  ),
                  _propertyHeading('INPUT'),
                  TextFormField(
                    initialValue: control.label,
                    onChanged: (value) => label = value,
                    textInputAction: TextInputAction.done,
                    maxLength: 24,
                    decoration: const InputDecoration(labelText: 'Label'),
                  ),
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    initialValue: action,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Input mapping',
                    ),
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
                  _propertyHeading('APPEARANCE'),
                  _palette(
                    'Background',
                    _colors,
                    background,
                    (value) => sheetSetState(() => background = value),
                  ),
                  const SizedBox(height: 8),
                  _palette(
                    'Label color',
                    ['#FFFFFF', ..._colors.skip(1)],
                    foreground,
                    (value) => sheetSetState(() => foreground = value),
                  ),
                  const SizedBox(height: 12),
                  Text('Opacity ${(opacity * 100).round()}%'),
                  Slider(
                    value: opacity,
                    onChanged: (value) => sheetSetState(() => opacity = value),
                  ),
                  if (control.type != 'button') _propertyHeading('BEHAVIOR'),
                  if (control.type == 'joystick') ...[
                    Text('Deadzone ${(deadzone * 100).round()}%'),
                    Slider(
                      value: deadzone,
                      min: 0,
                      max: .8,
                      onChanged: (value) =>
                          sheetSetState(() => deadzone = value),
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
                    DropdownButtonFormField<String>(
                      initialValue: sliderOrientation,
                      isExpanded: true,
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
                          child: TextFormField(
                            initialValue: minimumText,
                            onChanged: (value) => minimumText = value,
                            keyboardType: TextInputType.number,
                            textInputAction: TextInputAction.next,
                            decoration: const InputDecoration(
                              labelText: 'Minimum',
                            ),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: TextFormField(
                            initialValue: maximumText,
                            onChanged: (value) => maximumText = value,
                            keyboardType: TextInputType.number,
                            textInputAction: TextInputAction.done,
                            decoration: const InputDecoration(
                              labelText: 'Maximum',
                            ),
                          ),
                        ),
                      ],
                    ),
                  ],
                  _propertyHeading('SIZE'),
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
                  if (rangeError != null)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 12),
                      child: Semantics(
                        liveRegion: true,
                        child: Text(
                          rangeError!,
                          style: const TextStyle(color: AppTheme.danger),
                        ),
                      ),
                    ),
                  SizedBox(
                    width: double.infinity,
                    child: FilledButton(
                      onPressed: () {
                        final parsedMinimum = int.tryParse(minimumText);
                        final parsedMaximum = int.tryParse(maximumText);
                        if (control.type == 'slider' &&
                            (parsedMinimum == null ||
                                parsedMaximum == null ||
                                parsedMinimum < 0 ||
                                parsedMaximum > 255 ||
                                parsedMinimum >= parsedMaximum)) {
                          sheetSetState(() {
                            rangeError =
                                'Enter whole numbers satisfying 0 ≤ minimum < maximum ≤ 255.';
                          });
                          return;
                        }
                        final minimum = parsedMinimum ?? 0;
                        final maximum = parsedMaximum ?? 255;
                        Navigator.pop(
                          sheetContext,
                          control.copyWith(
                            label: label.trim().isEmpty
                                ? control.label
                                : label.trim(),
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
      ),
    );
    if (mounted && saved != null) _updateControl(saved);
  }

  Widget _propertyHeading(String title) => Padding(
    padding: const EdgeInsets.only(top: 20, bottom: 10),
    child: Text(title, style: AppTheme.sectionTitle),
  );

  Widget _palette(
    String label,
    List<String> palette,
    String current,
    ValueChanged<String> onChanged,
  ) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(label),
      const SizedBox(height: 4),
      Wrap(
        children: [
          for (final value in <String>{...palette, current.toUpperCase()})
            Semantics(
              selected: current.toUpperCase() == value,
              child: IconButton(
                tooltip: '$label: $value',
                onPressed: () => onChanged(value),
                constraints: const BoxConstraints.tightFor(
                  width: 48,
                  height: 48,
                ),
                icon: Container(
                  width: 28,
                  height: 28,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: _color(value),
                    border: Border.all(color: AppTheme.muted),
                  ),
                  child: current.toUpperCase() == value
                      ? Icon(
                          Icons.check_rounded,
                          size: 17,
                          color: _color(value).computeLuminance() > .4
                              ? AppTheme.background
                              : AppTheme.text,
                        )
                      : null,
                ),
              ),
            ),
        ],
      ),
    ],
  );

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
    final width = (control.width + delta.dx / size.width)
        .clamp(.06, max(.06, 1.0 - control.x))
        .toDouble();
    final height = (control.height + delta.dy / size.height)
        .clamp(.06, max(.06, 1.0 - control.y))
        .toDouble();
    _updateControl(control.copyWith(width: width, height: height));
  }

  @override
  Widget build(BuildContext context) {
    final layout = _desktopPreview ?? _layout;
    final scaler = MediaQuery.textScalerOf(context);
    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        toolbarHeight: max(
          kToolbarHeight,
          12 + scaler.scale(16) * 1.3 + scaler.scale(9) * 1.3,
        ),
        leading: IconButton(
          tooltip: 'Exit layout editor',
          onPressed: widget.onExit,
          icon: const Icon(Icons.arrow_back_rounded),
        ),
        titleSpacing: 0,
        title: layout == null
            ? const Text('Layout editor')
            : _layoutPicker(layout),
        actions: [if (layout != null) _layoutMenu()],
      ),
      body: _loading || layout == null
          ? const Center(child: CircularProgressIndicator())
          : SafeArea(
              top: false,
              child: LayoutBuilder(
                builder: (context, bounds) {
                  final sideBySide =
                      bounds.maxWidth >= 840 ||
                      (bounds.maxWidth >= 500 && bounds.maxHeight < 480);
                  final inset = bounds.maxWidth < 400 ? 12.0 : 16.0;
                  // Stack the tools on narrow devices. Only very short windows
                  // scroll the whole workspace; landscape uses a scrolling rail.
                  final minHeight =
                      350.0 +
                      max(
                            0.0,
                            MediaQuery.textScalerOf(context).scale(14) - 14,
                          ) *
                          6;
                  final height = sideBySide
                      ? bounds.maxHeight
                      : max(bounds.maxHeight, minHeight);
                  final selected = _selectedFor(layout);
                  final tools = _tools(layout, selected, rail: sideBySide);
                  return SingleChildScrollView(
                    physics: height > bounds.maxHeight
                        ? null
                        : const NeverScrollableScrollPhysics(),
                    child: Center(
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 1280),
                        child: SizedBox(
                          height: height,
                          child: Padding(
                            padding: EdgeInsets.fromLTRB(
                              inset,
                              4,
                              inset,
                              inset,
                            ),
                            child: Flex(
                              direction: sideBySide
                                  ? Axis.horizontal
                                  : Axis.vertical,
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                Expanded(child: _workspace(layout)),
                                SizedBox(
                                  width: sideBySide ? 16 : 0,
                                  height: sideBySide ? 0 : 10,
                                ),
                                sideBySide
                                    ? SizedBox(
                                        width: min(
                                          300.0,
                                          bounds.maxWidth * .39,
                                        ),
                                        child: SingleChildScrollView(
                                          primary: false,
                                          child: tools,
                                        ),
                                      )
                                    : tools,
                              ],
                            ),
                          ),
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
    );
  }

  Widget _layoutPicker(ControllerLayout layout) => PopupMenuButton<String>(
    tooltip: 'Choose a saved layout',
    initialValue: _layout?.id,
    position: PopupMenuPosition.under,
    onSelected: _selectLayout,
    itemBuilder: (context) => [
      for (final item in _layouts)
        CheckedPopupMenuItem<String>(
          value: item.id,
          checked: item.id == _layout?.id,
          child: Text(item.name, maxLines: 2, overflow: TextOverflow.ellipsis),
        ),
    ],
    child: ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 48),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Icon(
            Icons.dashboard_customize_rounded,
            color: AppTheme.primary,
            size: 19,
          ),
          const SizedBox(width: 10),
          Flexible(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'LAYOUT EDITOR',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: AppTheme.eyebrow,
                ),
                Text(
                  layout.name,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w800,
                    color: AppTheme.text,
                  ),
                ),
              ],
            ),
          ),
          const Icon(Icons.expand_more_rounded, color: AppTheme.muted),
        ],
      ),
    ),
  );

  Widget _layoutMenu() => PopupMenuButton<String>(
    tooltip: 'Manage layouts',
    position: PopupMenuPosition.under,
    icon: const Icon(Icons.more_vert_rounded),
    onSelected: (value) {
      switch (value) {
        case 'new':
          _newLayout();
        case 'rename':
          _renameLayout();
        case 'duplicate':
          _duplicateLayout();
        case 'delete':
          _deleteLayout();
        case 'export':
          _exportLayout();
        case 'import':
          _importLayout();
      }
    },
    itemBuilder: (context) => [
      _menuItem('new', Icons.add_rounded, 'Create layout'),
      _menuItem('rename', Icons.edit_outlined, 'Rename layout'),
      _menuItem('duplicate', Icons.copy_rounded, 'Duplicate layout'),
      const PopupMenuDivider(),
      _menuItem('import', Icons.file_upload_outlined, 'Import JSON'),
      _menuItem('export', Icons.content_paste_rounded, 'Copy JSON'),
      const PopupMenuDivider(),
      _menuItem(
        'delete',
        Icons.delete_outline_rounded,
        'Delete layout',
        enabled: _layouts.length > 1,
        destructive: true,
      ),
    ],
  );

  PopupMenuItem<String> _menuItem(
    String value,
    IconData icon,
    String label, {
    bool enabled = true,
    bool destructive = false,
  }) => PopupMenuItem<String>(
    value: value,
    enabled: enabled,
    child: Row(
      children: [
        Icon(
          icon,
          size: 20,
          color: !enabled
              ? AppTheme.subtle
              : destructive
              ? AppTheme.danger
              : AppTheme.muted,
        ),
        const SizedBox(width: 12),
        Flexible(
          child: Text(
            label,
            style: destructive && enabled
                ? const TextStyle(color: AppTheme.danger)
                : null,
          ),
        ),
      ],
    ),
  );

  ControllerControl? _selectedFor(ControllerLayout layout) {    if (_playing || _desktopPreview != null) return null;
    for (final control in layout.controls) {
      if (control.id == _selectedControl) return control;
    }
    return null;
  }

  Widget _workspace(ControllerLayout layout) {
    final remote = _desktopPreview != null;
    final status = _playing
        ? 'INPUT ACTIVE'
        : remote
        ? 'DESKTOP PREVIEW'
        : 'EDIT CANVAS';
    final color = _playing
        ? AppTheme.success
        : remote
        ? AppTheme.cyan
        : AppTheme.primary;
    return DecoratedBox(
      decoration: _panelDecoration(AppTheme.navigation),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(10, 8, 10, 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(3, 0, 3, 8),
              child: Row(
                children: [
                  Icon(
                    _playing
                        ? Icons.sports_esports_rounded
                        : remote
                        ? Icons.sync_rounded
                        : Icons.grid_on_rounded,
                    size: 14,
                    color: color,
                  ),
                  const SizedBox(width: 7),
                  Expanded(
                    child: Text(
                      status,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: AppTheme.sectionTitle.copyWith(color: color),
                    ),
                  ),
                  Text(
                    '${layout.controls.length} / 32',
                    maxLines: 1,
                    style: AppTheme.sectionTitle.copyWith(letterSpacing: .4),
                    semanticsLabel: '${layout.controls.length} of 32 controls',
                  ),
                ],
              ),
            ),
            Expanded(child: _buildCanvas(layout)),
          ],
        ),
      ),
    );
  }

  BoxDecoration _panelDecoration(Color color) => BoxDecoration(
    color: color,
    border: Border.all(color: AppTheme.outline),
    borderRadius: BorderRadius.circular(AppTheme.cardRadius),
  );

  Widget _tools(
    ControllerLayout layout,
    ControllerControl? selected, {
    required bool rail,
  }) {
    final actions = _primaryActions(compact: rail);
    final toolbar = Row(
      children: [
        Expanded(child: _orientationMenu(layout, compact: rail)),
        const SizedBox(width: 8),
        Expanded(child: _addMenu(compact: rail)),
      ],
    );
    return DecoratedBox(
      decoration: _panelDecoration(AppTheme.surface),
      child: Padding(
        padding: const EdgeInsets.all(8),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (rail) ...[actions, const SizedBox(height: 8)],
            toolbar,
            const SizedBox(height: 6),
            _inspector(selected),
            if (!rail) ...[const SizedBox(height: 8), actions],
          ],
        ),
      ),
    );
  }

  Widget _orientationMenu(
    ControllerLayout layout, {
    required bool compact,
  }) => PopupMenuButton<String>(
    tooltip:
        'Canvas orientation: ${layout.orientation == 'auto' ? 'Automatic' : layout.orientation}',
    initialValue: layout.orientation,
    position: PopupMenuPosition.under,
    onSelected: (value) => _updateLayout(layout.copyWith(orientation: value)),
    itemBuilder: (context) => [
      _menuItem('auto', Icons.screen_rotation_alt_rounded, 'Automatic'),
      _menuItem(
        'portrait',
        Icons.stay_current_portrait_rounded,
        'Portrait canvas',
      ),
      _menuItem(
        'landscape',
        Icons.stay_current_landscape_rounded,
        'Landscape canvas',
      ),
    ],
    child: _toolFace(
      switch (layout.orientation) {
        'portrait' => Icons.stay_current_portrait_rounded,
        'landscape' => Icons.stay_current_landscape_rounded,
        _ => Icons.screen_rotation_alt_rounded,
      },
      switch (layout.orientation) {
        'portrait' => compact ? 'Tall' : 'Portrait',
        'landscape' => compact ? 'Wide' : 'Landscape',
        _ => compact ? 'Auto' : 'Auto rotate',
      },
    ),
  );

  Widget _addMenu({required bool compact}) {
    final canAdd = (_layout?.controls.length ?? 32) < 32;
    return PopupMenuButton<String>(
      enabled: canAdd,
      tooltip: canAdd ? 'Add a control' : 'Control limit reached (32)',
      position: PopupMenuPosition.under,
      onSelected: _addControl,
      itemBuilder: (context) => [
        for (final type in const ['button', 'joystick', 'touchpad', 'slider'])
          _menuItem(type, _controlIcon(type), _controlName(type)),
      ],
      child: _toolFace(
        Icons.add_rounded,
        compact ? 'Add' : 'Add control',
        enabled: canAdd,
      ),
    );
  }

  Widget _toolFace(IconData icon, String label, {bool enabled = true}) =>
      DecoratedBox(
        decoration: BoxDecoration(
          color: AppTheme.elevated,
          borderRadius: BorderRadius.circular(AppTheme.controlRadius),
          border: Border.all(color: AppTheme.outline),
        ),
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 48),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
            child: DefaultTextStyle.merge(
              style: TextStyle(
                color: enabled ? AppTheme.text : AppTheme.subtle,
                fontSize: 13,
                fontWeight: FontWeight.w700,
              ),
              child: _actionLabel(
                icon,
                label,
                color: enabled ? AppTheme.primary : AppTheme.subtle,
              ),
            ),
          ),
        ),
      );

  Widget _actionLabel(IconData icon, String label, {Color? color}) =>
      LayoutBuilder(
        builder: (context, space) => Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(icon, size: 18, color: color),
            if (space.maxWidth >= 56) ...[
              const SizedBox(width: 6),
              Flexible(
                child: Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ],
          ],
        ),
      );

  Widget _primaryActions({required bool compact}) {
    final secondary = _playing ? 'Edit layout' : 'Save layout';
    final primary = _playing ? 'Stop' : 'Use layout';
    const padding = EdgeInsets.symmetric(horizontal: 8, vertical: 8);
    return Row(
      children: [
        Expanded(
          child: Tooltip(
            message: secondary,
            child: OutlinedButton(
              style: OutlinedButton.styleFrom(padding: padding),
              onPressed: _playing
                  ? () => setState(() => _playing = false)
                  : _saveLayout,
              child: _actionLabel(
                _playing ? Icons.edit_rounded : Icons.save_outlined,
                compact ? (_playing ? 'Edit' : 'Save') : secondary,
              ),
            ),
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Tooltip(
            message: primary,
            child: FilledButton(
              style: FilledButton.styleFrom(
                padding: padding,
                backgroundColor: _playing ? AppTheme.danger : AppTheme.primary,
              ),
              onPressed: () {
                setState(() => _playing = !_playing);
                if (!_playing) _publishPreview();
              },
              child: _actionLabel(
                _playing ? Icons.stop_rounded : Icons.sports_esports_rounded,
                compact && !_playing ? 'Use' : primary,
              ),
            ),
          ),
        ),
      ],
    );
  }

  Widget _inspector(ControllerControl? selected) {
    final remote = _desktopPreview;
    final (icon, heading, detail) = remote != null
        ? (Icons.sync_rounded, 'LIVE DESKTOP PREVIEW', remote.name)
        : _playing
        ? (
            Icons.sports_esports_rounded,
            'CONTROLLER ACTIVE',
            'Touch controls to send input to the PC',
          )
        : selected != null
        ? (
            _controlIcon(selected.type),
            '${_controlName(selected.type).toUpperCase()} SELECTED',
            selected.label.isEmpty
                ? selected.action
                : '${selected.label} · ${selected.action}',
          )
        : (
            Icons.touch_app_rounded,
            'EDIT CONTROLS',
            'Tap to edit · Drag to move',
          );
    return ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 52),
      child: Row(
        children: [
          const SizedBox(width: 6),
          Icon(
            icon,
            size: 18,
            color: selected != null || remote != null
                ? AppTheme.cyan
                : AppTheme.muted,
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  heading,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: AppTheme.sectionTitle,
                ),
                Text(
                  detail,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    color: AppTheme.text,
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ],
            ),
          ),
          if (remote != null)
            TextButton(
              style: TextButton.styleFrom(
                minimumSize: const Size(48, 48),
                padding: const EdgeInsets.symmetric(horizontal: 8),
              ),
              onPressed: () {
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
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 96),
                child: const Text('Save here', textAlign: TextAlign.center),
              ),
            ),
          if (selected != null) ...[
            IconButton(
              onPressed: () => _editControl(selected),
              tooltip: 'Control properties',
              color: AppTheme.primary,
              icon: const Icon(Icons.tune_rounded),
            ),
            IconButton(
              onPressed: _removeSelected,
              tooltip: 'Remove control',
              color: AppTheme.danger,
              icon: const Icon(Icons.delete_outline_rounded),
            ),
          ],
        ],
      ),
    );
  }

  static String _controlName(String type) => switch (type) {
    'joystick' => 'Joystick',
    'touchpad' => 'Touchpad',
    'slider' => 'Slider',
    _ => 'Button',
  };

  static IconData _controlIcon(String type) => switch (type) {
    'joystick' => Icons.control_camera_rounded,
    'touchpad' => Icons.gesture_rounded,
    'slider' => Icons.tune_rounded,
    _ => Icons.radio_button_checked_rounded,
  };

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
        if (width <= 0 || height <= 0) return const SizedBox.shrink();
        final size = Size(width, height);
        final selected = _selectedFor(layout);
        final editing = !_playing && _desktopPreview == null;
        final radius = BorderRadius.circular(AppTheme.controlRadius);
        return Center(
          child: SizedBox.fromSize(
            size: size,
            child: DecoratedBox(
              position: DecorationPosition.foreground,
              decoration: BoxDecoration(
                borderRadius: radius,
                border: Border.all(color: AppTheme.outline),
              ),
              child: ClipRRect(
                borderRadius: radius,
                child: ColoredBox(
                  color: AppTheme.background,
                  child: Stack(
                    fit: StackFit.expand,
                    children: [
                      if (editing)
                        const IgnorePointer(
                          child: CustomPaint(painter: _CanvasGrid()),
                        ),
                      if (editing)
                        GestureDetector(
                          excludeFromSemantics: true,
                          behavior: HitTestBehavior.opaque,
                          onTap: () {
                            if (_selectedControl != null) {
                              setState(() => _selectedControl = null);
                            }
                          },
                        ),
                      if (layout.controls.isEmpty && editing)
                        const IgnorePointer(
                          child: Center(
                            child: Padding(
                              padding: EdgeInsets.all(12),
                              child: Text(
                                'Choose Add control to start',
                                textAlign: TextAlign.center,
                                style: TextStyle(color: AppTheme.muted),
                              ),
                            ),
                          ),
                        ),
                      for (final control in layout.controls)
                        _buildControl(control, size),
                      if (selected != null) _resizeHandle(selected, size),
                    ],
                  ),
                ),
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
      key: ValueKey(control.id),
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
            : editing
            ? (_) => setState(() => _selectedControl = control.id)
            : null,
        onPanUpdate: _playing
            ? (details) => _handlePlayUpdate(control, details, size)
            : editing
            ? (details) => _moveControl(
                _currentControl(control),
                details.delta,
                canvasSize,
              )
            : null,
        onPanEnd: _playing ? (details) => _handlePlayEnd(control) : null,
        onPanCancel: _playing ? () => _handlePlayEnd(control) : null,
        child: Semantics(
          selected: editing ? selected : null,
          label:
              '${_controlName(control.type)}: ${control.label.isEmpty ? control.action : control.label}',
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: _color(
                control.background,
              ).withValues(alpha: control.opacity),
              borderRadius: BorderRadius.circular(
                control.type == 'joystick'
                    ? size.shortestSide / 2
                    : min(14.0, size.shortestSide * .24),
              ),
              border: Border.all(
                color: selected
                    ? AppTheme.cyan
                    : AppTheme.outline.withValues(alpha: .82),
                width: selected ? 2 : 1,
              ),
              boxShadow: selected
                  ? const [BoxShadow(color: Color(0x5054D6D0), spreadRadius: 1)]
                  : null,
            ),
            child: ExcludeSemantics(child: _controlGlyph(control, size)),
          ),
        ),
      ),
    );
  }

  ControllerControl _currentControl(ControllerControl fallback) {
    final layout = _layout;
    if (layout != null) {
      for (final control in layout.controls) {
        if (control.id == fallback.id) return control;
      }
    }
    return fallback;
  }

  Widget _resizeHandle(ControllerControl control, Size canvas) {
    final extent = min(48.0, canvas.shortestSide);
    final badge = min(24.0, extent);
    final overlap = badge / 2;
    final leftEdge = control.x * canvas.width;
    final topEdge = control.y * canvas.height;
    final rightEdge = leftEdge + control.width * canvas.width;
    final bottomEdge = topEdge + control.height * canvas.height;
    var x = rightEdge - overlap;
    var y = bottomEdge - overlap;
    // Park most of the touch target outside the control whenever possible,
    // so even a minimum-size control can still be dragged by its body.
    if (x + extent > canvas.width && y + extent > canvas.height) {
      if (leftEdge >= extent) {
        x = leftEdge - extent;
      } else if (topEdge >= extent) {
        y = topEdge - extent;
      }
    }
    x = x.clamp(0.0, canvas.width - extent).toDouble();
    y = y.clamp(0.0, canvas.height - extent).toDouble();
    return Positioned(
      key: ValueKey('resize:${control.id}'),
      left: x,
      top: y,
      width: extent,
      height: extent,
      child: Semantics(
        label:
            'Resize ${control.label}. Drag to resize, or edit size in properties.',
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onPanUpdate: (details) =>
              _resizeControl(_currentControl(control), details.delta, canvas),
          child: Stack(
            children: [
              Positioned(
                left: (rightEdge - x - overlap)
                    .clamp(0.0, extent - badge)
                    .toDouble(),
                top: (bottomEdge - y - overlap)
                    .clamp(0.0, extent - badge)
                    .toDouble(),
                child: Container(
                  width: badge,
                  height: badge,
                  decoration: BoxDecoration(
                    color: AppTheme.cyan,
                    border: Border.all(color: AppTheme.background),
                    borderRadius: BorderRadius.circular(7),
                  ),
                  alignment: Alignment.center,
                  child: Icon(
                    Icons.open_in_full_rounded,
                    size: badge * .56,
                    color: AppTheme.background,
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
    final ink = _color(control.foreground);
    final caption = Text(
      control.label,
      maxLines: 1,
      style: TextStyle(
        color: ink,
        fontSize: control.type == 'button' ? 14 : 10,
        fontWeight: FontWeight.w800,
      ),
    );
    final margin = min(6.0, size.shortestSide * .12);
    if (control.type == 'slider') {
      final horizontal = control.config['orientation'] == 'horizontal';
      final trackWidth = horizontal
          ? size.width * .6
          : min(8.0, size.width * .23);
      final trackHeight = horizontal
          ? min(8.0, size.height * .25)
          : size.height * .62;
      final value = (_sliderValues[control.id] ?? 0.0)
          .clamp(0.0, 1.0)
          .toDouble();
      return Padding(
        padding: EdgeInsets.all(margin),
        child: Column(
          children: [
            Expanded(
              child: Center(
                child: FittedBox(fit: BoxFit.scaleDown, child: caption),
              ),
            ),
            SizedBox(
              width: trackWidth,
              height: trackHeight,
              child: ClipRRect(
                borderRadius: BorderRadius.circular(5),
                child: ColoredBox(
                  color: ink.withValues(alpha: .24),
                  child: FractionallySizedBox(
                    alignment: horizontal
                        ? Alignment.centerLeft
                        : Alignment.bottomCenter,
                    widthFactor: horizontal ? value : 1.0,
                    heightFactor: horizontal ? 1.0 : value,
                    child: ColoredBox(color: ink),
                  ),
                ),
              ),
            ),
          ],
        ),
      );
    }
    return Padding(
      padding: EdgeInsets.all(margin),
      child: Center(
        child: FittedBox(
          fit: BoxFit.scaleDown,
          child: control.type == 'button'
              ? caption
              : Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(
                      _controlIcon(control.type),
                      size: min(36.0, size.shortestSide * .42),
                      color: ink,
                    ),
                    const SizedBox(height: 3),
                    caption,
                  ],
                ),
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

class _CanvasGrid extends CustomPainter {
  const _CanvasGrid();

  @override
  void paint(Canvas canvas, Size size) {
    final grid = Paint()
      ..color = AppTheme.outline.withValues(alpha: .33)
      ..strokeWidth = 1;
    final center = Paint()
      ..color = AppTheme.primary.withValues(alpha: .19)
      ..strokeWidth = 1;
    for (var index = 1; index < 10; index++) {
      final x = size.width * index / 10;
      final y = size.height * index / 10;
      final line = index == 5 ? center : grid;
      canvas.drawLine(Offset(x, 0), Offset(x, size.height), line);
      canvas.drawLine(Offset(0, y), Offset(size.width, y), line);
    }
  }

  @override
  bool shouldRepaint(covariant _CanvasGrid oldDelegate) => false;
}