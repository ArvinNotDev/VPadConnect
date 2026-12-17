import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../models/paired_device.dart';
import '../models/pairing_target.dart';

class PairingException implements Exception {
  const PairingException(this.message, {this.statusCode});
  final String message;
  final int? statusCode;

  @override
  String toString() => message;
}

class PairedSession {
  PairedSession({
    required this.baseUri,
    required this.token,
    required this.deviceName,
    required this.fingerprint,
    required this.gamepadAvailable,
    this.pcName = '',
    this.pcId = '',
    this.deviceId = '',
    this.resumeToken = '',
  });

  Uri baseUri;
  String token;
  String deviceName;
  final String fingerprint;
  bool gamepadAvailable;
  String pcName;
  final String pcId;
  final String deviceId;
  final String resumeToken;
}

class PairingService {
  PairingService({FlutterSecureStorage? storage})
    : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;
  static const _pairedDevicesKey = 'vpadconnect.paired_devices.v1';

  Future<List<PairedDevice>> loadPairedDevices() async {
    final encoded = await _storage.read(key: _pairedDevicesKey);
    if (encoded == null || encoded.isEmpty) return const [];
    try {
      final decoded = jsonDecode(encoded);
      if (decoded is! List) return const [];
      return decoded
          .whereType<Map<String, dynamic>>()
          .map(PairedDevice.fromJson)
          .toList(growable: false);
    } catch (_) {
      return const [];
    }
  }

  Future<void> _savePairedDevice(PairedDevice device) async {
    final devices = await loadPairedDevices();
    final updated = [
      ...devices.where((item) => item.pcId != device.pcId),
      device,
    ];
    await _storage.write(
      key: _pairedDevicesKey,
      value: jsonEncode(updated.map((item) => item.toJson()).toList()),
    );
  }

  Future<void> revokePairedDeviceTrust(PairedDevice device) async {
    final client = _newClient();
    final fingerprint = normalizeFingerprint(device.fingerprint);
    client.badCertificateCallback = (certificate, host, port) =>
        normalizeFingerprint(sha256.convert(certificate.der).toString()) ==
        fingerprint;
    try {
      final request = await client.postUrl(
        _endpoint(device.baseUri, '/api/unpair'),
      );
      request.headers.contentType = ContentType.json;
      request.headers.set(
        HttpHeaders.authorizationHeader,
        'Bearer ${device.resumeToken}',
      );
      request.add(utf8.encode(jsonEncode({'device_id': device.deviceId})));
      final response = await request.close().timeout(
        const Duration(seconds: 4),
      );
      final data = _decodeObject(await response.transform(utf8.decoder).join());
      if (response.statusCode != HttpStatus.ok || data['ok'] != true) {
        throw PairingException(
          (data['error'] ?? 'The PC did not confirm trust revocation.')
              .toString(),
        );
      }
    } on PairingException {
      rethrow;
    } on SocketException {
      throw const PairingException(
        'The PC is unreachable. Its trust was not revoked, and the saved entry remains on this phone so you can retry later.',
      );
    } on TimeoutException {
      throw const PairingException(
        'The PC did not respond. Its trust was not revoked, and the saved entry remains on this phone so you can retry later.',
      );
    } on HandshakeException {
      throw const PairingException(
        'The PC certificate could not be verified. Its trust was not revoked, and the saved entry remains on this phone.',
      );
    } on HttpException {
      throw const PairingException(
        'The PC returned an invalid revocation response. Its trust was not revoked, and the saved entry remains on this phone.',
      );
    } catch (_) {
      throw const PairingException(
        'Could not confirm revocation. The saved entry remains on this phone, and PC-side trust may still be active.',
      );
    } finally {
      client.close(force: true);
    }
    await removePairedDeviceLocally(device);
  }

  Future<void> removePairedDeviceLocally(PairedDevice device) async {
    final devices = await loadPairedDevices();
    await _storage.write(
      key: _pairedDevicesKey,
      value: jsonEncode(
        devices
            .where((item) => item.pcId != device.pcId)
            .map((item) => item.toJson())
            .toList(),
      ),
    );
  }

  Future<List<DiscoveredPc>> discoverLocalPcs({
    Duration timeout = const Duration(seconds: 2),
  }) async {
    final nonce = List<int>.generate(
      16,
      (_) => Random.secure().nextInt(256),
    ).map((value) => value.toRadixString(16).padLeft(2, '0')).join();
    final found = <String, DiscoveredPc>{};
    RawDatagramSocket? socket;
    StreamSubscription<RawSocketEvent>? subscription;
    try {
      socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
      socket.broadcastEnabled = true;
      final request = utf8.encode(
        jsonEncode({'service': 'vpadconnect-discovery-v1', 'nonce': nonce}),
      );
      socket.send(request, InternetAddress('255.255.255.255'), 8766);
      subscription = socket.listen((event) {
        if (event != RawSocketEvent.read) return;
        Datagram? datagram;
        while ((datagram = socket!.receive()) != null) {
          try {
            final decoded = jsonDecode(utf8.decode(datagram!.data));
            if (decoded is! Map<String, dynamic> ||
                decoded['service'] != 'vpadconnect-discovery-v1' ||
                decoded['nonce'] != nonce) {
              continue;
            }
            final pcId = decoded['pc_id'];
            final host = decoded['host'];
            final port = decoded['port'];
            final fingerprint = normalizeFingerprint(
              (decoded['fingerprint'] ?? '').toString(),
            );
            if (pcId is! String ||
                !RegExp(r'^[a-f0-9]{32}$').hasMatch(pcId) ||
                host is! String ||
                InternetAddress.tryParse(host) == null ||
                port is! int ||
                port < 1024 ||
                port > 65535 ||
                !RegExp(r'^[a-f0-9]{64}$').hasMatch(fingerprint)) {
              continue;
            }
            final device = DiscoveredPc(
              pcId: pcId,
              name:
                  (decoded['name'] is String &&
                      (decoded['name'] as String).isNotEmpty)
                  ? decoded['name'] as String
                  : 'VPadConnect PC',
              baseUri: Uri(scheme: 'https', host: host, port: port),
              fingerprint: fingerprint,
            );
            found[pcId] = device;
          } catch (_) {
            continue;
          }
        }
      });
      await Future<void>.delayed(timeout);
    } finally {
      await subscription?.cancel();
      socket?.close();
    }
    return found.values.toList(growable: false);
  }

  Future<String> discoverFingerprint(Uri baseUri) async {
    final client = _newClient();
    String? observedFingerprint;

    // This public identity request contains no pairing credentials.
    client.badCertificateCallback = (certificate, host, port) {
      observedFingerprint = sha256.convert(certificate.der).toString();
      return true;
    };

    try {
      final info = await _readInfo(client, baseUri);
      final reported = normalizeFingerprint(
        (info['fingerprint'] ?? '').toString(),
      );
      if (!RegExp(r'^[a-f0-9]{64}$').hasMatch(reported)) {
        throw const PairingException(
          'The PC did not provide a valid TLS fingerprint.',
        );
      }
      if (info['secure'] != true) {
        throw const PairingException(
          'The desktop companion is not using HTTPS.',
        );
      }
      if (observedFingerprint != null &&
          normalizeFingerprint(observedFingerprint!) != reported) {
        throw const PairingException(
          'The presented TLS certificate does not match the PC fingerprint.',
        );
      }
      return reported;
    } on PairingException {
      rethrow;
    } on SocketException {
      throw const PairingException(
        'Could not reach the PC. Check the address, port, firewall, and Wi-Fi network.',
      );
    } on HandshakeException {
      throw const PairingException(
        'The TLS handshake failed. Check that VPadConnect is running on the PC.',
      );
    } on HttpException {
      throw const PairingException('The PC returned an invalid HTTP response.');
    } on FormatException {
      throw const PairingException(
        'The PC returned an invalid server identity.',
      );
    } catch (error) {
      throw PairingException('Could not read the PC identity: $error');
    } finally {
      client.close(force: true);
    }
  }

  Future<PairedSession> pair({
    required PairingTarget target,
    required String deviceName,
  }) async {
    final fingerprint = normalizeFingerprint(target.fingerprint ?? '');
    if (!RegExp(r'^[a-f0-9]{64}$').hasMatch(fingerprint)) {
      throw const PairingException(
        'A verified certificate fingerprint is required before pairing.',
      );
    }

    final client = _newClient();
    client.badCertificateCallback = (certificate, host, port) {
      final actual = sha256.convert(certificate.der).toString();
      return normalizeFingerprint(actual) == fingerprint;
    };

    try {
      final info = await _readInfo(client, target.baseUri);
      final reported = normalizeFingerprint(
        (info['fingerprint'] ?? '').toString(),
      );
      if (reported != fingerprint || info['secure'] != true) {
        throw const PairingException(
          'TLS fingerprint verification failed. Pairing was stopped.',
        );
      }

      final installationId = await _installationId();
      final request = await client.postUrl(
        _endpoint(target.baseUri, '/api/pair'),
      );
      request.headers.contentType = ContentType.json;
      request.headers.set(HttpHeaders.cacheControlHeader, 'no-store');
      request.add(
        utf8.encode(
          jsonEncode({
            'code': target.code,
            'name': deviceName.trim().isEmpty
                ? 'VPadConnect Mobile'
                : deviceName.trim(),
            'device_id': installationId,
          }),
        ),
      );

      final response = await request.close().timeout(
        const Duration(seconds: 12),
      );
      final body = await response.transform(utf8.decoder).join();
      final data = _decodeObject(body);
      if (response.statusCode < 200 ||
          response.statusCode >= 300 ||
          data['ok'] != true) {
        throw PairingException(
          '${data['error'] ?? 'Pairing failed.'} (HTTP ${response.statusCode})',
        );
      }

      final token = data['token'];
      final resumeToken = data['resume_token'];
      final pcId = data['pc_id'];
      final pairedDeviceId = data['device_id'];
      if (token is! String ||
          token.isEmpty ||
          resumeToken is! String ||
          resumeToken.isEmpty ||
          pcId is! String ||
          pairedDeviceId is! String) {
        throw const PairingException(
          'The PC did not return a valid session token.',
        );
      }
      final session = PairedSession(
        baseUri: target.baseUri,
        token: token,
        deviceName: (data['name'] ?? deviceName).toString(),
        fingerprint: fingerprint,
        gamepadAvailable: data['gamepad_available'] != false,
        pcName: (data['pc_name'] ?? data['name'] ?? 'VPadConnect PC')
            .toString(),
        pcId: pcId,
        deviceId: pairedDeviceId,
        resumeToken: resumeToken,
      );
      await _savePairedDevice(
        PairedDevice(
          pcId: session.pcId,
          deviceId: session.deviceId,
          name: session.pcName,
          baseUri: session.baseUri,
          fingerprint: session.fingerprint,
          resumeToken: session.resumeToken,
          gamepadAvailable: session.gamepadAvailable,
        ),
      );
      return session;
    } on PairingException {
      rethrow;
    } on SocketException {
      throw const PairingException(
        'Could not reach the PC. Check the address, port, firewall, and Wi-Fi network.',
      );
    } on HandshakeException {
      throw const PairingException(
        'The PC certificate did not match the verified fingerprint.',
      );
    } on HttpException {
      throw const PairingException('The PC returned an invalid HTTP response.');
    } on FormatException {
      throw const PairingException(
        'The PC returned an invalid pairing response.',
      );
    } catch (error) {
      throw PairingException('Pairing failed: $error');
    } finally {
      client.close(force: true);
    }
  }

  Future<PairedSession> reconnect(
    PairedDevice device, {
    Uri? discoveredAddress,
  }) async {
    final baseUri = discoveredAddress ?? device.baseUri;
    final client = _newClient();
    final fingerprint = normalizeFingerprint(device.fingerprint);
    String? observedFingerprint;
    client.badCertificateCallback = (certificate, host, port) {
      observedFingerprint = sha256.convert(certificate.der).toString();
      return normalizeFingerprint(observedFingerprint!) == fingerprint;
    };
    try {
      final info = await _readInfo(client, baseUri);
      if (info['pc_id'] != device.pcId ||
          normalizeFingerprint((info['fingerprint'] ?? '').toString()) !=
              fingerprint ||
          info['secure'] != true ||
          (observedFingerprint != null &&
              normalizeFingerprint(observedFingerprint!) != fingerprint)) {
        throw const PairingException(
          'The discovered PC identity or TLS certificate does not match this trusted device.',
        );
      }
      final request = await client.postUrl(
        _endpoint(baseUri, '/api/reconnect'),
      );
      request.headers.contentType = ContentType.json;
      request.headers.set(
        HttpHeaders.authorizationHeader,
        'Bearer ${device.resumeToken}',
      );
      request.add(utf8.encode(jsonEncode({'device_id': device.deviceId})));
      final response = await request.close().timeout(
        const Duration(seconds: 12),
      );
      final data = _decodeObject(await response.transform(utf8.decoder).join());
      if (response.statusCode < 200 ||
          response.statusCode >= 300 ||
          data['ok'] != true) {
        throw PairingException(
          (data['error'] ?? 'Could not reconnect to this PC.').toString(),
          statusCode: response.statusCode,
        );
      }
      final token = data['token'];
      if (token is! String || token.isEmpty || data['pc_id'] != device.pcId) {
        throw const PairingException(
          'The PC returned an invalid reconnect response.',
        );
      }
      final session = PairedSession(
        baseUri: baseUri,
        token: token,
        deviceName: (data['name'] ?? device.name).toString(),
        fingerprint: device.fingerprint,
        gamepadAvailable: data['gamepad_available'] != false,
        pcName: (data['pc_name'] ?? device.name).toString(),
        pcId: device.pcId,
        deviceId: device.deviceId,
        resumeToken: device.resumeToken,
      );
      await _savePairedDevice(
        PairedDevice(
          pcId: session.pcId,
          deviceId: session.deviceId,
          name: session.pcName,
          baseUri: baseUri,
          fingerprint: session.fingerprint,
          resumeToken: session.resumeToken,
          gamepadAvailable: session.gamepadAvailable,
        ),
      );
      return session;
    } on PairingException {
      rethrow;
    } on SocketException {
      throw const PairingException(
        'Could not find this PC on the local network. Refresh discovery and try again.',
      );
    } on TimeoutException {
      throw const PairingException(
        'The PC did not respond in time. Check the local network and try again.',
      );
    } on HandshakeException {
      throw const PairingException(
        'The PC certificate did not match its saved fingerprint.',
      );
    } on HttpException {
      throw const PairingException(
        'The PC returned an invalid reconnect response.',
      );
    } on FormatException {
      throw const PairingException(
        'The PC returned an invalid reconnect response.',
      );
    } finally {
      client.close(force: true);
    }
  }

  /// Securely resumes the current trusted PC session. If its saved LAN address
  /// is stale, rediscovery is attempted, but the PC ID and pinned certificate
  /// must still match before the resume token is sent.
  Future<void> resumeSession(PairedSession session) async {
    if (session.pcId.isEmpty ||
        session.deviceId.isEmpty ||
        session.resumeToken.isEmpty ||
        !RegExp(r'^[a-f0-9]{64}$').hasMatch(
          normalizeFingerprint(session.fingerprint),
        )) {
      throw const PairingException(
        'This session has no complete trusted-device credentials. Pair this PC again.',
        statusCode: 401,
      );
    }

    final trusted = PairedDevice(
      pcId: session.pcId,
      deviceId: session.deviceId,
      name: session.pcName.isEmpty ? session.deviceName : session.pcName,
      baseUri: session.baseUri,
      fingerprint: session.fingerprint,
      resumeToken: session.resumeToken,
      gamepadAvailable: session.gamepadAvailable,
    );

    late PairedSession resumed;
    try {
      resumed = await reconnect(trusted);
    } on PairingException catch (firstError) {
      // A 401 means desktop-side trust was revoked. Never attempt a silent
      // re-pair or bypass the explicit trust decision.
      if (firstError.statusCode == HttpStatus.unauthorized) rethrow;

      final discovered = await discoverLocalPcs(
        timeout: const Duration(seconds: 2),
      );
      final match = discovered.where((pc) =>
          pc.pcId == session.pcId &&
          normalizeFingerprint(pc.fingerprint) ==
              normalizeFingerprint(session.fingerprint));
      if (match.isEmpty) rethrow;
      resumed = await reconnect(trusted, discoveredAddress: match.first.baseUri);
    }

    // PairedSession is shared by the input and PC Remote services. Updating
    // it in place atomically switches both to the freshly issued session token.
    session
      ..baseUri = resumed.baseUri
      ..token = resumed.token
      ..deviceName = resumed.deviceName
      ..pcName = resumed.pcName
      ..gamepadAvailable = resumed.gamepadAvailable;
  }

  Future<void> disconnect(PairedSession session) async {
    final client = _newClient();
    final fingerprint = normalizeFingerprint(session.fingerprint);
    client.badCertificateCallback = (certificate, host, port) {
      return normalizeFingerprint(sha256.convert(certificate.der).toString()) ==
          fingerprint;
    };

    try {
      final request = await client.postUrl(
        _endpoint(session.baseUri, '/api/disconnect'),
      );
      request.headers.contentType = ContentType.json;
      request.headers.set(
        HttpHeaders.authorizationHeader,
        'Bearer ${session.token}',
      );
      request.add(utf8.encode('{}'));
      await request.close().timeout(const Duration(seconds: 5));
    } catch (_) {
      // The server may already have stopped; the local session still ends.
    } finally {
      client.close(force: true);
    }
  }

  HttpClient _newClient() {
    return HttpClient()
      ..connectionTimeout = const Duration(seconds: 6)
      ..idleTimeout = const Duration(seconds: 5);
  }

  Uri _endpoint(Uri baseUri, String path) {
    return baseUri.replace(path: path, query: null, fragment: null);
  }

  Future<Map<String, dynamic>> _readInfo(HttpClient client, Uri baseUri) async {
    final request = await client.getUrl(_endpoint(baseUri, '/api/info'));
    request.headers.set(HttpHeaders.cacheControlHeader, 'no-store');
    final response = await request.close().timeout(const Duration(seconds: 10));
    final body = await response.transform(utf8.decoder).join();
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw PairingException(
        'Could not read the PC identity (HTTP ${response.statusCode}).',
        statusCode: response.statusCode,
      );
    }
    final info = _decodeObject(body);
    final supported = info['supported_protocol_versions'];
    final compatible = supported is List
        ? supported.any((value) => value == 1)
        : info['protocol_version'] == 1; // Legacy V1 servers omit the list.
    if (!compatible) {
      throw const PairingException(
        'This PC uses an incompatible remote protocol version. Update VPadConnect on the PC.',
      );
    }
    return info;
  }

  Map<String, dynamic> _decodeObject(String body) {
    final value = jsonDecode(body);
    if (value is! Map<String, dynamic>) {
      throw const FormatException('Expected a JSON object.');
    }
    return value;
  }

  Future<String> _installationId() async {
    const key = 'vpadconnect.installation_id';
    final existing = await _storage.read(key: key);
    if (existing != null && RegExp(r'^[a-f0-9]{32}$').hasMatch(existing)) {
      return existing;
    }

    final random = Random.secure();
    final generated = List<int>.generate(
      16,
      (_) => random.nextInt(256),
    ).map((value) => value.toRadixString(16).padLeft(2, '0')).join();
    await _storage.write(key: key, value: generated);
    return generated;
  }
}
