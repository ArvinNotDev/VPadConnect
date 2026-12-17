import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';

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

/// Transfers files only through the authenticated, TLS-pinned PC companion API.
class FileTransferService {
  FileTransferService(this.session);

  static const int maxFileBytes = 100 * 1024 * 1024;

  final PairedSession session;

  HttpClient _newClient() {
    final fingerprint = session.fingerprint.toLowerCase().replaceAll(
          RegExp(r'[:\s-]'),
          '',
        );
    final client = HttpClient()
      ..connectionTimeout = const Duration(seconds: 8)
      ..idleTimeout = const Duration(seconds: 15)
      ..badCertificateCallback = (certificate, host, port) {
        final actual = sha256.convert(certificate.der).toString();
        return actual == fingerprint;
      };
    return client;
  }

  Uri _endpoint(String path, [Map<String, String>? query]) =>
      session.baseUri.replace(
        scheme: 'https',
        path: path,
        queryParameters: query,
        fragment: null,
      );

  Future<Map<String, dynamic>> _readJson(HttpClientResponse response) async {
    final body = await response.transform(utf8.decoder).join();
    final decoded = jsonDecode(body);
    if (decoded is! Map<String, dynamic>) {
      throw const FileTransferException('The PC returned an invalid response.');
    }
    if (response.statusCode < 200 || response.statusCode >= 300 ||
        decoded['ok'] != true) {
      throw FileTransferException(
        (decoded['error'] ?? 'The file transfer request failed.').toString(),
      );
    }
    return decoded;
  }

  Future<List<RemoteFile>> listFiles() async {
    final client = _newClient();
    try {
      final request = await client.getUrl(_endpoint('/api/files'));
      request.headers
        ..set(HttpHeaders.authorizationHeader, 'Bearer ${session.token}')
        ..set(HttpHeaders.cacheControlHeader, 'no-store');
      final response = await request.close().timeout(const Duration(seconds: 20));
      final data = await _readJson(response);
      final rawFiles = data['files'];
      if (rawFiles is! List) {
        throw const FileTransferException('The PC returned an invalid file list.');
      }
      return rawFiles
          .whereType<Map<String, dynamic>>()
          .map(RemoteFile.fromJson)
          .toList(growable: false);
    } on FileTransferException {
      rethrow;
    } on SocketException {
      throw const FileTransferException('Could not reach the PC.');
    } on HandshakeException {
      throw const FileTransferException('The PC certificate changed. Pair again.');
    } on FormatException {
      throw const FileTransferException('The PC returned invalid file data.');
    } finally {
      client.close(force: true);
    }
  }

  Future<RemoteFile> upload(File file) async {
    final name = file.uri.pathSegments.isEmpty
        ? 'upload'
        : Uri.decodeComponent(file.uri.pathSegments.last);
    final safeName = name.trim();
    if (safeName.isEmpty || safeName.length > 180 ||
        safeName.contains('/') || safeName.contains(r'\')) {
      throw const FileTransferException('Invalid file name.');
    }
    final size = await file.length();
    if (size > maxFileBytes) {
      throw const FileTransferException('Files are limited to 100 MB.');
    }
    final client = _newClient();
    try {
      final request = await client.putUrl(
        _endpoint('/api/files/upload', {'name': safeName}),
      );
      request.headers
        ..set(HttpHeaders.authorizationHeader, 'Bearer ${session.token}')
        ..set(HttpHeaders.cacheControlHeader, 'no-store')
        ..contentType = ContentType.binary;
      request.contentLength = size;
      await request.addStream(file.openRead());
      final response = await request.close().timeout(const Duration(minutes: 5));
      final data = await _readJson(response);
      return RemoteFile.fromJson({
        'id': data['id'],
        'name': data['name'],
        'size': data['size'],
        'direction': data['direction'],
      });
    } on FileTransferException {
      rethrow;
    } on SocketException {
      throw const FileTransferException('The upload was interrupted by a network error.');
    } on HandshakeException {
      throw const FileTransferException('The PC certificate changed. Pair again.');
    } finally {
      client.close(force: true);
    }
  }

  Future<File> download(RemoteFile remoteFile, Directory directory) async {
    if (!RegExp(r'^(pc|mobile)_[a-f0-9]{32}$').hasMatch(remoteFile.id)) {
      throw const FileTransferException('Invalid remote file identifier.');
    }
    if (!await directory.exists()) {
      await directory.create(recursive: true);
    }
    final name = remoteFile.name.replaceAll(RegExp(r'[/\\\\\\x00-\\x1f]'), '_');
    final safeName = name.trim().isEmpty ? 'download' : name;
    var target = File('${directory.path}${Platform.pathSeparator}$safeName');
    if (await target.exists()) {
      final dot = safeName.lastIndexOf('.');
      final stem = dot > 0 ? safeName.substring(0, dot) : safeName;
      final extension = dot > 0 ? safeName.substring(dot) : '';
      var index = 1;
      do {
        target = File(
          '${directory.path}${Platform.pathSeparator}$stem ($index)$extension',
        );
        index++;
      } while (await target.exists());
    }

    final client = _newClient();
    File? temporary;
    try {
      final request = await client.getUrl(
        _endpoint('/api/files/${remoteFile.id}'),
      );
      request.headers
        ..set(HttpHeaders.authorizationHeader, 'Bearer ${session.token}')
        ..set(HttpHeaders.cacheControlHeader, 'no-store');
      final response = await request.close().timeout(const Duration(seconds: 30));
      if (response.statusCode < 200 || response.statusCode >= 300) {
        final body = await response.transform(utf8.decoder).join();
        try {
          final decoded = jsonDecode(body);
          throw FileTransferException(
            decoded is Map<String, dynamic>
                ? (decoded['error'] ?? 'Download failed.').toString()
                : 'Download failed (HTTP ${response.statusCode}).',
          );
        } on FormatException {
          throw FileTransferException('Download failed (HTTP ${response.statusCode}).');
        }
      }
      if (response.contentLength > maxFileBytes) {
        throw const FileTransferException('The remote file exceeds the 100 MB limit.');
      }
      temporary = File('${target.path}.part');
      final sink = temporary.openWrite();
      await response.pipe(sink).timeout(const Duration(minutes: 5));
      final downloadedSize = await temporary.length();
      if (downloadedSize > maxFileBytes) {
        await temporary.delete();
        throw const FileTransferException('The downloaded file exceeds the 100 MB limit.');
      }
      await temporary.rename(target.path);
      return target;
    } on FileTransferException {
      rethrow;
    } on SocketException {
      throw const FileTransferException('The download was interrupted by a network error.');
    } on HandshakeException {
      throw const FileTransferException('The PC certificate changed. Pair again.');
    } finally {
      if (temporary != null && await temporary.exists()) {
        await temporary.delete();
      }
      client.close(force: true);
    }
  }

  Future<void> delete(RemoteFile remoteFile) async {
    if (!remoteFile.id.startsWith('mobile_') ||
        !RegExp(r'^mobile_[a-f0-9]{32}$').hasMatch(remoteFile.id)) {
      throw const FileTransferException(
        'Only files uploaded from this phone can be deleted here.',
      );
    }
    final client = _newClient();
    try {
      final request = await client.deleteUrl(
        _endpoint('/api/files/${remoteFile.id}'),
      );
      request.headers
        ..set(HttpHeaders.authorizationHeader, 'Bearer ${session.token}')
        ..set(HttpHeaders.cacheControlHeader, 'no-store');
      final response = await request.close().timeout(const Duration(seconds: 20));
      await _readJson(response);
    } on FileTransferException {
      rethrow;
    } on SocketException {
      throw const FileTransferException('Could not reach the PC.');
    } finally {
      client.close(force: true);
    }
  }
}
