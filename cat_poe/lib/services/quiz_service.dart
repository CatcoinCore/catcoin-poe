import 'package:flutter/foundation.dart';

import '../config/app_config.dart';
import 'api_service.dart';
import 'logger_service.dart';

/// Builds the URL that opens the external quiz for one member.
///
/// [ticketResponse] is the body of `POST /v1/quiz/ticket`:
/// `{ "ticket": "<opaque, short-lived, single-use>" }`.
///
/// The ticket goes in the URL **fragment** (`#t=...`), not the query string, so
/// it is never sent to the quiz server in the request line, and stays out of
/// access logs and `Referer` headers. The quiz page reads it in the browser and
/// posts it to its own server, which redeems it with the Catcoin backend.
///
/// Throws [FormatException] when the response has no ticket or [quizUrl] is not
/// an absolute `https` URL (`http` is accepted only when [allowInsecure]).
Uri buildQuizLaunchUri({
  required String quizUrl,
  required Object? ticketResponse,
  bool allowInsecure = false,
}) {
  final ticket = ticketResponse is Map ? ticketResponse['ticket'] : null;
  if (ticket is! String || ticket.trim().isEmpty) {
    throw const FormatException('Quiz ticket missing from response');
  }

  final base = Uri.tryParse(quizUrl.trim());
  final schemeOk = base != null &&
      (base.scheme == 'https' || (allowInsecure && base.scheme == 'http'));
  if (base == null || !schemeOk || base.host.isEmpty) {
    throw const FormatException('Quiz URL is not a valid https URL');
  }

  return base.replace(fragment: 't=${Uri.encodeQueryComponent(ticket.trim())}');
}

/// Entry point to the external quiz for registered members.
///
/// The app never hands its own access/refresh tokens to the quiz. It asks the
/// backend for a one-time ticket and opens the quiz with only that.
class QuizService {
  QuizService(this._apiService);

  final ApiService _apiService;

  /// Requests a ticket for the signed-in member and returns the URL to open.
  ///
  /// The backend decides eligibility (verified email, attempts left) and
  /// answers with a readable error otherwise, surfaced as [ApiHttpException].
  Future<Uri> requestLaunchUri() async {
    final response = await _apiService.post('/v1/quiz/ticket');
    try {
      return buildQuizLaunchUri(
        quizUrl: AppConfig.quizUrl,
        ticketResponse: response,
        allowInsecure: kDebugMode,
      );
    } on FormatException catch (e) {
      // Never log the response: it holds the ticket.
      LoggerService.error('Quiz launch URL could not be built: ${e.message}');
      rethrow;
    }
  }
}
