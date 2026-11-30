class PairedDevice {
  const PairedDevice({
    required this.pcId,
    required this.deviceId,
    required this.name,
    required this.baseUri,
    required this.fingerprint,
    required this.resumeToken,
    required this.gamepadAvailable,
  });

  final String pcId;
  final String deviceId;
  final String name;
  final Uri baseUri;
  final String fingerprint;
  final String resumeToken;
  final bool gamepadAvailable;

  factory PairedDevice.fromJson(Map<String, dynamic> json) => PairedDevice(
    pcId: json['pc_id'] as String,
    deviceId: json['device_id'] as String,
    name: json['name'] as String,
    baseUri: Uri.parse(json['base_uri'] as String),
    fingerprint: json['fingerprint'] as String,
    resumeToken: json['resume_token'] as String,
    gamepadAvailable: json['gamepad_available'] != false,
  );

  Map<String, Object> toJson() => {
    'pc_id': pcId,
    'device_id': deviceId,
    'name': name,
    'base_uri': baseUri.toString(),
    'fingerprint': fingerprint,
    'resume_token': resumeToken,
    'gamepad_available': gamepadAvailable,
  };
}

class DiscoveredPc {
  const DiscoveredPc({
    required this.pcId,
    required this.name,
    required this.baseUri,
    required this.fingerprint,
  });

  final String pcId;
  final String name;
  final Uri baseUri;
  final String fingerprint;
}
