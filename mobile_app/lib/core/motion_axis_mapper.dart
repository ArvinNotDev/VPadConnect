import 'dart:math' as math;

/// A display rotation relative to the device's natural orientation.
enum DisplayQuarterTurn {
  rotation0(0),
  rotation90(90),
  rotation180(180),
  rotation270(270);

  const DisplayQuarterTurn(this.degrees);

  final int degrees;

  static DisplayQuarterTurn fromDegrees(int degrees) {
    final normalized = ((degrees % 360) + 360) % 360;
    return DisplayQuarterTurn.values.firstWhere(
      (value) => value.degrees == normalized,
      orElse: () => DisplayQuarterTurn.rotation0,
    );
  }
}

/// Pointer-axis rotation rates in degrees per second.
class MotionRates {
  const MotionRates(this.horizontal, this.vertical);

  final double horizontal;
  final double vertical;
}

/// Integer relative pointer movement produced by the motion integrator.
class MotionDelta {
  const MotionDelta(this.dx, this.dy);

  final int dx;
  final int dy;
}

/// Converts Android's device-coordinate sensors into the logical axes used by
/// the Web Companion.
///
/// Android GyroscopeEvent values are radians/second. The Web Companion applies
/// its logical alpha/gamma convention before display rotation. This native
/// mapper transforms Android device axes Z and X into the logical pointer
/// frame, then applies the physical display rotation.
class MotionAxisMapper {
  MotionAxisMapper._();

  static MotionRates airMouseFromAndroidGyroscope({
    required double x,
    required double y,
    required double z,
    required DisplayQuarterTurn rotation,
  }) {
    const radiansToDegrees = 180.0 / math.pi;
    final horizontalRate = -z * radiansToDegrees;
    final verticalRate = -x * radiansToDegrees;

    return switch (rotation) {
      DisplayQuarterTurn.rotation0 => MotionRates(horizontalRate, verticalRate),
      DisplayQuarterTurn.rotation90 => MotionRates(
        verticalRate,
        -horizontalRate,
      ),
      DisplayQuarterTurn.rotation180 => MotionRates(
        -horizontalRate,
        -verticalRate,
      ),
      DisplayQuarterTurn.rotation270 => MotionRates(
        -verticalRate,
        horizontalRate,
      ),
    };
  }

  /// Returns the gravity-derived horizontal tilt angle in radians.
  ///
  /// The gravity vector is projected onto the screen's horizontal axis after
  /// accounting for display rotation. The sign is kept at this layer; the
  /// Web Companion-compatible steering convention is applied by
  /// [steeringValue].
  static double drivingTiltAngleFromGravity({
    required double x,
    required double y,
    required double z,
    required DisplayQuarterTurn rotation,
  }) {
    final horizontalGravity = switch (rotation) {
      DisplayQuarterTurn.rotation0 => x,
      DisplayQuarterTurn.rotation90 => -y,
      DisplayQuarterTurn.rotation180 => -x,
      DisplayQuarterTurn.rotation270 => y,
    };
    return math.atan2(
      horizontalGravity,
      math.sqrt(x * x + y * y + z * z - horizontalGravity * horizontalGravity),
    );
  }

  /// Converts an angle into the left joystick's normalized horizontal axis.
  ///
  /// Positive physical tilt is inverted to match the Web Companion's steering
  /// convention: tilting the phone left must produce a left steering value.
  static double steeringValue({
    required double angle,
    required double neutralAngle,
    required double sensitivity,
    double deadZoneDegrees = 1.7,
    double fullScaleDegrees = 26.0,
  }) {
    final delta = angle - neutralAngle;
    final deadZone = deadZoneDegrees * math.pi / 180.0;
    if (delta.abs() < deadZone) return 0;

    final scale =
        (fullScaleDegrees * math.pi / 180.0) / sensitivity.clamp(0.5, 4.0);
    return (-delta / scale).clamp(-1.0, 1.0).toDouble();
  }

  static int toGamepadAxisByte(double normalized) =>
      (128 + normalized.clamp(-1.0, 1.0) * 127).round().clamp(0, 255).toInt();
}

/// Web Companion-compatible One Euro filtering, acceleration and fractional
/// integration for Air Mouse pointer movement.
class AirMouseMotionProcessor {
  AirMouseMotionProcessor({this.sensitivity = 2.0});

  double sensitivity;
  double _biasX = 0;
  double _biasY = 0;
  double _remainderX = 0;
  double _remainderY = 0;
  final _OneEuroFilter _filterX = _OneEuroFilter();
  final _OneEuroFilter _filterY = _OneEuroFilter();

  void calibrate(Iterable<MotionRates> samples) {
    final values = samples.toList(growable: false);
    if (values.isEmpty) return;
    _biasX = _median(values.map((sample) => sample.horizontal).toList());
    _biasY = _median(values.map((sample) => sample.vertical).toList());
    resetFilters();
  }

  void clearCalibration() {
    _biasX = 0;
    _biasY = 0;
    resetFilters();
  }

  void resetFilters() {
    _filterX.reset();
    _filterY.reset();
    _remainderX = 0;
    _remainderY = 0;
  }

  MotionDelta update(MotionRates rates, double elapsedSeconds) {
    final dt = elapsedSeconds.clamp(0.005, 0.05).toDouble();
    final filteredX = _filterX.filter(rates.horizontal - _biasX, dt);
    final filteredY = _filterY.filter(rates.vertical - _biasY, dt);
    _remainderX += _velocity(filteredX) * dt;
    _remainderY += _velocity(filteredY) * dt;

    final dx = _remainderX.truncate();
    final dy = _remainderY.truncate();
    _remainderX -= dx;
    _remainderY -= dy;
    return MotionDelta(dx, dy);
  }

  double _velocity(double degreesPerSecond) {
    final magnitude = math.max(0.0, degreesPerSecond.abs() - 1.0);
    if (magnitude <= 0) return 0;
    final precisionSpeed = magnitude * 16.0;
    final accelerationSpeed =
        math.min(magnitude, 110.0) * math.min(magnitude, 110.0) * 0.15;
    final speed =
        degreesPerSecond.sign *
        (precisionSpeed + accelerationSpeed) *
        sensitivity;
    return speed.clamp(-3000.0, 3000.0).toDouble();
  }

  static double _median(List<double> values) {
    values.sort();
    final middle = values.length ~/ 2;
    if (values.length.isOdd) return values[middle];
    return (values[middle - 1] + values[middle]) / 2.0;
  }
}

class _OneEuroFilter {
  double _value = 0;
  double _previous = 0;
  double _derivative = 0;
  bool _initialized = false;

  void reset() {
    _value = 0;
    _previous = 0;
    _derivative = 0;
    _initialized = false;
  }

  double filter(double input, double dt) {
    if (!_initialized) {
      _value = input;
      _previous = input;
      _derivative = 0;
      _initialized = true;
      return input;
    }

    final derivative = (input - _previous) / dt;
    _derivative += _alpha(1.2, dt) * (derivative - _derivative);
    final cutoff = math.min(20.0, 1.8 + 0.025 * _derivative.abs());
    _value += _alpha(cutoff, dt) * (input - _value);
    _previous = input;
    return _value;
  }

  double _alpha(double cutoff, double dt) {
    final tau = 1.0 / (2.0 * math.pi * cutoff);
    return 1.0 / (1.0 + tau / dt);
  }
}
