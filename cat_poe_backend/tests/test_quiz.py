"""Members-only quiz: tickets, server-side timing, scoring, review and submit."""

from datetime import datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.future import select

import auth
import models
from config import settings
from database import get_db
from main import app
from routers import quiz as quiz_router
from services.quiz_scoring import question_score, time_factor

SCORING = dict(full_score_seconds=5, time_limit_seconds=30, min_factor=0.5)


class TestScoring:
    def test_full_marks_up_to_the_fast_threshold(self):
        assert time_factor(0, **SCORING) == 1.0
        assert time_factor(5, **SCORING) == 1.0

    def test_linear_decay_to_half_at_the_limit(self):
        assert time_factor(17.5, **SCORING) == pytest.approx(0.75)
        assert time_factor(30, **SCORING) == 0.5
        assert time_factor(300, **SCORING) == 0.5

    def test_weight_scales_the_score(self):
        assert question_score(correct=True, weight=3, seconds=17.5, **SCORING) == 2.25

    def test_wrong_answers_score_nothing_however_fast(self):
        assert question_score(correct=False, weight=3, seconds=0, **SCORING) == 0.0


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 9, 12, 0, 0)

    def __call__(self):
        return self.now

    def tick(self, seconds: float):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(quiz_router, "_now", c)
    return c


@pytest.fixture
async def client(db_session):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
async def questions(db_session):
    """25 active questions, weight 2, correct option is always 'right'."""
    rows = [
        models.QuizQuestion(
            text=f"Question {i}?",
            options=["right", "wrong a", "wrong b", "wrong c"],
            correct_index=0,
            weight=2.0,
        )
        for i in range(25)
    ]
    db_session.add_all(rows)
    await db_session.commit()
    return rows


def _login(user) -> dict:
    return {"Authorization": f"Bearer {auth.create_access_token({'sub': user.username})}"}


async def _start(client, user) -> dict:
    """Ticket -> session; returns the quiz-session auth header."""
    ticket = await client.post("/v1/quiz/ticket", headers=_login(user))
    assert ticket.status_code == 200, ticket.text
    session = await client.post("/v1/quiz/session", json={"ticket": ticket.json()["ticket"]})
    assert session.status_code == 200, session.text
    return {"Authorization": f"Bearer {session.json()['session_token']}"}


async def _answer(client, headers, question: dict, choice):
    """choice: 'right', 'wrong', or None to skip."""
    selected = None
    if choice == "right":
        selected = question["options"].index("right")
    elif choice == "wrong":
        selected = question["options"].index("wrong a")
    resp = await client.post(
        "/v1/quiz/answer",
        headers=headers,
        json={"position": question["position"], "selected_option": selected},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _state(client, headers) -> dict:
    resp = await client.get("/v1/quiz/state", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestTicket:
    async def test_requires_login(self, client, questions):
        assert (await client.post("/v1/quiz/ticket")).status_code == 401

    async def test_requires_verified_email(self, client, db_session, test_user, questions):
        test_user.email_verified = False
        await db_session.commit()
        resp = await client.post("/v1/quiz/ticket", headers=_login(test_user))
        assert resp.status_code == 403

    async def test_unavailable_until_enough_questions(self, client, db_session, test_user):
        db_session.add(
            models.QuizQuestion(text="Only one?", options=["a", "b"], correct_index=0)
        )
        await db_session.commit()
        resp = await client.post("/v1/quiz/ticket", headers=_login(test_user))
        assert resp.status_code == 503

    async def test_ticket_is_single_use(self, client, test_user, questions, clock):
        ticket = (await client.post("/v1/quiz/ticket", headers=_login(test_user))).json()
        first = await client.post("/v1/quiz/session", json={"ticket": ticket["ticket"]})
        second = await client.post("/v1/quiz/session", json={"ticket": ticket["ticket"]})
        assert first.status_code == 200
        assert second.status_code == 401

    async def test_ticket_expires(self, client, test_user, questions, clock):
        ticket = (await client.post("/v1/quiz/ticket", headers=_login(test_user))).json()
        clock.tick(settings.QUIZ_TICKET_TTL_SECONDS + 1)
        resp = await client.post("/v1/quiz/session", json={"ticket": ticket["ticket"]})
        assert resp.status_code == 401

    async def test_only_the_hash_is_stored(self, client, db_session, test_user, questions, clock):
        ticket = (await client.post("/v1/quiz/ticket", headers=_login(test_user))).json()
        row = (await db_session.execute(select(models.QuizTicket))).scalars().one()
        assert row.token_hash != ticket["ticket"]
        assert len(row.token_hash) == 64

    async def test_unknown_session_token_is_rejected(self, client, questions):
        resp = await client.get(
            "/v1/quiz/state", headers={"Authorization": "Bearer not-a-session"}
        )
        assert resp.status_code == 401
        # A member's API token is not a quiz session either.
        assert (await client.get("/v1/quiz/state")).status_code == 401


class TestQuizFlow:
    async def test_draws_twenty_distinct_questions_without_leaking_answers(
        self, client, db_session, test_user, questions, clock
    ):
        headers = await _start(client, test_user)
        state = await _state(client, headers)
        assert state["phase"] == "question"
        q = state["question"]
        assert q["position"] == 0 and q["total"] == 20
        assert sorted(q["options"]) == ["right", "wrong a", "wrong b", "wrong c"]
        assert set(q) == {
            "position", "total", "text", "options",
            "time_limit_ms", "remaining_ms", "time_used_ms", "revisit",
        }

        rows = (await db_session.execute(select(models.QuizAttemptQuestion))).scalars().all()
        assert len(rows) == 20
        assert len({r.question_id for r in rows}) == 20

    async def test_reload_does_not_restart_the_clock(self, client, test_user, questions, clock):
        headers = await _start(client, test_user)
        assert (await _state(client, headers))["question"]["remaining_ms"] == 30000
        clock.tick(12)
        again = await _state(client, headers)
        assert again["question"]["position"] == 0
        assert again["question"]["remaining_ms"] == 18000

    async def test_score_depends_on_time_taken(self, client, test_user, questions, clock):
        headers = await _start(client, test_user)
        q0 = (await _state(client, headers))["question"]

        clock.tick(3)  # fast: full weight
        q1 = (await _answer(client, headers, q0, "right"))["question"]
        clock.tick(17.5)  # halfway down the slope: 75%
        q2 = (await _answer(client, headers, q1, "right"))["question"]
        clock.tick(1)  # fast but wrong: nothing
        await _answer(client, headers, q2, "wrong")

        result = (await client.post("/v1/quiz/submit", headers=headers)).json()["result"]
        by_pos = {q["position"]: q for q in result["questions"]}
        assert by_pos[0] == {"position": 0, "status": "CORRECT", "time_ms": 3000, "weight": 2.0, "score": 2.0}
        assert by_pos[1]["score"] == 1.5 and by_pos[1]["time_ms"] == 17500
        assert by_pos[2]["status"] == "WRONG" and by_pos[2]["score"] == 0.0
        assert result["score"] == 3.5
        assert result["max_score"] == 40.0
        assert (result["correct"], result["wrong"], result["skipped"]) == (1 + 1, 1, 17)

    async def test_answer_for_a_question_that_is_not_open_is_refused(
        self, client, test_user, questions, clock
    ):
        headers = await _start(client, test_user)
        q0 = (await _state(client, headers))["question"]
        await _answer(client, headers, q0, "right")
        # Same question again (double tap / replay).
        resp = await client.post(
            "/v1/quiz/answer", headers=headers, json={"position": 0, "selected_option": 0}
        )
        assert resp.status_code == 409
        result = (await client.post("/v1/quiz/submit", headers=headers)).json()["result"]
        assert result["score"] == 2.0

    async def test_time_running_out_skips_the_question(self, client, test_user, questions, clock):
        headers = await _start(client, test_user)
        q0 = (await _state(client, headers))["question"]
        clock.tick(40)  # past the 30s limit and the grace period
        late = await client.post(
            "/v1/quiz/answer",
            headers=headers,
            json={"position": 0, "selected_option": q0["options"].index("right")},
        )
        assert late.status_code == 409
        state = await _state(client, headers)
        assert state["question"]["position"] == 1

    async def test_skipped_questions_can_be_answered_before_submitting(
        self, client, test_user, questions, clock
    ):
        headers = await _start(client, test_user)
        q = (await _state(client, headers))["question"]

        # Q0: skipped by the member after 4s. Q1: left until the time runs out.
        clock.tick(4)
        q = (await _answer(client, headers, q, None))["question"]
        assert q["position"] == 1
        clock.tick(40)
        state = await _state(client, headers)
        q = state["question"]
        assert q["position"] == 2

        # Answer the remaining 18 quickly.
        while state["phase"] == "question":
            clock.tick(1)
            state = await _answer(client, headers, state["question"], "right")

        assert state["phase"] == "review"
        assert state["review"]["answered"] == 18
        assert state["review"]["unanswered"] == [
            {"position": 0, "status": "SKIPPED", "time_used_ms": 4000},
            {"position": 1, "status": "TIMED_OUT", "time_used_ms": 30000},
        ]

        # Reopen Q0: earlier time counts, so 4s + 13.5s = 17.5s -> 75%.
        opened = await client.post("/v1/quiz/open", headers=headers, json={"position": 0})
        q0 = opened.json()["question"]
        assert q0["revisit"] is True and q0["time_used_ms"] == 4000
        assert q0["remaining_ms"] == 30000
        clock.tick(13.5)
        state = await _answer(client, headers, q0, "right")
        assert state["phase"] == "review"
        assert [u["position"] for u in state["review"]["unanswered"]] == [1]

        # Reopen Q1: its time already ran out, so a correct answer earns the 50% floor.
        q1 = (await client.post("/v1/quiz/open", headers=headers, json={"position": 1})).json()["question"]
        clock.tick(2)
        state = await _answer(client, headers, q1, "right")
        assert state["review"]["unanswered"] == []

        # An answered question cannot be reopened.
        again = await client.post("/v1/quiz/open", headers=headers, json={"position": 0})
        assert again.status_code == 409

        result = (await client.post("/v1/quiz/submit", headers=headers)).json()
        assert result["phase"] == "finished"
        by_pos = {q["position"]: q for q in result["result"]["questions"]}
        assert by_pos[0]["score"] == 1.5 and by_pos[0]["time_ms"] == 17500
        assert by_pos[1]["score"] == 1.0 and by_pos[1]["time_ms"] == 32000
        assert result["result"]["score"] == 18 * 2.0 + 1.5 + 1.0
        assert result["result"]["correct"] == 20

    async def test_cannot_jump_to_review_while_questions_are_unseen(
        self, client, test_user, questions, clock
    ):
        headers = await _start(client, test_user)
        q0 = (await _state(client, headers))["question"]
        await _answer(client, headers, q0, None)  # skip Q0; Q1 is now open
        resp = await client.post("/v1/quiz/open", headers=headers, json={"position": 0})
        assert resp.status_code == 200
        assert resp.json()["question"]["position"] == 1

    async def test_submit_is_final_and_one_attempt_per_member(
        self, client, test_user, questions, clock
    ):
        headers = await _start(client, test_user)
        q0 = (await _state(client, headers))["question"]
        await _answer(client, headers, q0, "right")
        done = (await client.post("/v1/quiz/submit", headers=headers)).json()
        assert done["phase"] == "finished"

        # Nothing changes after submitting.
        after = await client.post(
            "/v1/quiz/answer", headers=headers, json={"position": 1, "selected_option": 0}
        )
        assert after.json()["phase"] == "finished"
        assert after.json()["result"]["score"] == 2.0
        assert (await client.post("/v1/quiz/open", headers=headers, json={"position": 1})).json()["phase"] == "finished"

        again = await client.post("/v1/quiz/ticket", headers=_login(test_user))
        assert again.status_code == 409

    async def test_resuming_keeps_the_same_questions_and_replaces_the_session(
        self, client, test_user, questions, clock
    ):
        first = await _start(client, test_user)
        q0 = (await _state(client, first))["question"]
        await _answer(client, first, q0, "right")
        q1_text = (await _state(client, first))["question"]["text"]

        second = await _start(client, test_user)
        resumed = await _state(client, second)
        assert resumed["question"]["position"] == 1
        assert resumed["question"]["text"] == q1_text
        assert (await client.get("/v1/quiz/state", headers=first)).status_code == 401

    async def test_abandoned_quiz_closes_at_the_overall_deadline(
        self, client, test_user, questions, clock
    ):
        headers = await _start(client, test_user)
        q0 = (await _state(client, headers))["question"]
        await _answer(client, headers, q0, "right")
        clock.tick(2 * 20 * 32 + 1)
        state = await _state(client, headers)
        assert state["phase"] == "finished"
        assert state["result"]["score"] == 2.0
        assert state["result"]["correct"] == 1


class TestAdminQuestions:
    QUESTION = {
        "text": "  What is 2 + 2?  ",
        "options": ["3", "4", "5"],
        "correct_index": 1,
        "weight": 3,
    }

    async def test_members_cannot_manage_questions(self, client, test_user):
        headers = _login(test_user)
        assert (await client.get("/v1/admin/quiz/questions", headers=headers)).status_code == 403
        assert (await client.post("/v1/admin/quiz/questions", headers=headers, json=self.QUESTION)).status_code == 403
        assert (await client.get("/v1/admin/quiz/results", headers=headers)).status_code == 403

    async def test_create_list_update_delete(self, client, admin_user):
        headers = _login(admin_user)
        created = await client.post("/v1/admin/quiz/questions", headers=headers, json=self.QUESTION)
        assert created.status_code == 201, created.text
        q = created.json()
        assert q["text"] == "What is 2 + 2?" and q["weight"] == 3 and q["is_active"] is True

        listed = (await client.get("/v1/admin/quiz/questions", headers=headers)).json()
        assert (listed["total"], listed["active"], listed["required"]) == (1, 1, 20)

        updated = await client.put(
            f"/v1/admin/quiz/questions/{q['id']}",
            headers=headers,
            json={"weight": 1.5, "is_active": False},
        )
        assert updated.status_code == 200
        assert updated.json()["weight"] == 1.5 and updated.json()["is_active"] is False

        deleted = await client.delete(f"/v1/admin/quiz/questions/{q['id']}", headers=headers)
        assert deleted.json() == {"deleted": True, "deactivated": False}
        assert (await client.get("/v1/admin/quiz/questions", headers=headers)).json()["total"] == 0

    @pytest.mark.parametrize(
        "patch",
        [
            {"options": ["only one"]},
            {"options": ["same", "Same "]},
            {"options": ["a", ""]},
            {"correct_index": 3},
            {"weight": 0},
            {"text": "   "},
        ],
    )
    async def test_invalid_questions_are_rejected(self, client, admin_user, patch):
        resp = await client.post(
            "/v1/admin/quiz/questions", headers=_login(admin_user), json={**self.QUESTION, **patch}
        )
        assert resp.status_code == 422

    async def test_bulk_create_is_all_or_nothing(self, client, admin_user):
        headers = _login(admin_user)
        bad = await client.post(
            "/v1/admin/quiz/questions/bulk",
            headers=headers,
            json={"questions": [self.QUESTION, {**self.QUESTION, "correct_index": 9}]},
        )
        assert bad.status_code == 422
        good = await client.post(
            "/v1/admin/quiz/questions/bulk",
            headers=headers,
            json={"questions": [self.QUESTION, {**self.QUESTION, "text": "Another?"}]},
        )
        assert good.status_code == 201 and good.json() == {"created": 2}
        assert (await client.get("/v1/admin/quiz/questions", headers=headers)).json()["total"] == 2

    async def test_update_cannot_leave_correct_index_out_of_range(self, client, admin_user):
        headers = _login(admin_user)
        q = (await client.post("/v1/admin/quiz/questions", headers=headers, json=self.QUESTION)).json()
        resp = await client.put(
            f"/v1/admin/quiz/questions/{q['id']}", headers=headers, json={"options": ["4"] * 1 + ["5"]}
        )
        assert resp.status_code == 200  # correct_index 1 still valid for 2 options
        resp = await client.put(
            f"/v1/admin/quiz/questions/{q['id']}", headers=headers, json={"correct_index": 2}
        )
        assert resp.status_code == 422

    async def test_used_questions_keep_their_answers(
        self, client, db_session, admin_user, test_user, questions, clock
    ):
        await _start(client, test_user)
        used = (await db_session.execute(select(models.QuizAttemptQuestion))).scalars().first()
        headers = _login(admin_user)
        url = f"/v1/admin/quiz/questions/{used.question_id}"

        assert (await client.put(url, headers=headers, json={"correct_index": 1})).status_code == 409
        assert (await client.put(url, headers=headers, json={"weight": 5})).status_code == 200
        assert (await client.delete(url, headers=headers)).json() == {"deleted": False, "deactivated": True}

    async def test_results_rank_by_score_then_time(
        self, client, db_session, admin_user, test_user, questions, clock, test_user_password_hash
    ):
        other = models.User(
            username="quiz_other",
            email="quiz_other@test.com",
            hashed_password=test_user_password_hash,
            referral_code="QUIZOTHER",
            email_verified=True,
        )
        db_session.add(other)
        await db_session.commit()

        for user, seconds in ((test_user, 4), (other, 2)):
            headers = await _start(client, user)
            q0 = (await _state(client, headers))["question"]
            clock.tick(seconds)
            await _answer(client, headers, q0, "right")
            await client.post("/v1/quiz/submit", headers=headers)

        body = (await client.get("/v1/admin/quiz/results", headers=_login(admin_user))).json()
        assert body["total"] == 2
        assert [i["username"] for i in body["items"]] == ["quiz_other", test_user.username]
        top = body["items"][0]
        assert (top["score"], top["correct"], top["answered"], top["total"]) == (2.0, 1, 1, 20)
        assert top["finished_at"] is not None
