"""Transactional email flows: invitations, password reset, notifications and limits."""

from __future__ import annotations

import re
from typing import Any

import httpx
import pytest

from veritas_api.notifications.mailer import OutboundEmail

from .helpers import PASSWORD, csrf_headers, register_user

NEW_PASSWORD = "a brand new long password"


class RecordingSender:
    name = "recording"

    def __init__(self) -> None:
        self.messages: list[OutboundEmail] = []

    async def send(self, message: OutboundEmail) -> None:
        self.messages.append(message)

    def last_to(self, address: str) -> OutboundEmail:
        matches = [message for message in self.messages if message.to == address]
        assert matches, f"no email to {address}"
        return matches[-1]


@pytest.fixture
def sender(api_app: Any) -> RecordingSender:
    recorder = RecordingSender()
    api_app.state.email_sender = recorder
    return recorder


def _token(message: OutboundEmail, path: str) -> str:
    match = re.search(rf"https?://\S*{re.escape(path)}\?token=([A-Za-z0-9_-]+)", message.text)
    assert match, message.text
    return match.group(1)


async def _invite(
    api_client: httpx.AsyncClient, email: str, role: str = "developer"
) -> httpx.Response:
    return await api_client.post(
        "/v1/members/invitations",
        json={"email": email, "role": role},
        headers=csrf_headers(api_client),
    )


async def test_invite_and_accept_creates_user_with_role(
    api_client: httpx.AsyncClient, client_factory: Any, sender: RecordingSender
) -> None:
    owner = await register_user(api_client)
    response = await _invite(api_client, "new-teammate@example.test", "developer")
    assert response.status_code == 201, response.text
    invitation = response.json()
    assert invitation["email"] == "new-teammate@example.test"
    assert invitation["role"] == "developer"
    assert "token" not in response.text

    message = sender.last_to("new-teammate@example.test")
    assert "invited" in message.subject.lower()
    token = _token(message, "/accept-invite")

    accepted_client = client_factory()
    accepted = await accepted_client.post(
        "/v1/auth/invitations/accept",
        json={"token": token, "password": PASSWORD, "name": "New Teammate"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["org"]["id"] == owner["org"]["id"]
    assert accepted.json()["org"]["role"] == "developer"
    me = await accepted_client.get("/v1/auth/me")
    assert me.json()["user"]["email"] == "new-teammate@example.test"
    assert me.json()["org"]["role"] == "developer"

    # The invitation is single use.
    reused = await accepted_client.post(
        "/v1/auth/invitations/accept",
        json={"token": token, "password": PASSWORD, "name": "Again"},
    )
    assert reused.status_code == 422


async def test_invite_existing_user_requires_their_password(
    api_client: httpx.AsyncClient, client_factory: Any, sender: RecordingSender
) -> None:
    owner = await register_user(api_client)
    existing = client_factory()
    existing_user = await register_user(existing)
    email = existing_user["user"]["email"]

    assert (await _invite(api_client, email, "auditor")).status_code == 201
    token = _token(sender.last_to(email), "/accept-invite")
    wrong = await existing.post(
        "/v1/auth/invitations/accept",
        json={"token": token, "password": "not the password", "name": "X"},
    )
    assert wrong.status_code == 401
    accepted = await existing.post(
        "/v1/auth/invitations/accept",
        json={"token": token, "password": PASSWORD, "name": "X"},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["org"]["id"] == owner["org"]["id"]
    assert accepted.json()["org"]["role"] == "auditor"


async def test_invitation_rbac_listing_and_tenant_isolation(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any, sender: RecordingSender
) -> None:
    owner = await register_user(api_client)
    assert (await _invite(api_client, "listed@example.test")).status_code == 201
    listed = await api_client.get("/v1/members/invitations")
    assert listed.status_code == 200
    assert [item["email"] for item in listed.json()["items"]] == ["listed@example.test"]
    duplicate = await _invite(api_client, "listed@example.test")
    assert duplicate.status_code == 409

    viewer = client_factory()
    member = await register_user(viewer)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, 'viewer')",
            (owner["org"]["id"], member["user"]["id"]),
        )
    db_conn.commit()
    login = await viewer.post(
        "/v1/auth/login",
        json={"email": member["user"]["email"], "password": PASSWORD, "org_id": owner["org"]["id"]},
    )
    assert login.status_code == 200
    assert (await viewer.get("/v1/members/invitations")).status_code == 403
    assert (await _invite(viewer, "nope@example.test")).status_code == 403

    outsider = client_factory()
    await register_user(outsider)
    assert (await outsider.get("/v1/members/invitations")).json()["items"] == []

    invitation_id = listed.json()["items"][0]["id"]
    revoked = await api_client.delete(
        f"/v1/members/invitations/{invitation_id}", headers=csrf_headers(api_client)
    )
    assert revoked.status_code == 204
    assert (await api_client.get("/v1/members/invitations")).json()["items"] == []
    assert sender


async def test_password_forgot_does_not_enumerate(
    api_client: httpx.AsyncClient, sender: RecordingSender
) -> None:
    await register_user(api_client)
    known = await api_client.post(
        "/v1/auth/password/forgot", json={"email": "user-known@example.test"}
    )
    unknown = await api_client.post(
        "/v1/auth/password/forgot", json={"email": "nobody@example.test"}
    )
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json() == {"status": "accepted"}
    assert [message.to for message in sender.messages] == []

    user = await register_user(api_client)
    existing = await api_client.post(
        "/v1/auth/password/forgot", json={"email": user["user"]["email"]}
    )
    assert existing.status_code == 202
    assert existing.json() == known.json()
    assert sender.last_to(user["user"]["email"])


async def test_password_reset_is_single_use_and_revokes_sessions(
    api_client: httpx.AsyncClient, client_factory: Any, sender: RecordingSender
) -> None:
    user = await register_user(api_client)
    email = user["user"]["email"]
    assert (
        await api_client.post("/v1/auth/password/forgot", json={"email": email})
    ).status_code == 202
    token = _token(sender.last_to(email), "/reset-password")

    reset = await api_client.post(
        "/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
    )
    assert reset.status_code == 204, reset.text
    # Sessions created before the reset are revoked.
    assert (await api_client.get("/v1/auth/me")).status_code == 401
    reused = await api_client.post(
        "/v1/auth/password/reset", json={"token": token, "password": NEW_PASSWORD}
    )
    assert reused.status_code == 422

    fresh = client_factory()
    old = await fresh.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert old.status_code == 401
    new = await fresh.post("/v1/auth/login", json={"email": email, "password": NEW_PASSWORD})
    assert new.status_code == 200, new.text


async def test_email_endpoints_are_rate_limited(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    await register_user(api_client)
    api_settings.rate_limit_email_per_min = 1
    responses = [
        await api_client.post("/v1/auth/password/forgot", json={"email": "limited@example.test"})
        for _ in range(3)
    ]
    limited = next((item for item in responses if item.status_code == 429), None)
    assert limited is not None
    assert limited.headers["retry-after"]
    assert limited.json()["code"] == "rate_limited"


async def test_invitation_input_validation(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    invalid_email = await _invite(api_client, "not-an-email")
    assert invalid_email.status_code == 422
    injected = await api_client.post(
        "/v1/members/invitations",
        json={"email": "victim@example.test\r\nBcc: attacker@example.test"},
        headers=csrf_headers(api_client),
    )
    assert injected.status_code == 422
    owner_role = await _invite(api_client, "role@example.test", "owner")
    assert owner_role.status_code == 422


async def test_approval_request_notifies_eligible_members(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any, sender: RecordingSender
) -> None:
    owner = await register_user(api_client)
    approver_client = client_factory()
    approver = await register_user(approver_client)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, 'approver')",
            (owner["org"]["id"], approver["user"]["id"]),
        )
    db_conn.commit()
    created = await api_client.post(
        "/v1/approvals",
        json={"title": "Notify the approver", "required_role": "approver"},
        headers=csrf_headers(api_client),
    )
    assert created.status_code == 201, created.text
    message = sender.last_to(approver["user"]["email"])
    assert "Notify the approver" in message.subject
    assert f"/approvals/{created.json()['id']}" in message.text
