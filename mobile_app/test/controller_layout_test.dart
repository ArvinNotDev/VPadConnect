import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:vpadconnect_mobile/models/controller_layout.dart';

void main() {
  test('shared layout JSON round trips with normalized control positions', () {
    final original = ControllerLayout.createDefault(name: 'Custom layout');
    final decoded = ControllerLayout.fromJson(
      jsonDecode(jsonEncode(original.toJson())),
    );

    expect(decoded.schemaVersion, 1);
    expect(decoded.id, original.id);
    expect(decoded.name, 'Custom layout');
    expect(decoded.controls.length, original.controls.length);
    for (final control in decoded.controls) {
      expect(control.x, greaterThanOrEqualTo(0));
      expect(control.y, greaterThanOrEqualTo(0));
      expect(control.x + control.width, lessThanOrEqualTo(1.00001));
      expect(control.y + control.height, lessThanOrEqualTo(1.00001));
    }
  });

  test('unsupported schema and mismatched input mappings are rejected', () {
    final original = ControllerLayout.createDefault();
    expect(
      () => ControllerLayout.fromJson({
        ...original.toJson(),
        'schema_version': 2,
      }),
      throwsFormatException,
    );
    final controls = original.toJson()['controls'] as List;
    final first = Map<String, dynamic>.from(controls.first as Map);
    first['action'] = 'A';
    expect(() => ControllerControl.fromJson(first), throwsFormatException);
  });
}
