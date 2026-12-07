"""Helpers for account tests: a fake mailbox, signing in, and a settable clock."""

import re
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import create_asgi

DAY = 86_400


class FakeMailbox:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str, str]] = []
        self.html: list[str | None] = []

    async def send(self, email: str, subject: str, body: str, html: str | None = None) -> None:
        self.messages.append((email, subject, body))
        self.html.append(html)


def mailed_code(application: FastAPI) -> str:
    """The six digits in the latest letter."""
    return re.search(r"\b(\d{6})\b", application.state.mailer.messages[-1][2])[1]


def browser(application: FastAPI) -> TestClient:
    """Another browser on the same running app (the fixture client owns the lifespan)."""
    return TestClient(create_asgi(application))


def sign_in(application: FastAPI, client: TestClient, email: str | None = None) -> dict[str, Any]:
    email = email or f"{uuid4()}@example.test"
    if not isinstance(application.state.mailer, FakeMailbox):
        application.state.mailer = FakeMailbox()
    assert client.post("/api/auth/code", json={"email": email}).status_code == 204
    assert client.post("/api/auth/verify", json={"code": mailed_code(application)}).status_code == 204
    return client.get("/api/me").json()["user"]


def set_clock(application: FastAPI, now: dict[str, float]) -> None:
    application.state.billing.clock = lambda: now["t"]
    application.state.alive.clock = lambda: now["t"]


def give_plus(application: FastAPI, user_id: str, days: float = 30) -> None:
    billing = application.state.billing
    application.state.repo.activate_subscription(user_id, billing.now() + int(days * DAY * 1000), None)
