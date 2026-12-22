"""Policy simulation: dry-run range, ad-hoc test panel, worker job and safety."""

from __future__ import annotations

import uuid
from functools import partial
from typing import Any

import httpx
from psycopg.rows import dict_row

from veritas_api.jobs.worker import Worker
from veritas_api.policy.simulation import context_from_decision, policy_simulation_handler

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    ingest,
    ingest_body,
    register_user,
)

ClientFactory = Any


def _policy_spec(
    policy_id: str,
    *,
    when: str = 'decision.type == "claim_denial"',
    action: str = "deny",
) -> dict[str, Any]:
    then: dict[str, Any] = {"action": action, "reason": "simulated"}
    return {
        "id": policy_id,
        "name": f"Policy {policy_id}",
        "when": when,
        "then": then,
        "fail_mode": "closed",
    }


async def _second_member(
    other_client: httpx.AsyncClient, db_conn: Any, org_id: str, *, role: str = "admin"
) -> dict[str, Any]:
    second = await register_user(other_client)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, second["user"]["id"], role),
        )
    db_conn.commit()
    login = await other_client.post(
        "/v1/auth/login",
        json={"email": second["user"]["email"], "password": PASSWORD, "org_id": org_id},
    )
    assert login.status_code == 200, login.text
    return second


async def _seed_decisions(api_client: httpx.AsyncClient, count: int = 3) -> dict[str, Any]:
    """Ingest ``count`` synthetic decisions for a fresh org and return its user."""
    user = await register_user(api_client)
    key = await create_api_key(api_client, ["ingest"], name="sim ingest")
    for index in range(count):
        response = await ingest(
            api_client, key["key"], ingest_body(f"sim-agent-{uuid.uuid4().hex[:8]}-{index}")
        )
        assert response.status_code == 201, response.text
    return user


def _governance_count(db_conn: Any, org_id: str) -> int:
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM ledger_events WHERE org_id = %s AND stream_id = 'governance'",
            (org_id,),
        )
        row = cur.fetchone()
    db_conn.commit()
    return int(row[0]) if row else 0


async def test_simulation_adhoc_context_reports_distribution_and_diff(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    created = await api_client.post(
        "/v1/policies",
        json={"spec": _policy_spec("adhoc_policy")},
        headers=csrf_headers(api_client),
    )
    assert created.status_code == 201, created.text
    events_before = _governance_count(db_conn, org_id)

    response = await api_client.post(
        "/v1/policies/adhoc_policy/simulate",
        json={
            "context": {
                "agent": {"name": "refund-agent"},
                "decision": {"type": "claim_denial", "outcome": "deny", "amount_usd": 12.5},
                "environment": "production",
            }
        },
        headers=csrf_headers(api_client),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["policy_id"] == "adhoc_policy"
    assert body["version"] == 1
    result = body["result"]
    assert result["decisions"] == 1
    assert result["truncated"] is False
    assert result["action_distribution"]["baseline"] == {
        "allow": 1,
        "deny": 0,
        "require_approval": 0,
        "redact": 0,
    }
    assert result["action_distribution"]["candidate"]["deny"] == 1
    assert result["changed"] == 1
    changed = result["changed_decisions"][0]
    assert changed["decision_id"] is None
    assert (changed["before"], changed["after"]) == ("allow", "deny")
    assert changed["after_policies"] == ["adhoc_policy"]

    # A dry-run is not an audited evaluation: nothing is appended to the ledger.
    assert _governance_count(db_conn, org_id) == events_before
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM policy_evaluations WHERE org_id = %s", (org_id,))
        row = cur.fetchone()
        assert row is not None and row[0] == 0

    polled = await api_client.get(f"/v1/policies/adhoc_policy/simulations/{body['id']}")
    assert polled.status_code == 200
    assert polled.json()["status"] == "completed"
    assert polled.json()["result"] == result


async def test_simulation_matches_live_evaluation_on_fixtures(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn: Any
) -> None:
    author = await _seed_decisions(api_client, count=4)
    org_id = author["org"]["id"]
    approver = client_factory()
    await _second_member(approver, db_conn, org_id)
    created = await api_client.post(
        "/v1/policies",
        json={"spec": _policy_spec("live_match_policy", when='decision.type == "claim_denial"')},
        headers=csrf_headers(api_client),
    )
    assert created.status_code == 201, created.text
    activated = await approver.post(
        "/v1/policies/live_match_policy/activate", headers=csrf_headers(approver)
    )
    assert activated.status_code == 200, activated.text

    # The candidate flips the action for exactly the same condition.
    version_two = await api_client.post(
        "/v1/policies/live_match_policy/versions",
        json={
            "spec": _policy_spec(
                "live_match_policy", when='decision.type == "claim_denial"', action="allow"
            )
        },
        headers=csrf_headers(api_client),
    )
    assert version_two.status_code == 201, version_two.text

    response = await api_client.post(
        "/v1/policies/live_match_policy/simulate",
        json={"version": 2, "limit": 50},
        headers=csrf_headers(api_client),
    )
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["decisions"] == 4
    assert result["changed"] == 4
    assert result["action_distribution"]["baseline"]["deny"] == 4
    assert result["action_distribution"]["candidate"]["allow"] == 4

    # Live evaluation on the reconstructed contexts agrees with the baseline.
    eval_key = await create_api_key(api_client, ["policy:evaluate"], name="sim eval")
    eval_client = client_factory()
    eval_client.headers["Authorization"] = f"Bearer {eval_key['key']}"
    with db_conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT d.decision_id, d.decision_type, d.outcome, d.attributes, d.occurred_at,
                   a.name AS agent_name, a.version AS agent_version,
                   a.risk_class AS agent_risk_class,
                   e.name AS environment_name
            FROM decisions d
            LEFT JOIN agents a ON a.id = d.agent_id AND a.org_id = d.org_id
            LEFT JOIN environments e ON e.id = d.environment_id AND e.org_id = d.org_id
            WHERE d.org_id = %s
            ORDER BY d.occurred_at, d.id
            """,
            (org_id,),
        )
        rows = cur.fetchall()
    db_conn.commit()
    samples = {sample["decision_id"]: sample for sample in result["samples"]}
    for decision in rows:
        context = context_from_decision(decision)
        live = await eval_client.post(
            "/v1/policies/evaluate", json={"context": context.model_dump(mode="json")}
        )
        assert live.status_code == 200, live.text
        sample = samples[decision["decision_id"]]
        assert live.json()["action"] == sample["before"]
        assert sample["after"] == "allow"


async def test_simulation_runs_as_worker_job_for_large_ranges(
    api_client: httpx.AsyncClient,
    client_factory: ClientFactory,
    db_conn: Any,
    api_settings: Any,
) -> None:
    author = await _seed_decisions(api_client, count=2)
    org_id = author["org"]["id"]
    approver = client_factory()
    await _second_member(approver, db_conn, org_id)
    created = await api_client.post(
        "/v1/policies",
        json={"spec": _policy_spec("job_policy")},
        headers=csrf_headers(api_client),
    )
    assert created.status_code == 201, created.text
    events_before = _governance_count(db_conn, org_id)

    api_settings.policy_simulation_inline_max = 0
    try:
        queued = await api_client.post(
            "/v1/policies/job_policy/simulate",
            json={"limit": 10},
            headers=csrf_headers(api_client),
        )
    finally:
        api_settings.policy_simulation_inline_max = 200
    assert queued.status_code == 202, queued.text
    body = queued.json()
    assert body["status"] == "queued"
    assert body["result"] is None

    worker = Worker(
        api_settings,
        {"policy.simulate": partial(policy_simulation_handler, settings=api_settings)},
        worker_id="simulation-test-worker",
        kinds=("policy.simulate",),
    )
    assert await worker.run_once() is True

    polled = await api_client.get(f"/v1/policies/job_policy/simulations/{body['id']}")
    assert polled.status_code == 200, polled.text
    finished = polled.json()
    assert finished["status"] == "completed"
    assert finished["result"]["decisions"] == 2
    assert finished["result"]["changed"] == 2
    assert _governance_count(db_conn, org_id) == events_before


async def test_simulation_permissions_validation_and_tenant_isolation(
    api_client: httpx.AsyncClient, client_factory: ClientFactory
) -> None:
    await register_user(api_client)
    created = await api_client.post(
        "/v1/policies",
        json={"spec": _policy_spec("guarded_policy")},
        headers=csrf_headers(api_client),
    )
    assert created.status_code == 201

    read_key = await create_api_key(api_client, ["read"], name="sim read")
    reader = client_factory()
    reader.headers["Authorization"] = f"Bearer {read_key['key']}"
    denied = await reader.post("/v1/policies/guarded_policy/simulate", json={"limit": 5})
    assert denied.status_code == 403

    context = {
        "agent": {"name": "a"},
        "decision": {"type": "t"},
    }
    both = await api_client.post(
        "/v1/policies/guarded_policy/simulate",
        json={"context": context, "since": "2026-01-01T00:00:00Z"},
        headers=csrf_headers(api_client),
    )
    assert both.status_code == 422
    backwards = await api_client.post(
        "/v1/policies/guarded_policy/simulate",
        json={"since": "2026-02-01T00:00:00Z", "until": "2026-01-01T00:00:00Z"},
        headers=csrf_headers(api_client),
    )
    assert backwards.status_code == 422
    missing_version = await api_client.post(
        "/v1/policies/guarded_policy/simulate",
        json={"version": 99},
        headers=csrf_headers(api_client),
    )
    assert missing_version.status_code == 404
    unknown_policy = await api_client.post(
        "/v1/policies/nope/simulate",
        json={"context": context},
        headers=csrf_headers(api_client),
    )
    assert unknown_policy.status_code == 404

    other = client_factory()
    await register_user(other)
    cross = await other.post(
        "/v1/policies/guarded_policy/simulate",
        json={"context": context},
        headers=csrf_headers(other),
    )
    assert cross.status_code == 404
    missing_sim = await api_client.get(f"/v1/policies/guarded_policy/simulations/{uuid.uuid4()}")
    assert missing_sim.status_code == 404
