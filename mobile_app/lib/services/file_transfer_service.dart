import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';

import 'pairing_service.dart';

class RemoteFile {
  const RemoteFile({
    required this.id,
    required this.name,
    required this.size,
    required this.direction,
  });

  final String id;
  final String name;
  final int size;
  final String direction;

  factory RemoteFile.fromJson(Map<String, dynamic> json) => RemoteFile(
    id: json['id'] as String,
    name: json['name'] as String,
    size: json['size'] as int,
    direction: json['direction'] as String,
  );
}

class FileTransferException implements Exception {
  const FileTransferException(this.message);
  final String message;
  @override
  String toString() => message;
}

/// Authenticated, TLS-pinned, streaming transfer service.
class FileTransferService {
  FileTransferService(this.session);

  static const MethodChannel _nativeFiles = MethodChannel(
    'com.arvinnotdev.vpadconnect/files',
  );

  final PairedSession session;
  HttpClient? _activeTransferClient;
  String? _activeRequestId;

  HttpClient _newClient() {
    final fingerprint = session.fingerprint.toLowerCase().replaceAll(
      RegExp(r'[:\s-]'),
      '',
    );
    return HttpClient()
      ..connectionTimeout = const Duration(seconds: 8)
      ..idleTimeout = const Duration(seconds: 30)
      ..badCertificateCallback = (certificate, host, port) =>
          sha256.convert(certificate.der).toString() == fingerprint;
  }

  Uri _endpoint(String path) => session.baseUri.replace(
    scheme: 'https',
    path: path,
    query: null,
    fragment: null,
  );

  void _authorize(HttpClientRequest request) {
    request.headers
      ..set(HttpHeaders.authorizationHeader, 'Bearer ${session.token}')
      ..set(HttpHeaders.cacheControlHeader, 'no-store');
  }

  Future<Map<String, dynamic>> _jsonResponse(
    HttpClientResponse response,
  ) async {
    final text = await response
        .timeout(const Duration(seconds: 30))
        .transform(utf8.decoder)
        .join()
        .timeout(const Duration(seconds: 30));
    dynamic decoded;
    try {
      decoded = jsonDecode(text);
    } on FormatException {
      throw const FileTransferException('The PC returned an invalid response.');
    }
    if (decoded is! Map<String, dynamic>) {
      throw const FileTransferException('The PC returned an invalid response.');
    }
    if (response.statusCode < 200 ||
        response.statusCode >= 300 ||
        decoded['ok'] != true) {
      throw FileTransferException(
        (decoded['error'] ?? 'The file transfer request failed.').toString(),
      );
    }
    return decoded;
  }

  Future<Map<String, dynamic>> _requestJson(
    String method,
    String path, {
    Map<String, dynamic>? body,
  }) async {
    final client = _newClient();
    try {
      final request = await client
          .openUrl(method, _endpoint(path))
          .timeout(const Duration(seconds: 20));
      _authorize(request);
      if (body != null) {
        request.headers.contentType = ContentType.json;
        request.write(jsonEncode(body));
      }
      return await _jsonResponse(
        await request.close().timeout(const Duration(seconds: 30)),
      );
    } on FileTransferException {
      rethrow;
    } on TimeoutException {
      throw const FileTransferException('The PC did not respond in time.');
    } on SocketException {
      throw const FileTransferException('Could not reach the PC.');
    } on HttpException {
      throw const FileTransferException('The PC returned a network error.');
    } on HandshakeException {
      throw const FileTransferException(
        'The PC certificate changed. Pair again.',
      );
    } finally {
      client.close(force: true);
    }
  }

  Future<List<RemoteFile>> listFiles() async {
    final data = await _requestJson('GET', '/api/files');
    final raw = data['files'];
    if (raw is! List) {
      throw const FileTransferException(
        'The PC returned an invalid file list.',
      );
    }
    return raw
        .whereType<Map<String, dynamic>>()
        .map(RemoteFile.fromJson)
        .toList(growable: false);
  }

  Future<String> requestPcFile(RemoteFile file) async {
    final data = await _requestJson(
      'POST',
      '/api/files/requests',
      body: {'direction': 'pc_to_mobile', 'file_id': file.id},
    );
    final request = data['request'];
    if (request is! Map<String, dynamic> || request['request_id'] is! String) {
      throw const FileTransferException(
        'The PC did not create a transfer request.',
      );
    }
    return request['request_id'] as String;
  }

  Future<Map<String, dynamic>> decideRequest(
    String requestId, {
    required bool accepted,
  }) async {
    final data = await _requestJson(
      'POST',
      '/api/files/requests/$requestId/decision',
      body: {'accepted': accepted},
    );
    final request = data['request'];
    return request is Map<String, dynamic> ? request : const {};
  }

  Future<Map<String, dynamic>> getRequest(String requestId) async {
    final data = await _requestJson('GET', '/api/files/requests/$requestId');
    final request = data['request'];
    if (request is! Map<String, dynamic>) {
      throw const FileTransferException(
        'The PC returned an invalid transfer state.',
      );
    }
    return request;
  }

  Future<void> cancelRequest(String requestId) async {
    await _requestJson('DELETE', '/api/files/requests/$requestId');
  }

  Future<RemoteFile> upload(
    PlatformFile file, {
    required String fileName,
    void Function(String requestId)? onRequestCreated,
    void Function(String status)? onStatus,
    void Function(int transferred, int total)? onProgress,
  }) async {
    final name = _validateFileName(fileName);
    final size = await file.length();
    final expectedHash =
        (await sha256.bind(file.readAsByteStream()).first).toString();
    final created = await _requestJson(
      'POST',
      '/api/files/requests',
      body: {'name': name, 'size': size, 'sha256': expectedHash},
    );
    final rawRequest = created['request'];
    if (rawRequest is! Map<String, dynamic> ||
        rawRequest['request_id'] is! String) {
      throw const FileTransferException(
        'The PC did not create a transfer request.',
      );
    }
    final requestId = rawRequest['request_id'] as String;
    _activeRequestId = requestId;
    onRequestCreated?.call(requestId);
    onStatus?.call('Waiting for PC approval');

    try {
      var status = 'waiting';
      final requestDeadline = DateTime.now().add(const Duration(minutes: 5));
      while (status == 'waiting' && DateTime.now().isBefore(requestDeadline)) {
        await Future<void>.delayed(const Duration(seconds: 1));
        final current = await getRequest(requestId);
        status = (current['status'] ?? 'failed').toString();
        if (status == 'waiting') onStatus?.call('Waiting for PC approval');
        if (status == 'declined') {
          throw const FileTransferException(
            'The PC declined this file transfer.',
          );
        }
        if (status == 'cancelled') {
          throw const FileTransferException('The transfer was cancelled.');
        }
        if (status == 'expired') {
          throw const FileTransferException('The file transfer request expired.');
        }
        if (status == 'failed') {
          throw FileTransferException(
            (current['error'] ?? 'The PC could not accept the transfer.')
                .toString(),
          );
        }
      }
      if (status == 'waiting') {
        await _cancelQuietly(requestId);
        throw const FileTransferException('The PC did not respond within five minutes.');
      }
      if (status != 'accepted') {
        throw const FileTransferException(
          'The PC returned an unknown transfer state.',
        );
      }
    } catch (_) {
      if (_activeRequestId == requestId) _activeRequestId = null;
      rethrow;
    }
    onStatus?.call('Sending to PC');

    final client = _newClient();
    _activeTransferClient = client;
    try {
      final request = await client
          .putUrl(_endpoint('/api/files/requests/$requestId/content'))
          .timeout(const Duration(seconds: 20));
      _authorize(request);
      request.headers.contentType = ContentType.binary;
      request.contentLength = size;
      var transferred = 0;
      await request.addStream(
        file.readAsByteStream().timeout(
          const Duration(seconds: 45),
          onTimeout: (sink) => sink.addError(
            const TimeoutException('The selected file provider stopped reading.'),
          ),
        ).map((chunk) {
          transferred += chunk.length;
          onProgress?.call(transferred, size);
          return chunk;
        }),
      );
      if (transferred != size) {
        throw const FileTransferException(
          'The selected file changed while it was sent.',
        );
      }
      final result = await _jsonResponse(
        await request.close().timeout(const Duration(seconds: 45)),
      );
      if (result['size'] != size || result['sha256'] != expectedHash) {
        throw const FileTransferException(
          'The PC did not verify the complete file content.',
        );
      }
      onStatus?.call('Complete');
      return RemoteFile.fromJson({
        'id': result['id'],
        'name': result['name'],
        'size': result['size'],
        'direction': result['direction'],
      });
    } catch (error) {
      final confirmed = await _recoverCompletedUpload(
        requestId,
        expectedSize: size,
        expectedHash: expectedHash,
      );
      if (confirmed != null) {
        onStatus?.call('Complete');
        return confirmed;
      }
      await _cancelQuietly(requestId);
      if (error is FileTransferException) rethrow;
      if (error is TimeoutException) {
        throw const FileTransferException('The upload timed out.');
      }
      if (error is HandshakeException) {
        throw const FileTransferException(
          'The PC certificate changed. Pair again.',
        );
      }
      if (error is SocketException) {
        throw const FileTransferException(
          'The upload was interrupted by a network error.',
        );
      }
      if (error is HttpException) {
        throw const FileTransferException('The upload was interrupted.');
      }
      throw FileTransferException('The upload failed: $error');
    } finally {
      client.close(force: true);
      if (_activeTransferClient == client) _activeTransferClient = null;
      if (_activeRequestId == requestId) _activeRequestId = null;
    }
  }

  Future<RemoteFile?> _recoverCompletedUpload(
    String requestId, {
    required int expectedSize,
    required String expectedHash,
  }) async {
    try {
      final current = await getRequest(requestId);
      if (current['status'] != 'complete' ||
          current['size'] != expectedSize ||
          current['sha256'] != expectedHash) {
        return null;
      }
      return RemoteFile(
        id: 'mobile_$requestId',
        name: (current['name'] ?? 'File').toString(),
        size: expectedSize,
        direction: 'phone_to_pc',
      );
    } catch (_) {
      return null;
    }
  }

  Future<String> acceptAndDownload(
    Map<String, dynamic> offer, {
    void Function(int transferred, int total)? onProgress,
    void Function(String status)? onStatus,
    void Function()? onAccepted,
  }) async {
    final requestId = offer['request_id']?.toString() ?? '';
    final name = _validateFileName(offer['name']?.toString() ?? 'download');
    final size = offer['size'] is int ? offer['size'] as int : -1;
    if (!RegExp(r'^[a-f0-9]{32}$').hasMatch(requestId) || size < 0) {
      throw const FileTransferException('Invalid incoming file request.');
    }

    _activeRequestId = requestId;
    File? temporary;
    HttpClient? client;
    var completed = false;
    try {
      await decideRequest(requestId, accepted: true);
      onAccepted?.call();
      onStatus?.call('Receiving from PC');
      final activeClient = _newClient();
      client = activeClient;
      _activeTransferClient = activeClient;
      final request = await activeClient
          .getUrl(_endpoint('/api/files/requests/$requestId/content'))
          .timeout(const Duration(seconds: 20));
      _authorize(request);
      final response = await request.close().timeout(
        const Duration(seconds: 20),
      );
      if (response.statusCode < 200 || response.statusCode >= 300) {
        final decoded = await _jsonResponse(response);
        throw FileTransferException(
          (decoded['error'] ?? 'The PC could not send this file.').toString(),
        );
      }
      temporary = File(
        '${Directory.systemTemp.path}${Platform.pathSeparator}vpadconnect-$requestId.part',
      );
      final sink = temporary.openWrite();
      var received = 0;
      try {
        await for (final chunk in response.timeout(
          const Duration(seconds: 45),
          onTimeout: (sink) => sink.addError(
            const TimeoutException('The PC stopped sending file data.'),
          ),
        )) {
          received += chunk.length;
          sink.add(chunk);
          onProgress?.call(received, size);
        }
        await sink.flush();
      } finally {
        await sink.close();
      }
      if (received != size || await temporary.length() != size) {
        throw FileTransferException(
          'The download was incomplete (${_formatBytes(received)} of ${_formatBytes(size)} received).',
        );
      }
      final actualHash = (await sha256.bind(temporary.openRead()).first).toString();
      final expectedHash = offer['sha256']?.toString();
      if (expectedHash == null ||
          !RegExp(r'^[a-f0-9]{64}$').hasMatch(expectedHash.toLowerCase()) ||
          actualHash != expectedHash.toLowerCase()) {
        throw const FileTransferException(
          'The received file failed SHA-256 integrity verification.',
        );
      }

      final location = await _saveToDeviceDownloads(temporary.path, name);
      await _requestJson(
        'POST',
        '/api/files/requests/$requestId/complete',
        body: {'size': received, 'sha256': actualHash},
      );
      completed = true;
      onStatus?.call('Complete');
      return location;
    } on FileTransferException {
      if (!completed) await _cancelQuietly(requestId);
      rethrow;
    } on SocketException {
      if (!completed) await _cancelQuietly(requestId);
      rethrow;
    } on HandshakeException {
      if (!completed) await _cancelQuietly(requestId);
      throw const FileTransferException(
        'The PC certificate changed. Pair again.',
      );
    } on PlatformException catch (error) {
      if (!completed) await _cancelQuietly(requestId);
      throw FileTransferException(
        error.message ??
            'Android could not save the file to the selected folder.',
      );
    } on TimeoutException {
      if (!completed) await _cancelQuietly(requestId);
      throw const FileTransferException('The download timed out.');
    } on HttpException {
      if (!completed) await _cancelQuietly(requestId);
      throw const FileTransferException('The download was interrupted.');
    } catch (error) {
      if (!completed) await _cancelQuietly(requestId);
      throw FileTransferException(
        'The incoming file could not be saved: $error',
      );
    } finally {
      if (temporary != null) {
        try {
          if (await temporary.exists()) await temporary.delete();
        } catch (_) {}
      }
      client.close(force: true);
      if (_activeTransferClient == client) _activeTransferClient = null;
      if (_activeRequestId == requestId) _activeRequestId = null;
    }
  }

  Future<void> cancelActiveTransfer(String requestId) async {
    if (_activeRequestId == requestId) {
      _activeTransferClient?.close(force: true);
    }
    await cancelRequest(requestId);
  }

  Future<void> _cancelQuietly(String requestId) async {
    try {
      await cancelRequest(requestId);
    } catch (_) {}
  }

  Future<String> _saveToDeviceDownloads(String sourcePath, String name) async {
    try {
      return await _nativeFiles.invokeMethod<String>('saveIncomingFile', {
            'sourcePath': sourcePath,
            'name': name,
          }) ??
          '';
    } on MissingPluginException {
      throw const FileTransferException(
        'Saving to Downloads is available only on the Android companion.',
      );
    }
  }

  Future<void> delete(RemoteFile file) async {
    if (!RegExp(r'^mobile_[a-f0-9]{32}$').hasMatch(file.id)) {
      throw const FileTransferException(
        'This file cannot be deleted from the PC.',
      );
    }
    await _requestJson('DELETE', '/api/files/${file.id}');
  }

  static String _validateFileName(String value) {
    final name = value;
    if (name.isEmpty ||
        name.trim().isEmpty ||
        name.length > 180 ||
        name == '.' ||
        name == '..' ||
        name.contains('/') ||
        name.contains(r'\') ||
        name.endsWith('.') ||
        name.endsWith(' ') ||
        name.codeUnits.any((unit) => unit < 32 || unit == 127)) {
      throw const FileTransferException('Invalid file name.');
    }
    return name;
  }

  static String _formatBytes(int bytes) {
    if (bytes < 1024) return '$bytes B';
    if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }
}
).hasMatch(expectedHash.toLowerCase()) ||
          actualHash != expectedHash.toLowerCase()) {
        throw const FileTransferException(
          'The received file failed SHA-256 integrity verification.',
        );
      }

      final location = await _saveToDeviceDownloads(temporary.path, name);
      await _requestJson(
        'POST',
        '/api/files/requests/$requestId/complete',
        body: {'size': received, 'sha256': actualHash},
      );
      completed = true;
      onStatus?.call('Complete');
      return location;
    } on FileTransferException {
      if (!completed) await _cancelQuietly(requestId);
      rethrow;
    } on SocketException {
      if (!completed) await _cancelQuietly(requestId);
      rethrow;
    } on HandshakeException {
      if (!completed) await _cancelQuietly(requestId);
      throw const FileTransferException(
        'The PC certificate changed. Pair again.',
      );
    } on PlatformException catch (error) {
      if (!completed) await _cancelQuietly(requestId);
      throw FileTransferException(
        error.message ??
            'Android could not save the file to the selected folder.',
      );
    } on TimeoutException {
      if (!completed) await _cancelQuietly(requestId);
      throw const FileTransferException('The download timed out.');
    } on HttpException {
      if (!completed) await _cancelQuietly(requestId);
      throw const FileTransferException('The download was interrupted.');
    } catch (error) {
      if (!completed) await _cancelQuietly(requestId);
      throw FileTransferException(
        'The incoming file could not be saved: $error',
      );
    } finally {
      if (temporary != null) {
        try {
          if (await temporary.exists()) await temporary.delete();
        } catch (_) {}
      }
      client?.close(force: true);
      if (identical(_activeTransferClient, client)) {
        _activeTransferClient = null;
      }
      if (_activeRequestId == requestId) _activeRequestId = null;
    }
  }

  Future<void> cancelActiveTransfer(String requestId) async {
    if (_activeRequestId == requestId) {
      _activeTransferClient?.close(force: true);
    }
    await cancelRequest(requestId);
  }

  Future<void> _cancelQuietly(String requestId) async {
    try {
      await cancelRequest(requestId);
    } catch (_) {}
  }

  Future<String> _saveToDeviceDownloads(String sourcePath, String name) async {
    try {
      return await _nativeFiles.invokeMethod<String>('saveIncomingFile', {
            'sourcePath': sourcePath,
            'name': name,
          }) ??
          '';
    } on MissingPluginException {
      throw const FileTransferException(
        'Saving to Downloads is available only on the Android companion.',
      );
    }
  }

  Future<void> delete(RemoteFile file) async {
    if (!RegExp(r'^mobile_[a-f0-9]{32}$').hasMatch(file.id)) {
      throw const FileTransferException(
        'This file cannot be deleted from the PC.',
      );
    }
    await _requestJson('DELETE', '/api/files/${file.id}');
  }

  static String _validateFileName(String value) {
    final name = value;
    if (name.isEmpty ||
        name.trim().isEmpty ||
        name.length > 180 ||
        name == '.' ||
        name == '..' ||
        name.contains('/') ||
        name.contains(r'\') ||
        name.endsWith('.') ||
        name.endsWith(' ') ||
        name.codeUnits.any((unit) => unit < 32 || unit == 127)) {
      throw const FileTransferException('Invalid file name.');
    }
    return name;
  }

  static String _formatBytes(int bytes) {
    if (bytes < 1024) return '$bytes B';
    if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }
}
