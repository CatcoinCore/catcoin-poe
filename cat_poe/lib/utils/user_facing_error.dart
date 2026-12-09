import 'dart:async';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../services/api_service.dart';

/// Shown when the request never got a usable answer from the server.
const String kNetworkErrorMessage =
    "Couldn't reach the server. Check your internet connection and try again.";

/// True for failures where the request may never have reached the server, or
/// the reply was lost on the way: dropped mobile connections, resets, TLS
/// errors mid-stream, timeouts. Retrying once is reasonable for these.
///
/// Example from the field: `ClientException: Connection closed before full
/// header was received` — the connection dropped before any reply arrived.
bool isTransientNetworkError(Object e) =>
    e is http.ClientException ||
    e is SocketException ||
    e is TlsException ||
    e is HttpException ||
    e is TimeoutException;

/// Converts any error into text that is safe to show a user.
///
/// Server errors keep their (already readable) message so callers can still
/// react to specific ones such as "Email not verified". Everything else maps to
/// a plain sentence: raw exception text like `ClientException: ...` or a JSON
/// field-error list must never reach the screen.
String userFacingError(Object e) {
  if (e is ApiHttpException) return e.message;
  if (e is ApiTransientBackendException) return e.message;
  if (e is SocialIdChangeRequiresConfirmationException) return e.message;
  if (isTransientNetworkError(e)) return kNetworkErrorMessage;
  if (e is FormatException) {
    return 'Unexpected response from the server. Please try again.';
  }
  return 'Something went wrong. Please try again.';
}
