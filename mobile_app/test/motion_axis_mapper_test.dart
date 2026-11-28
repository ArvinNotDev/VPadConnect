import 'dart:math' as math;

import 'package:flutter_test/flutter_test.dart';

import 'package:vpadconnect_mobile/core/motion_axis_mapper.dart';

void main() {
  group('Air Mouse axis mapping', () {
    const radiansPerSecond = 1.0;
    const degreesPerSecond = 180.0 / math.pi;

    test('uses Android Y and Z for logical horizontal and vertical axes', () {
      final rates = MotionAxisMapper.airMouseFromAndroidGyroscope(
        x: 99,
        y: radiansPerSecond,
        z: radiansPerSecond * 2,
        rotation: DisplayQuarterTurn.rotation0,
      );

      expect(rates.horizontal, closeTo(-degreesPerSecond, 0.0001));
      expect(rates.vertical, closeTo(-degreesPerSecond * 2, 0.0001));
    });

    test('remaps logical pointer axes for every display quarter turn', () {
      const x = 0.0;
      const y = 1.0;
      const z = 2.0;
      final expected = <DisplayQuarterTurn, MotionRates>{
        DisplayQuarterTurn.rotation0:
            const MotionRates(-degreesPerSecond, -degreesPerSecond * 2),
        DisplayQuarterTurn.rotation90:
            const MotionRates(-degreesPerSecond * 2, degreesPerSecond),
        DisplayQuarterTurn.rotation180:
            const MotionRates(degreesPerSecond, degreesPerSecond * 2),
        DisplayQuarterTurn.rotation270:
            const MotionRates(degreesPerSecond * 2, -degreesPerSecond),
      };

      for (final entry in expected.entries) {
        final actual = MotionAxisMapper.airMouseFromAndroidGyroscope(
          x: x,
          y: y,
          z: z,
          rotation: entry.key,
        );
        expect(actual.horizontal, closeTo(entry.value.horizontal, 0.0001));
        expect(actual.vertical, closeTo(entry.value.vertical, 0.0001));
      }
    });
  });

  group('Driving axis mapping', () {
    test('keeps screen-horizontal gravity aligned after quarter turns', () {
      final values = [
        MotionAxisMapper.drivingTiltAngleFromGravity(
          x: 1, y: 0, z: 9, rotation: DisplayQuarterTurn.rotation0),
        MotionAxisMapper.drivingTiltAngleFromGravity(
          x: 0, y: 1, z: 9, rotation: DisplayQuarterTurn.rotation90),
        MotionAxisMapper.drivingTiltAngleFromGravity(
          x: -1, y: 0, z: 9, rotation: DisplayQuarterTurn.rotation180),
        MotionAxisMapper.drivingTiltAngleFromGravity(
          x: 0, y: -1, z: 9, rotation: DisplayQuarterTurn.rotation270),
      ];

      for (final value in values) {
        expect(value, greaterThan(0));
      }
    });

    test('returns neutral inside the dead zone and reverses the old steering sign', () {
      expect(
        MotionAxisMapper.steeringValue(
          angle: 0.01,
          neutralAngle: 0,
          sensitivity: 1,
        ),
        0,
      );
      expect(
        MotionAxisMapper.steeringValue(
          angle: 0.2,
          neutralAngle: 0,
          sensitivity: 1,
        ),
        lessThan(0),
      );
      expect(
        MotionAxisMapper.steeringValue(
          angle: -0.2,
          neutralAngle: 0,
          sensitivity: 1,
        ),
        greaterThan(0),
      );
    });
  });

  test('Air Mouse processor preserves fractional movement between samples', () {
    final processor = AirMouseMotionProcessor(sensitivity: 2);
    var totalX = 0;
    for (var index = 0; index < 10; index++) {
      totalX += processor
          .update(const MotionRates(3, 0), 0.01)
          .dx;
    }
    expect(totalX, 6);
  });

  test('calibration removes a stationary sensor bias', () {
    final processor = AirMouseMotionProcessor(sensitivity: 2);
    processor.calibrate(const [
      MotionRates(4, -2),
      MotionRates(4.1, -2.1),
      MotionRates(3.9, -1.9),
    ]);

    final result = processor.update(const MotionRates(4, -2), 0.02);
    expect(result.dx, 0);
    expect(result.dy, 0);
  });
}
