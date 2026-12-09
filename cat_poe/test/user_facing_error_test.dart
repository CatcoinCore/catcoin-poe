import 'dart:async';
import 'dart:io';

import 'package:cat_poe/services/api_service.dart';
import 'package:cat_poe/utils/user_facing_error.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

void main() {
  group('userFacingError', () {
    test('dropped connection maps to a plain network message', () {
      // Exactly the error behind the field-reported screenshot.
      final e = http.ClientException(
        'Connection closed before full header was received',
        Uri.parse('https://poe.catcoin.in/auth/login'),
      );
      expect(isTransientNetworkError(e), isTrue);
      expect(userFacingError(e), kNetworkErrorMessage);
      expect(userFacingError(e), isNot(contains('ClientException')));
    });

    test('socket, TLS and timeout errors are treated as network errors', () {
      for (final e in <Object>[
        const SocketException('Network is unreachable'),
        const HandshakeException('bad record mac'),
        TimeoutException('slow'),
      ]) {
        expect(isTransientNetworkError(e), isTrue, reason: '$e');
        expect(userFacingError(e), kNetworkErrorMessage);
      }
    });

    test('server messages pass through unchanged (screens match on them)', () {
      final e = ApiHttpException(statusCode: 403, message: 'Email not verified');
      expect(isTransientNetworkError(e), isFalse);
      expect(userFacingError(e), 'Email not verified');
    });

    test('unknown errors never show raw exception text', () {
      expect(userFacingError(StateError('internal detail')),
          'Something went wrong. Please try again.');
    });
  });
}
