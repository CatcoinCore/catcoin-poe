import 'package:flutter_test/flutter_test.dart';
import 'package:cat_poe/services/api_service.dart';

void main() {
  group('throwApiFailureForStatusAndBody', () {
    test('409 SOCIAL_ID_CHANGE_REQUIRES_CONFIRMATION uses backend message', () {
      expect(
        () => throwApiFailureForStatusAndBody(
          409,
          '{"detail":{"error_code":"SOCIAL_ID_CHANGE_REQUIRES_CONFIRMATION",'
              '"platforms":["discord"],"user_message":"Please confirm."}}',
        ),
        throwsA(
          isA<SocialIdChangeRequiresConfirmationException>().having(
            (e) => e.platforms,
            'platforms',
            ['discord'],
          ).having(
            (e) => e.message,
            'message',
            'Please confirm.',
          ),
        ),
      );
    });

    test('409 SOCIAL_ID_CHANGE_REQUIRES_CONFIRMATION falls back to default copy',
        () {
      expect(
        () => throwApiFailureForStatusAndBody(
          409,
          '{"detail":{"error_code":"SOCIAL_ID_CHANGE_REQUIRES_CONFIRMATION",'
              '"platforms":[]}}',
        ),
        throwsA(
          isA<SocialIdChangeRequiresConfirmationException>().having(
            (e) => e.message,
            'message',
            contains('new ID is verified'),
          ),
        ),
      );
    });

    test('non-409 with detail string becomes ApiHttpException message', () {
      expect(
        () => throwApiFailureForStatusAndBody(
          400,
          '{"detail":"bad request"}',
        ),
        throwsA(
          isA<ApiHttpException>()
              .having((e) => e.statusCode, 'status', 400)
              .having((e) => e.message, 'message', 'bad request'),
        ),
      );
    });

    test('422 missing-field list is readable, never raw JSON', () {
      // Exactly the body behind the field-reported screenshot.
      expect(
        () => throwApiFailureForStatusAndBody(
          422,
          '{"detail":[{"type":"missing","loc":["body","username"],'
              '"msg":"Field required","input":null},{"type":"missing",'
              '"loc":["body","password"],"msg":"Field required","input":null}]}',
        ),
        throwsA(
          isA<ApiHttpException>()
              .having((e) => e.statusCode, 'status', 422)
              .having((e) => e.message, 'message',
                  'Please fill in all required fields.')
              .having((e) => e.message, 'no JSON', isNot(contains('{'))),
        ),
      );
    });

    test('422 other validation errors use their msg text', () {
      expect(
        () => throwApiFailureForStatusAndBody(
          422,
          '{"detail":[{"type":"value_error","loc":["body","email"],'
              '"msg":"value is not a valid email address"}]}',
        ),
        throwsA(isA<ApiHttpException>().having((e) => e.message, 'message',
            'value is not a valid email address')),
      );
    });

    test('object detail without a message never leaks JSON', () {
      expect(
        () => throwApiFailureForStatusAndBody(400, '{"detail":{"code":"X"}}'),
        throwsA(isA<ApiHttpException>()
            .having((e) => e.message, 'message', isNot(contains('{')))),
      );
    });

    test('invalid JSON uses generic message', () {
      expect(
        () => throwApiFailureForStatusAndBody(503, 'not json'),
        throwsA(
          isA<ApiHttpException>()
              .having((e) => e.statusCode, 'status', 503)
              .having((e) => e.message, 'message', contains('503')),
        ),
      );
    });
  });
}
