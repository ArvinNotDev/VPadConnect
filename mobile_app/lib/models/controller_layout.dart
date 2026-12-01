import 'dart:math';

const controllerActions = <String>[
  'A',
  'B',
  'X',
  'Y',
  'LB',
  'RB',
  'BACK',
  'START',
  'GUIDE',
  'L3',
  'R3',
  'DPAD_UP',
  'DPAD_DOWN',
  'DPAD_LEFT',
  'DPAD_RIGHT',
  'left',
  'right',
  'L2',
  'R2',
];

List<String> controllerActionsFor(String type) => switch (type) {
  'button' =>
    controllerActions
        .where((value) => !{'left', 'right', 'L2', 'R2'}.contains(value))
        .toList(),
  'joystick' || 'touchpad' => const ['left', 'right'],
  'slider' => const ['L2', 'R2'],
  _ => const [],
};

String _newId() => List<int>.generate(
  16,
  (_) => Random.secure().nextInt(256),
).map((value) => value.toRadixString(16).padLeft(2, '0')).join();

class ControllerControl {
  const ControllerControl({
    required this.id,
    required this.type,
    required this.x,
    required this.y,
    required this.width,
    required this.height,
    required this.label,
    required this.action,
    required this.background,
    required this.foreground,
    required this.opacity,
    this.config = const {},
  });

  final String id;
  final String type;
  final double x;
  final double y;
  final double width;
  final double height;
  final String label;
  final String action;
  final String background;
  final String foreground;
  final double opacity;
  final Map<String, dynamic> config;

  ControllerControl copyWith({
    String? type,
    double? x,
    double? y,
    double? width,
    double? height,
    String? label,
    String? action,
    String? background,
    String? foreground,
    double? opacity,
    Map<String, dynamic>? config,
  }) => ControllerControl(
    id: id,
    type: type ?? this.type,
    x: x ?? this.x,
    y: y ?? this.y,
    width: width ?? this.width,
    height: height ?? this.height,
    label: label ?? this.label,
    action: action ?? this.action,
    background: background ?? this.background,
    foreground: foreground ?? this.foreground,
    opacity: opacity ?? this.opacity,
    config: config ?? this.config,
  );

  Map<String, Object?> toJson() => {
    'id': id,
    'type': type,
    'x': x,
    'y': y,
    'width': width,
    'height': height,
    'label': label,
    'action': action,
    'visual': {
      'background': background,
      'foreground': foreground,
      'opacity': opacity,
    },
    'config': config,
  };

  factory ControllerControl.fromJson(Object? value) {
    if (value is! Map<String, dynamic>) {
      throw const FormatException('A control must be an object.');
    }
    if (value.keys.toSet().difference({
      'id',
      'type',
      'x',
      'y',
      'width',
      'height',
      'label',
      'action',
      'visual',
      'config',
    }).isNotEmpty) {
      throw const FormatException(
        'A control has unsupported fields; importing it would discard data.',
      );
    }
    final type = value['type'];
    final id = value['id'];
    final x = value['x'];
    final y = value['y'];
    final width = value['width'];
    final height = value['height'];
    final label = value['label'];
    final action = value['action'];
    final visual = value['visual'];
    final config = value['config'];
    if (id is! String ||
        !RegExp(r'^[A-Za-z0-9_-]{1,64}$').hasMatch(id) ||
        type is! String ||
        !const {'button', 'joystick', 'touchpad', 'slider'}.contains(type) ||
        x is! num ||
        y is! num ||
        width is! num ||
        height is! num ||
        label is! String ||
        label.length > 24 ||
        action is! String ||
        visual is! Map<String, dynamic> ||
        config is! Map<String, dynamic>) {
      throw const FormatException('A controller control has invalid fields.');
    }
    if (!controllerActionsFor(type).contains(action)) {
      throw const FormatException(
        'The input mapping does not match this control type.',
      );
    }
    final background = visual['background'];
    final foreground = visual['foreground'];
    final opacity = visual['opacity'];
    if (visual.keys.toSet().difference({
      'background',
      'foreground',
      'opacity',
    }).isNotEmpty) {
      throw const FormatException(
        'Control visuals have unsupported fields; importing them would discard data.',
      );
    }
    if (background is! String ||
        !RegExp(r'^#[0-9a-fA-F]{6}$').hasMatch(background) ||
        foreground is! String ||
        !RegExp(r'^#[0-9a-fA-F]{6}$').hasMatch(foreground) ||
        opacity is! num ||
        opacity < 0 ||
        opacity > 1) {
      throw const FormatException('A control has invalid visual settings.');
    }
    final nx = x.toDouble();
    final ny = y.toDouble();
    final nw = width.toDouble();
    final nh = height.toDouble();
    if (nx < 0 ||
        ny < 0 ||
        nw < .06 ||
        nh < .06 ||
        nw > 1 ||
        nh > 1 ||
        nx + nw > 1.00001 ||
        ny + nh > 1.00001) {
      throw const FormatException(
        'A control is outside the normalized canvas.',
      );
    }
    if (type == 'joystick') {
      if (config.keys.toSet().difference({
            'deadzone',
            'sensitivity',
          }).isNotEmpty ||
          !_boundedNumber(config['deadzone'] ?? .12, 0, .8) ||
          !_boundedNumber(config['sensitivity'] ?? 1.0, .1, 3.0)) {
        throw const FormatException(
          'Joystick sensitivity settings are invalid.',
        );
      }
    } else if (type == 'touchpad') {
      if (config.keys.toSet().difference({
            'sensitivity',
            'tap_to_click',
          }).isNotEmpty ||
          !_boundedNumber(config['sensitivity'] ?? 1.0, .1, 5.0) ||
          (config['tap_to_click'] != null && config['tap_to_click'] is! bool)) {
        throw const FormatException('Touchpad sensitivity is invalid.');
      }
    } else if (type == 'slider') {
      final orientation = config['orientation'] ?? 'vertical';
      final minimum = config['min'] ?? 0;
      final maximum = config['max'] ?? 255;
      if (config.keys.toSet().difference({
            'orientation',
            'min',
            'max',
          }).isNotEmpty ||
          orientation is! String ||
          !const {'vertical', 'horizontal'}.contains(orientation) ||
          minimum is! int ||
          maximum is! int ||
          minimum < 0 ||
          maximum > 255 ||
          minimum >= maximum) {
        throw const FormatException('Slider range or orientation is invalid.');
      }
    } else if (config.isNotEmpty) {
      throw const FormatException('Button configuration must be empty.');
    }
    return ControllerControl(
      id: id,
      type: type,
      x: nx,
      y: ny,
      width: nw,
      height: nh,
      label: label,
      action: action,
      background: background,
      foreground: foreground,
      opacity: opacity.toDouble(),
      config: Map<String, dynamic>.from(config),
    );
  }

  static bool _boundedNumber(Object? value, double min, double max) =>
      value is num && value >= min && value <= max;
}

class ControllerLayout {
  const ControllerLayout({
    required this.id,
    required this.name,
    required this.orientation,
    required this.controls,
    this.schemaVersion = 1,
  });

  final String id;
  final String name;
  final String orientation;
  final List<ControllerControl> controls;
  final int schemaVersion;

  ControllerLayout copyWith({
    String? name,
    String? orientation,
    List<ControllerControl>? controls,
  }) => ControllerLayout(
    id: id,
    name: name ?? this.name,
    orientation: orientation ?? this.orientation,
    controls: controls ?? this.controls,
    schemaVersion: schemaVersion,
  );

  Map<String, Object?> toJson() => {
    'schema_version': schemaVersion,
    'id': id,
    'name': name,
    'orientation': orientation,
    'canvas': {'width': 1.0, 'height': 1.0},
    'controls': controls.map((control) => control.toJson()).toList(),
  };

  factory ControllerLayout.fromJson(Object? value) {
    if (value is! Map<String, dynamic> ||
        value['schema_version'] != 1 ||
        value['id'] is! String ||
        !RegExp(r'^[A-Za-z0-9_-]{1,64}$').hasMatch(value['id'] as String) ||
        value['name'] is! String ||
        (value['name'] as String).trim().isEmpty ||
        (value['name'] as String).length > 48 ||
        !const {
          'auto',
          'portrait',
          'landscape',
        }.contains(value['orientation']) ||
        value['controls'] is! List ||
        (value['controls'] as List).length > 32) {
      throw const FormatException(
        'This controller layout is invalid or uses an unsupported version.',
      );
    }
    if (value.keys.toSet().difference({
      'schema_version',
      'id',
      'name',
      'orientation',
      'canvas',
      'controls',
    }).isNotEmpty) {
      throw const FormatException(
        'This layout has unsupported fields; importing it would discard data.',
      );
    }
    final canvas = value['canvas'] ?? const {'width': 1.0, 'height': 1.0};
    if (canvas is! Map<String, dynamic> ||
        canvas.keys.toSet().difference({'width', 'height'}).isNotEmpty ||
        !_isUnitCanvasValue(canvas['width']) ||
        !_isUnitCanvasValue(canvas['height'])) {
      throw const FormatException(
        'Only the normalized 1 × 1 layout canvas is supported; importing this file would change its coordinates.',
      );
    }
    final controls = (value['controls'] as List)
        .map(ControllerControl.fromJson)
        .toList();
    if (controls.map((control) => control.id).toSet().length !=
        controls.length) {
      throw const FormatException(
        'Control IDs must be unique within a layout.',
      );
    }
    return ControllerLayout(
      id: value['id'] as String,
      name: (value['name'] as String).trim(),
      orientation: value['orientation'] as String,
      controls: controls,
    );
  }

  static ControllerLayout createDefault({String name = 'My Controller'}) =>
      ControllerLayout(
        id: _newId(),
        name: name,
        orientation: 'auto',
        controls: [
          ControllerControl(
            id: _newId(),
            type: 'joystick',
            x: .07,
            y: .60,
            width: .25,
            height: .32,
            label: 'LEFT STICK',
            action: 'left',
            background: '#263C59',
            foreground: '#EAF1FF',
            opacity: .78,
            config: const {'deadzone': .12, 'sensitivity': 1.0},
          ),
          ControllerControl(
            id: _newId(),
            type: 'joystick',
            x: .68,
            y: .60,
            width: .25,
            height: .32,
            label: 'RIGHT STICK',
            action: 'right',
            background: '#263C59',
            foreground: '#EAF1FF',
            opacity: .78,
            config: const {'deadzone': .12, 'sensitivity': 1.0},
          ),
          ControllerControl(
            id: _newId(),
            type: 'button',
            x: .75,
            y: .26,
            width: .12,
            height: .13,
            label: 'A',
            action: 'A',
            background: '#263C59',
            foreground: '#FFFFFF',
            opacity: .88,
          ),
          ControllerControl(
            id: _newId(),
            type: 'button',
            x: .62,
            y: .13,
            width: .12,
            height: .13,
            label: 'X',
            action: 'X',
            background: '#263C59',
            foreground: '#FFFFFF',
            opacity: .88,
          ),
          ControllerControl(
            id: _newId(),
            type: 'button',
            x: .88,
            y: .13,
            width: .12,
            height: .13,
            label: 'B',
            action: 'B',
            background: '#263C59',
            foreground: '#FFFFFF',
            opacity: .88,
          ),
          ControllerControl(
            id: _newId(),
            type: 'button',
            x: .75,
            y: .00,
            width: .12,
            height: .13,
            label: 'Y',
            action: 'Y',
            background: '#263C59',
            foreground: '#FFFFFF',
            opacity: .88,
          ),
        ],
      );

  static bool _isUnitCanvasValue(Object? value) =>
      value is num && value.isFinite && (value.toDouble() - 1).abs() <= 1e-6;
}
