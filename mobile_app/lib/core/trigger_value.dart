/// Converts the mobile trigger control value to the backend's 0–255 range.
class TriggerValue {
  TriggerValue._();

  static int toWire(double value, {required bool digital}) {
    if (digital) return value > 0 ? 255 : 0;
    return value.round().clamp(0, 255).toInt();
  }
}
