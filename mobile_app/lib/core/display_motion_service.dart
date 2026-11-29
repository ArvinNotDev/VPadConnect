import 'dart:async';

import 'package:flutter/services.dart';

/// Small Android bridge for the physical display rotation and Android's
/// fused gravity sensor. Sensor subscriptions are created only while a motion
/// feature is active.
class DisplayMotionService {
  DisplayMotionService._();

  static const _methods = MethodChannel('com.arvinnotdev.vpadconnect/motion');
  static const _gravity = EventChannel('com.arvinnotdev.vpadconnect/gravity');

  static Future<int> displayRotationDegrees() async {
    final value = await _methods.invokeMethod<int>('displayRotationDegrees');
    return value ?? 0;
  }

  static Stream<GravitySample> gravityEvents() {
    return _gravity.receiveBroadcastStream().map(GravitySample.fromEvent);
  }
}

class GravitySample {
  const GravitySample({
    required this.x,
    required this.y,
    required this.z,
    required this.rotationDegrees,
    required this.timestamp,
  });

  final double x;
  final double y;
  final double z;
  final int rotationDegrees;
  final Duration timestamp;

  factory GravitySample.fromEvent(Object? value) {
    if (value is! Map<Object?, Object?>) {
      throw const FormatException('Invalid Android gravity sample');
    }
    return GravitySample(
      x: (value['x'] as num).toDouble(),
      y: (value['y'] as num).toDouble(),
      z: (value['z'] as num).toDouble(),
      rotationDegrees: (value['rotation'] as num).toInt(),
      timestamp: Duration(
        microseconds: ((value['timestampNs'] as num).toInt() / 1000).round(),
      ),
    );
  }
}
