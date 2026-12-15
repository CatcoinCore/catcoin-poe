"""Members-only quiz, played in the external quiz app.

Flow
----
1. The mobile app (signed-in member) calls ``POST /v1/quiz/ticket`` and opens
   the quiz app with the one-time ticket in the URL fragment.
2. The quiz app trades the ticket for a quiz session (``POST /v1/quiz/session``).
   It never sees the member's password, email or API tokens.
3. Questions are served one at a time. The clock for a question runs from the
   moment this server sends it until the answer arrives, so the time used for
   scoring cannot be altered by the browser.
4. A question can be skipped, and is skipped automatically when its time runs
   out. Once every question has been seen, the member reviews the unanswered
   ones and may reopen any of them (time spent adds up across visits) before
   submitting. Nothing is final until ``POST /v1/quiz/submit``.
5. Correct answers never leave the server; options are shuffled per attempt.

Each member gets one attempt. Scoring lives in ``services/quiz_scoring.py``.
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

import auth
import database
import models
import schemas
from config import settings
from services.quiz_scoring import question_score

router = APIRouter(prefix="/v1", tags=["quiz"])

PENDING = "PENDING"
CORRECT = "CORRECT"
WRONG = "WRONG"
SKIPPED = "SKIPPED"
TIMED_OUT = "TIMED_OUT"

_INVALID_LINK = "This quiz link is no longer valid. Open the quiz again from the Catcoin app."
_ALREADY_TAKEN = "You have already taken the quiz."
_NOT_AVAILABLE = "The quiz is not available yet. Please try again later."

_rng = secrets.SystemRandom()


def _now() -> datetime:
    """Naive UTC, matching the rest of the schema. Patched in tests."""
    return datetime.utcnow()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _question_window() -> timedelta:
    """Time limit plus the allowance for network delay."""
    return timedelta(
        seconds=settings.QUIZ_TIME_LIMIT_SECONDS + settings.QUIZ_ANSWER_GRACE_SECONDS
    )


async def _row_at(
    db: AsyncSession, attempt_id: uuid.UUID, position: int
) -> models.QuizAttemptQuestion:
    result = await db.execute(
        select(models.QuizAttemptQuestion).where(
            models.QuizAttemptQuestion.attempt_id == attempt_id,
            models.QuizAttemptQuestion.position == position,
        )
    )
    return result.scalars().one()


def _close_visit(
    row: models.QuizAttemptQuestion, state: str, at: datetime, visit_seconds: float
) -> None:
    """End the current visit to a question without an answer (skip or timeout)."""
    row.status = state
    row.answered_at = at
    row.time_ms = (row.time_ms or 0) + int(max(visit_seconds, 0.0) * 1000)
    row.served_at = None
    row.score = 0.0


def _finish(attempt: models.QuizAttempt, at: datetime) -> None:
    attempt.open_position = None
    attempt.finished_at = at


async def _settle(db: AsyncSession, attempt: models.QuizAttempt, now: datetime) -> None:
    """Close whatever has run out of time: the open question, or the whole attempt."""
    if attempt.finished_at is not None:
        return

    open_row = None
    if attempt.open_position is not None:
        open_row = await _row_at(db, attempt.id, attempt.open_position)

    # Whole-attempt cap, counted from the first question: an abandoned quiz
    # cannot stay open forever. Whatever was answered by then is the result.
    if attempt.deadline_at is not None and now > attempt.deadline_at:
        if open_row is not None:
            used = (attempt.deadline_at - open_row.served_at).total_seconds()
            _close_visit(
                open_row,
                TIMED_OUT,
                attempt.deadline_at,
                min(used, settings.QUIZ_TIME_LIMIT_SECONDS),
            )
        _finish(attempt, attempt.deadline_at)
        return

    if open_row is not None and now > open_row.served_at + _question_window():
        _close_visit(
            open_row,
            TIMED_OUT,
            open_row.served_at + _question_window(),
            settings.QUIZ_TIME_LIMIT_SECONDS,
        )
        attempt.open_position = None


async def _next_unseen(
    db: AsyncSession, attempt: models.QuizAttempt
) -> Optional[models.QuizAttemptQuestion]:
    result = await db.execute(
        select(models.QuizAttemptQuestion)
        .where(
            models.QuizAttemptQuestion.attempt_id == attempt.id,
            models.QuizAttemptQuestion.status == PENDING,
        )
        .order_by(models.QuizAttemptQuestion.position)
        .limit(1)
    )
    return result.scalars().first()


def _open(attempt: models.QuizAttempt, row: models.QuizAttemptQuestion, now: datetime) -> None:
    """Put a question on the clock."""
    row.served_at = now
    attempt.open_position = row.position
    if attempt.deadline_at is None:
        # Room for one full pass plus one more look at every question.
        attempt.deadline_at = now + 2 * attempt.total_questions * _question_window()


async def _question_payload(
    db: AsyncSession,
    attempt: models.QuizAttempt,
    row: models.QuizAttemptQuestion,
    now: datetime,
) -> dict:
    question = await db.get(models.QuizQuestion, row.question_id)
    limit_ms = settings.QUIZ_TIME_LIMIT_SECONDS * 1000
    elapsed_ms = int((now - row.served_at).total_seconds() * 1000)
    return {
        "position": row.position,
        "total": attempt.total_questions,
        "text": question.text,
        "options": [question.options[i] for i in row.option_order],
        "time_limit_ms": limit_ms,
        "remaining_ms": max(0, limit_ms - elapsed_ms),
        # Time already spent on earlier visits; it counts towards the score.
        "time_used_ms": row.time_ms or 0,
        "revisit": row.status != PENDING,
    }


async def _rows(db: AsyncSession, attempt: models.QuizAttempt) -> list:
    result = await db.execute(
        select(models.QuizAttemptQuestion)
        .where(models.QuizAttemptQuestion.attempt_id == attempt.id)
        .order_by(models.QuizAttemptQuestion.position)
    )
    return list(result.scalars().all())


async def _result(db: AsyncSession, attempt: models.QuizAttempt) -> dict:
    rows = await _rows(db, attempt)

    def count(*states: str) -> int:
        return sum(1 for r in rows if r.status in states)

    return {
        "score": round(attempt.score, 3),
        "max_score": round(attempt.max_score, 3),
        "total": attempt.total_questions,
        "correct": count(CORRECT),
        "wrong": count(WRONG),
        # Never reached counts as skipped.
        "skipped": count(SKIPPED, PENDING),
        "timed_out": count(TIMED_OUT),
        "total_time_ms": sum(r.time_ms or 0 for r in rows),
        "questions": [
            {
                "position": r.position,
                "status": SKIPPED if r.status == PENDING else r.status,
                "time_ms": r.time_ms or 0,
                "weight": r.weight,
                "score": round(r.score, 3),
            }
            for r in rows
        ],
    }


async def _state(db: AsyncSession, attempt: models.QuizAttempt, now: datetime) -> dict:
    """Where the member is: on a question, reviewing skipped ones, or finished.

    Serves the next unseen question automatically. Once every question has been
    seen, the member is in review until they submit.
    """
    state = {"phase": "finished", "question": None, "review": None, "result": None}
    if attempt.finished_at is not None:
        state["result"] = await _result(db, attempt)
        return state

    row = None
    if attempt.open_position is not None:
        row = await _row_at(db, attempt.id, attempt.open_position)
    else:
        row = await _next_unseen(db, attempt)
        if row is not None:
            _open(attempt, row, now)
    if row is not None:
        state["phase"] = "question"
        state["question"] = await _question_payload(db, attempt, row, now)
        return state

    rows = await _rows(db, attempt)
    state["phase"] = "review"
    state["review"] = {
        "total": attempt.total_questions,
        "answered": sum(1 for r in rows if r.status in (CORRECT, WRONG)),
        "unanswered": [
            {"position": r.position, "status": r.status, "time_used_ms": r.time_ms or 0}
            for r in rows
            if r.status in (SKIPPED, TIMED_OUT)
        ],
    }
    return state


async def _attempt_for_user(
    db: AsyncSession, user_id: uuid.UUID
) -> Optional[models.QuizAttempt]:
    result = await db.execute(
        select(models.QuizAttempt)
        .where(models.QuizAttempt.user_id == user_id)
        .with_for_update()
    )
    return result.scalars().first()


async def get_quiz_attempt(
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(database.get_db),
) -> models.QuizAttempt:
    """Resolve ``Authorization: Bearer <quiz session token>`` to its attempt.

    The row is locked for the rest of the request so two answers to the same
    question cannot both be scored.
    """
    invalid = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Your quiz session has ended. Open the quiz again from the Catcoin app.",
    )
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise invalid
    result = await db.execute(
        select(models.QuizAttempt)
        .where(models.QuizAttempt.session_token_hash == _hash(token.strip()))
        .with_for_update()
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise invalid
    return attempt


# --- Member: ticket (called by the mobile app) ---


@router.post("/quiz/ticket", response_model=schemas.QuizTicketResponse)
async def create_quiz_ticket(
    user: models.User = Depends(auth.get_current_user),
    db: AsyncSession = Depends(database.get_db),
):
    """Issue a short-lived, single-use ticket for the signed-in member."""
    if user.is_deleted:
        raise HTTPException(status_code=403, detail="This account cannot take the quiz.")
    if not user.email_verified:
        raise HTTPException(
            status_code=403, detail="Verify your email address to take the quiz."
        )

    now = _now()
    attempt = await _attempt_for_user(db, user.id)
    if attempt is not None:
        await _settle(db, attempt, now)
        if attempt.finished_at is not None:
            await db.commit()
            raise HTTPException(status_code=409, detail=_ALREADY_TAKEN)
    else:
        active = await db.scalar(
            select(func.count())
            .select_from(models.QuizQuestion)
            .where(models.QuizQuestion.is_active == True)  # noqa: E712
        )
        if (active or 0) < settings.QUIZ_QUESTION_COUNT:
            raise HTTPException(status_code=503, detail=_NOT_AVAILABLE)

    ticket = secrets.token_urlsafe(32)
    db.add(
        models.QuizTicket(
            user_id=user.id,
            token_hash=_hash(ticket),
            expires_at=now + timedelta(seconds=settings.QUIZ_TICKET_TTL_SECONDS),
        )
    )
    await db.commit()
    return {"ticket": ticket, "expires_in": settings.QUIZ_TICKET_TTL_SECONDS}


# --- Quiz app: session, questions, answers, submit ---


@router.post("/quiz/session", response_model=schemas.QuizSessionResponse)
async def start_quiz_session(
    body: schemas.QuizSessionRequest,
    db: AsyncSession = Depends(database.get_db),
):
    """Trade a ticket for a quiz session; draws the questions on first use."""
    now = _now()
    result = await db.execute(
        select(models.QuizTicket)
        .where(models.QuizTicket.token_hash == _hash(body.ticket))
        .with_for_update()
    )
    ticket = result.scalars().first()
    if ticket is None or ticket.used_at is not None or ticket.expires_at < now:
        raise HTTPException(status_code=401, detail=_INVALID_LINK)
    ticket.used_at = now

    session_token = secrets.token_urlsafe(32)
    attempt = await _attempt_for_user(db, ticket.user_id)
    if attempt is not None:
        await _settle(db, attempt, now)
        if attempt.finished_at is not None:
            await db.commit()
            raise HTTPException(status_code=409, detail=_ALREADY_TAKEN)
        # Resuming: the newest session replaces any earlier one.
        attempt.session_token_hash = _hash(session_token)
    else:
        drawn = await db.execute(
            select(models.QuizQuestion)
            .where(models.QuizQuestion.is_active == True)  # noqa: E712
            .order_by(func.random())
            .limit(settings.QUIZ_QUESTION_COUNT)
        )
        questions = drawn.scalars().all()
        if len(questions) < settings.QUIZ_QUESTION_COUNT:
            raise HTTPException(status_code=503, detail=_NOT_AVAILABLE)

        attempt = models.QuizAttempt(
            user_id=ticket.user_id,
            session_token_hash=_hash(session_token),
            total_questions=len(questions),
            score=0.0,
            max_score=sum(q.weight for q in questions),
            started_at=now,
        )
        db.add(attempt)
        try:
            await db.flush()
        except IntegrityError:
            # Two tickets for the same member raced; the other one won.
            await db.rollback()
            raise HTTPException(
                status_code=409,
                detail="The quiz is already open in another window.",
            )
        for position, question in enumerate(questions):
            order = list(range(len(question.options)))
            _rng.shuffle(order)
            db.add(
                models.QuizAttemptQuestion(
                    attempt_id=attempt.id,
                    question_id=question.id,
                    position=position,
                    option_order=order,
                    weight=question.weight,
                    status=PENDING,
                    time_ms=0,
                    score=0.0,
                )
            )

    await db.commit()
    return {
        "session_token": session_token,
        "total": attempt.total_questions,
        "started": attempt.deadline_at is not None,
        "time_limit_seconds": settings.QUIZ_TIME_LIMIT_SECONDS,
        "full_score_seconds": settings.QUIZ_FULL_SCORE_SECONDS,
    }


@router.get("/quiz/state", response_model=schemas.QuizStateResponse)
async def get_quiz_state(
    attempt: models.QuizAttempt = Depends(get_quiz_attempt),
    db: AsyncSession = Depends(database.get_db),
):
    """Current question (starting its clock if new), the review list, or the result.

    Reloading does not restart the clock: ``remaining_ms`` keeps counting from
    the moment the question was sent.
    """
    now = _now()
    await _settle(db, attempt, now)
    state = await _state(db, attempt, now)
    await db.commit()
    return state


@router.post("/quiz/answer", response_model=schemas.QuizStateResponse)
async def answer_quiz_question(
    body: schemas.QuizAnswerRequest,
    attempt: models.QuizAttempt = Depends(get_quiz_attempt),
    db: AsyncSession = Depends(database.get_db),
):
    """Answer or skip (``selected_option: null``) the open question.

    A skipped question can be reopened from the review list before submitting.
    Returns the next unseen question, already on the clock, or the review list.
    """
    now = _now()
    await _settle(db, attempt, now)
    if attempt.finished_at is not None:
        state = await _state(db, attempt, now)
        await db.commit()
        return state
    if attempt.open_position is None or attempt.open_position != body.position:
        # Usually the time ran out just before the answer arrived.
        await db.commit()
        raise HTTPException(status_code=409, detail="That question is no longer open.")

    row = await _row_at(db, attempt.id, attempt.open_position)
    elapsed = max((now - row.served_at).total_seconds(), 0.0)
    visit_seconds = min(elapsed, float(settings.QUIZ_TIME_LIMIT_SECONDS))

    if body.selected_option is None:
        # The quiz app sends a skip by itself when the countdown reaches zero.
        ran_out = elapsed >= settings.QUIZ_TIME_LIMIT_SECONDS
        _close_visit(row, TIMED_OUT if ran_out else SKIPPED, now, visit_seconds)
    else:
        if body.selected_option >= len(row.option_order):
            raise HTTPException(status_code=422, detail="Unknown option.")
        question = await db.get(models.QuizQuestion, row.question_id)
        chosen = row.option_order[body.selected_option]
        correct = chosen == question.correct_index
        # Time from every visit to this question counts.
        total_ms = (row.time_ms or 0) + int(visit_seconds * 1000)
        row.selected_index = chosen
        row.status = CORRECT if correct else WRONG
        row.answered_at = now
        row.time_ms = total_ms
        row.served_at = None
        row.score = question_score(
            correct=correct,
            weight=row.weight,
            seconds=total_ms / 1000,
            full_score_seconds=settings.QUIZ_FULL_SCORE_SECONDS,
            time_limit_seconds=settings.QUIZ_TIME_LIMIT_SECONDS,
            min_factor=settings.QUIZ_MIN_TIME_FACTOR,
        )
        attempt.score = (attempt.score or 0.0) + row.score

    attempt.open_position = None
    await db.flush()
    state = await _state(db, attempt, now)
    await db.commit()
    return state


@router.post("/quiz/open", response_model=schemas.QuizStateResponse)
async def reopen_quiz_question(
    body: schemas.QuizOpenRequest,
    attempt: models.QuizAttempt = Depends(get_quiz_attempt),
    db: AsyncSession = Depends(database.get_db),
):
    """Reopen a skipped or timed-out question from the review list."""
    now = _now()
    await _settle(db, attempt, now)
    if attempt.finished_at is None and attempt.open_position is None:
        if await _next_unseen(db, attempt) is None:
            if body.position >= attempt.total_questions:
                raise HTTPException(status_code=404, detail="Question not found")
            row = await _row_at(db, attempt.id, body.position)
            if row.status not in (SKIPPED, TIMED_OUT):
                await db.commit()
                raise HTTPException(
                    status_code=409, detail="That question has already been answered."
                )
            _open(attempt, row, now)
            await db.flush()
    # Otherwise (a question is open, some are unseen, or finished) just report
    # where the member actually is.
    state = await _state(db, attempt, now)
    await db.commit()
    return state


@router.post("/quiz/submit", response_model=schemas.QuizStateResponse)
async def submit_quiz(
    attempt: models.QuizAttempt = Depends(get_quiz_attempt),
    db: AsyncSession = Depends(database.get_db),
):
    """Finish the quiz. Anything still unanswered scores nothing. Cannot be undone."""
    now = _now()
    await _settle(db, attempt, now)
    if attempt.finished_at is None:
        if attempt.open_position is not None:
            row = await _row_at(db, attempt.id, attempt.open_position)
            used = min(
                (now - row.served_at).total_seconds(),
                float(settings.QUIZ_TIME_LIMIT_SECONDS),
            )
            _close_visit(row, SKIPPED, now, used)
        _finish(attempt, now)
        await db.flush()
    state = await _state(db, attempt, now)
    await db.commit()
    return state


# --- Admin: question bank and results ---


async def _question_or_404(db: AsyncSession, question_id: uuid.UUID) -> models.QuizQuestion:
    question = await db.get(models.QuizQuestion, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="Question not found")
    return question


async def _is_used(db: AsyncSession, question_id: uuid.UUID) -> bool:
    used = await db.scalar(
        select(func.count())
        .select_from(models.QuizAttemptQuestion)
        .where(models.QuizAttemptQuestion.question_id == question_id)
    )
    return bool(used)


@router.get("/admin/quiz/questions", response_model=schemas.QuizQuestionListResponse)
async def admin_list_quiz_questions(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    active_only: bool = False,
    _: models.User = Depends(auth.require_admin),
    db: AsyncSession = Depends(database.get_db),
):
    query = select(models.QuizQuestion)
    counter = select(func.count()).select_from(models.QuizQuestion)
    if active_only:
        query = query.where(models.QuizQuestion.is_active == True)  # noqa: E712
        counter = counter.where(models.QuizQuestion.is_active == True)  # noqa: E712
    result = await db.execute(
        query.order_by(models.QuizQuestion.created_at, models.QuizQuestion.id)
        .limit(limit)
        .offset(offset)
    )
    active = await db.scalar(
        select(func.count())
        .select_from(models.QuizQuestion)
        .where(models.QuizQuestion.is_active == True)  # noqa: E712
    )
    return {
        "total": await db.scalar(counter) or 0,
        "active": active or 0,
        "required": settings.QUIZ_QUESTION_COUNT,
        "items": result.scalars().all(),
    }


@router.post(
    "/admin/quiz/questions",
    response_model=schemas.QuizQuestionAdminResponse,
    status_code=status.HTTP_201_CREATED,
)
async def admin_create_quiz_question(
    body: schemas.QuizQuestionCreate,
    _: models.User = Depends(auth.require_admin),
    db: AsyncSession = Depends(database.get_db),
):
    question = models.QuizQuestion(**body.model_dump())
    db.add(question)
    await db.commit()
    await db.refresh(question)
    return question


@router.post(
    "/admin/quiz/questions/bulk",
    response_model=schemas.QuizQuestionBulkResponse,
    status_code=status.HTTP_201_CREATED,
)
async def admin_bulk_create_quiz_questions(
    body: schemas.QuizQuestionBulkCreate,
    _: models.User = Depends(auth.require_admin),
    db: AsyncSession = Depends(database.get_db),
):
    """Create many questions at once; nothing is saved if any one is invalid."""
    db.add_all(models.QuizQuestion(**q.model_dump()) for q in body.questions)
    await db.commit()
    return {"created": len(body.questions)}


@router.put(
    "/admin/quiz/questions/{question_id}",
    response_model=schemas.QuizQuestionAdminResponse,
)
async def admin_update_quiz_question(
    question_id: uuid.UUID,
    body: schemas.QuizQuestionUpdate,
    _: models.User = Depends(auth.require_admin),
    db: AsyncSession = Depends(database.get_db),
):
    question = await _question_or_404(db, question_id)
    changes = body.model_dump(exclude_unset=True)

    changes_answers = ("options" in changes and changes["options"] != question.options) or (
        "correct_index" in changes and changes["correct_index"] != question.correct_index
    )
    if changes_answers and await _is_used(db, question_id):
        raise HTTPException(
            status_code=409,
            detail=(
                "This question has already been used in a quiz, so its options "
                "and correct answer cannot change. Deactivate it and create a new one."
            ),
        )

    options = changes.get("options", question.options)
    correct_index = changes.get("correct_index", question.correct_index)
    if correct_index >= len(options):
        raise HTTPException(
            status_code=422, detail="correct_index must point at one of the options."
        )

    for field, value in changes.items():
        setattr(question, field, value)
    await db.commit()
    await db.refresh(question)
    return question


@router.delete("/admin/quiz/questions/{question_id}")
async def admin_delete_quiz_question(
    question_id: uuid.UUID,
    _: models.User = Depends(auth.require_admin),
    db: AsyncSession = Depends(database.get_db),
):
    """Delete an unused question; one already used in a quiz is deactivated instead."""
    question = await _question_or_404(db, question_id)
    if await _is_used(db, question_id):
        question.is_active = False
        await db.commit()
        return {"deleted": False, "deactivated": True}
    await db.delete(question)
    await db.commit()
    return {"deleted": True, "deactivated": False}


@router.get("/admin/quiz/results", response_model=schemas.QuizAdminResultsResponse)
async def admin_list_quiz_results(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: models.User = Depends(auth.require_admin),
    db: AsyncSession = Depends(database.get_db),
):
    """Attempts ranked by score, then by least time taken."""
    now = _now()
    # Close abandoned attempts whose overall time has run out.
    stale = await db.execute(
        select(models.QuizAttempt)
        .where(
            models.QuizAttempt.finished_at == None,  # noqa: E711
            models.QuizAttempt.deadline_at != None,  # noqa: E711
            models.QuizAttempt.deadline_at < now,
        )
        .with_for_update(skip_locked=True)
    )
    for attempt in stale.scalars().all():
        await _settle(db, attempt, now)
    await db.commit()

    aq = models.QuizAttemptQuestion
    total_time = func.coalesce(func.sum(aq.time_ms), 0)
    correct = func.coalesce(func.sum(case((aq.status == CORRECT, 1), else_=0)), 0)
    answered = func.coalesce(
        func.sum(case((aq.status.in_((CORRECT, WRONG)), 1), else_=0)), 0
    )
    result = await db.execute(
        select(
            models.QuizAttempt,
            models.User.username,
            models.User.display_name,
            total_time.label("total_time_ms"),
            correct.label("correct"),
            answered.label("answered"),
        )
        .join(models.User, models.User.id == models.QuizAttempt.user_id)
        .outerjoin(aq, aq.attempt_id == models.QuizAttempt.id)
        .group_by(models.QuizAttempt.id, models.User.username, models.User.display_name)
        .order_by(models.QuizAttempt.score.desc(), total_time.asc(), models.QuizAttempt.id)
        .limit(limit)
        .offset(offset)
    )
    items = [
        {
            "user_id": str(attempt.user_id),
            "username": username,
            "display_name": display_name,
            "score": round(attempt.score, 3),
            "max_score": round(attempt.max_score, 3),
            "correct": int(n_correct),
            "answered": int(n_answered),
            "total": attempt.total_questions,
            "total_time_ms": int(time_ms),
            "started_at": attempt.started_at,
            "finished_at": attempt.finished_at,
        }
        for attempt, username, display_name, time_ms, n_correct, n_answered in result.all()
    ]
    total = await db.scalar(select(func.count()).select_from(models.QuizAttempt))
    return {"total": total or 0, "items": items}
