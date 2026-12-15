"""Time-weighted scoring for the members-only quiz.

A correct answer earns the question's weight multiplied by a time factor:
full marks up to ``full_score_seconds``, then a straight line down to
``min_factor`` at ``time_limit_seconds``. Wrong, skipped and timed-out
questions earn nothing.
"""

from __future__ import annotations


def time_factor(
    seconds: float,
    *,
    full_score_seconds: float,
    time_limit_seconds: float,
    min_factor: float,
) -> float:
    """Multiplier in [min_factor, 1.0] for an answer given after ``seconds``."""
    if seconds <= full_score_seconds:
        return 1.0
    if seconds >= time_limit_seconds or time_limit_seconds <= full_score_seconds:
        return min_factor
    progress = (seconds - full_score_seconds) / (time_limit_seconds - full_score_seconds)
    return 1.0 - (1.0 - min_factor) * progress


def question_score(
    *,
    correct: bool,
    weight: float,
    seconds: float,
    full_score_seconds: float,
    time_limit_seconds: float,
    min_factor: float,
) -> float:
    """Points earned for one question, rounded to 3 decimals."""
    if not correct:
        return 0.0
    factor = time_factor(
        seconds,
        full_score_seconds=full_score_seconds,
        time_limit_seconds=time_limit_seconds,
        min_factor=min_factor,
    )
    return round(weight * factor, 3)
