import 'package:flutter/material.dart';
import 'package:cat_poe/l10n/app_localizations.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/api_service.dart';
import '../services/quiz_service.dart';
import '../utils/user_facing_error.dart';

/// "Take the quiz" entry for registered members.
///
/// Tapping the button asks the backend for a one-time ticket and opens the
/// external quiz in the browser. See [QuizService].
class QuizCard extends StatefulWidget {
  const QuizCard({super.key, this.service});

  /// Injectable for tests; defaults to a service on the shared API client.
  final QuizService? service;

  @override
  State<QuizCard> createState() => _QuizCardState();
}

class _QuizCardState extends State<QuizCard> {
  late final QuizService _service = widget.service ?? QuizService(ApiService());
  bool _isOpening = false;

  Future<void> _openQuiz() async {
    setState(() => _isOpening = true);
    String? error;
    try {
      final uri = await _service.requestLaunchUri();
      final opened = await launchUrl(uri, mode: LaunchMode.externalApplication);
      if (!opened && mounted) {
        error = AppLocalizations.of(context).quizOpenFailed;
      }
    } on FormatException {
      if (mounted) error = AppLocalizations.of(context).quizOpenFailed;
    } catch (e) {
      // Backend explains ineligibility (unverified email, already attempted).
      error = userFacingError(e);
    }
    if (!mounted) return;
    setState(() => _isOpening = false);
    if (error != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(error), backgroundColor: Colors.red),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = AppLocalizations.of(context);
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Card(
      margin: const EdgeInsets.only(bottom: 16),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.quiz, size: 32, color: Colors.orange),
                const SizedBox(width: 16),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        l.quizTitle,
                        style: const TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      Text(
                        l.quizDescription,
                        style: TextStyle(
                          color: isDark ? Colors.grey[400] : Colors.grey[600],
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 16),
            Align(
              alignment: AlignmentDirectional.centerEnd,
              child: ElevatedButton(
                onPressed: _isOpening ? null : _openQuiz,
                child: _isOpening
                    ? const SizedBox(
                        width: 20,
                        height: 20,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Text(l.quizBtnStart),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
