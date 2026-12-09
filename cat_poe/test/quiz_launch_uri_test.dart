import 'package:flutter_test/flutter_test.dart';
import 'package:cat_poe/services/quiz_service.dart';

void main() {
  group('buildQuizLaunchUri', () {
    test('puts the ticket in the fragment, never the query', () {
      final uri = buildQuizLaunchUri(
        quizUrl: 'https://quiz.example.com/start',
        ticketResponse: {'ticket': 'abc.def-123'},
      );
      expect(uri.toString(), 'https://quiz.example.com/start#t=abc.def-123');
      expect(uri.query, isEmpty);
    });

    test('keeps existing query parameters and encodes the ticket', () {
      final uri = buildQuizLaunchUri(
        quizUrl: 'https://quiz.example.com/start?quiz=7',
        ticketResponse: {'ticket': 'a+b/c=&x'},
      );
      expect(uri.queryParameters, {'quiz': '7'});
      expect(uri.fragment, 't=a%2Bb%2Fc%3D%26x');
    });

    test('rejects a response without a usable ticket', () {
      for (final body in <Object?>[
        null,
        'ok',
        <String, dynamic>{},
        {'ticket': ''},
        {'ticket': '   '},
        {'ticket': 42},
      ]) {
        expect(
          () => buildQuizLaunchUri(
            quizUrl: 'https://quiz.example.com',
            ticketResponse: body,
          ),
          throwsFormatException,
          reason: '$body',
        );
      }
    });

    test('rejects non-https quiz URLs unless insecure is allowed', () {
      for (final url in [
        'http://quiz.example.com',
        'javascript:alert(1)',
        'quiz.example.com/start',
        'https:///start',
        '',
      ]) {
        expect(
          () => buildQuizLaunchUri(
            quizUrl: url,
            ticketResponse: {'ticket': 't'},
          ),
          throwsFormatException,
          reason: url,
        );
      }
      final local = buildQuizLaunchUri(
        quizUrl: 'http://127.0.0.1:3000/start',
        ticketResponse: {'ticket': 't'},
        allowInsecure: true,
      );
      expect(local.toString(), 'http://127.0.0.1:3000/start#t=t');
    });
  });
}
