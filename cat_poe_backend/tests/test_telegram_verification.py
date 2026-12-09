"""Telegram mission verification: permanent vs transient failures.

A Telegram ID that cannot exist used to be retried for the whole backoff
schedule (about 30 minutes by default), and timeouts were logged with an empty
message. These tests pin the corrected behaviour without calling Telegram.
"""

import httpx
import pytest

from services import social_verification as sv
from services.social_verification import (
    PermanentVerificationFailure,
    SocialVerificationService,
)


class _FakeResponse:
    def __init__(self, status_code, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


def _fake_client(response=None, exc=None, seen=None):
    class _Client:
        def __init__(self, *args, **kwargs):
            if seen is not None:
                seen.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc_info):
            return False

        async def get(self, url, params=None):
            if exc is not None:
                raise exc
            return response

    return _Client


@pytest.fixture(autouse=True)
def _telegram_config(monkeypatch):
    # Environment wins over DB config, so no database is needed.
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:TEST-TOKEN-NOT-REAL")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@example_chat")


async def test_member_verifies(monkeypatch):
    ok = _FakeResponse(200, {"ok": True, "result": {"status": "member"}})
    monkeypatch.setattr(sv.httpx, "AsyncClient", _fake_client(response=ok))
    assert await SocialVerificationService.verify_telegram_membership("1599630198", None) is True


async def test_left_user_is_retryable_false(monkeypatch):
    left = _FakeResponse(200, {"ok": True, "result": {"status": "left"}})
    monkeypatch.setattr(sv.httpx, "AsyncClient", _fake_client(response=left))
    # Not a member *yet*: they may still join, so this stays a retryable False.
    assert await SocialVerificationService.verify_telegram_membership("1599630198", None) is False


async def test_participant_id_invalid_is_permanent(monkeypatch):
    # Exactly the error seen 34 times in production logs.
    bad = _FakeResponse(
        400,
        text='{"ok":false,"error_code":400,"description":"Bad Request: PARTICIPANT_ID_INVALID"}',
    )
    monkeypatch.setattr(sv.httpx, "AsyncClient", _fake_client(response=bad))
    with pytest.raises(PermanentVerificationFailure):
        await SocialVerificationService.verify_telegram_membership("1599630198", None)


async def test_non_numeric_id_is_permanent(monkeypatch):
    monkeypatch.setattr(sv.httpx, "AsyncClient", _fake_client(response=None))
    with pytest.raises(PermanentVerificationFailure):
        await SocialVerificationService.verify_telegram_membership("@someone", None)


async def test_other_http_errors_stay_retryable(monkeypatch):
    # e.g. a misconfigured chat or a Telegram outage: not the user's fault.
    err = _FakeResponse(500, text="internal error")
    monkeypatch.setattr(sv.httpx, "AsyncClient", _fake_client(response=err))
    assert await SocialVerificationService.verify_telegram_membership("1599630198", None) is False


async def test_timeout_is_retryable_and_logged_with_type(monkeypatch, caplog):
    monkeypatch.setattr(
        sv.httpx, "AsyncClient", _fake_client(exc=httpx.ReadTimeout(""))
    )
    with caplog.at_level("ERROR"):
        assert await SocialVerificationService.verify_telegram_membership("1599630198", None) is False
    # The empty-message timeout now names its type in the log.
    assert "ReadTimeout" in caplog.text


async def test_client_uses_explicit_timeout(monkeypatch):
    seen = {}
    ok = _FakeResponse(200, {"ok": True, "result": {"status": "member"}})
    monkeypatch.setattr(sv.httpx, "AsyncClient", _fake_client(response=ok, seen=seen))
    await SocialVerificationService.verify_telegram_membership("1599630198", None)
    assert seen.get("timeout") == sv.SOCIAL_API_TIMEOUT_SECONDS
