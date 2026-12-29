#!/usr/bin/env python3
"""Generate an access review evidence report for one or all organizations.

SOC 2 CC6.1 evidence tooling: reads members, roles, MFA enrollment, API keys,
sessions, SSO providers and pending invitations, flags review exceptions and
renders a Markdown or JSON review packet. The connection is placed in read-only
mode and the queries never select password hashes, API-key hashes, session
tokens or SSO client secrets.

Run it with an operator/migration connection that can read across tenants
(for example the database owner on a read replica in production):

    uv run python scripts/access_review.py --org demo-acme --format md
    uv run python scripts/access_review.py --format json --output review.json
    uv run python scripts/access_review.py --fail-on-exceptions

Development/evidence tool only; never run it with an application API key.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import psycopg
from psycopg.rows import dict_row

from veritas_api.settings import Settings

KIND = "veritaslayer.access_review.v1"
PRIVILEGED_ROLES = frozenset({"owner", "admin"})
PRIVILEGED_SCOPES = frozenset({"admin", "policy:activate", "payload:reveal"})
STALE_API_KEY_DAYS = 90
NEW_KEY_GRACE_DAYS = 7
STALE_INVITATION_DAYS = 14
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return _utc(value).isoformat().replace("+00:00", "Z")


def parse_now(value: str | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    return _utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _exception(severity: str, code: str, subject: str, detail: str) -> dict[str, str]:
    return {"severity": severity, "code": code, "subject": subject, "detail": detail}


def _review_org(
    conn: psycopg.Connection[Any], org: dict[str, Any], now: datetime
) -> dict[str, Any]:
    org_id = org["id"]
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT m.role, m.created_at AS joined_at,
                   u.id AS user_id, u.email, u.name, u.status, u.mfa_enabled,
                   (
                       SELECT max(s.last_used_at)
                       FROM sessions s
                       WHERE s.org_id = m.org_id AND s.user_id = u.id
                         AND s.revoked_at IS NULL
                   ) AS last_session_used_at
            FROM org_memberships m
            JOIN users u ON u.id = m.user_id
            WHERE m.org_id = %s
            ORDER BY m.role, u.email, u.id
            """,
            (org_id,),
        )
        member_rows = list(cur.fetchall())

        cur.execute(
            """
            SELECT count(*) FILTER (
                       WHERE revoked_at IS NULL AND expires_at > %s
                   ) AS active_sessions,
                   count(*) AS total_sessions,
                   max(last_used_at) FILTER (
                       WHERE revoked_at IS NULL AND expires_at > %s
                   ) AS latest_active_used_at
            FROM sessions
            WHERE org_id = %s
            """,
            (now, now, org_id),
        )
        session_row = cur.fetchone() or {}

        cur.execute(
            """
            SELECT id, name, key_prefix, scopes, project_id, expires_at, last_used_at,
                   revoked_at, created_at
            FROM api_keys
            WHERE org_id = %s
            ORDER BY created_at, id
            """,
            (org_id,),
        )
        key_rows = list(cur.fetchall())

        cur.execute(
            """
            SELECT issuer, allowed_domains, default_role, group_role_map, enabled, created_at
            FROM sso_providers
            WHERE org_id = %s
            ORDER BY issuer, id
            """,
            (org_id,),
        )
        sso_rows = list(cur.fetchall())

        cur.execute(
            """
            SELECT email, role, created_at, expires_at
            FROM org_invitations
            WHERE org_id = %s AND accepted_at IS NULL AND revoked_at IS NULL
            ORDER BY created_at, id
            """,
            (org_id,),
        )
        invitation_rows = list(cur.fetchall())

    settings = org["settings"] if isinstance(org["settings"], dict) else {}
    raw_required_roles = settings.get("mfa_required_roles")
    required_mfa_roles = (
        sorted({str(role) for role in raw_required_roles})
        if isinstance(raw_required_roles, list)
        else []
    )

    exceptions: list[dict[str, str]] = []

    members: list[dict[str, Any]] = []
    owners = 0
    admins = 0
    active_members = 0
    members_without_mfa = 0
    for row in member_rows:
        role = str(row["role"])
        active = row["status"] == "active"
        mfa_enabled = bool(row["mfa_enabled"])
        if active:
            active_members += 1
            if not mfa_enabled:
                members_without_mfa += 1
        if role == "owner" and active:
            owners += 1
        if role == "admin" and active:
            admins += 1
        if not active:
            exceptions.append(
                _exception(
                    "high",
                    "disabled_member_assigned",
                    str(row["email"]),
                    f"User status is {row['status']!r} but an organization membership remains.",
                )
            )
        if role in required_mfa_roles and not mfa_enabled:
            exceptions.append(
                _exception(
                    "high",
                    "mfa_missing_for_required_role",
                    str(row["email"]),
                    f"Role {role!r} is in mfa_required_roles but MFA is not enrolled.",
                )
            )
        members.append(
            {
                "user_id": str(row["user_id"]),
                "email": str(row["email"]),
                "name": str(row["name"]),
                "role": role,
                "status": str(row["status"]),
                "mfa_enabled": mfa_enabled,
                "joined_at": _iso(row["joined_at"]),
                "last_session_used_at": _iso(row["last_session_used_at"]),
            }
        )

    if owners == 0:
        exceptions.append(
            _exception("high", "no_active_owner", str(org["slug"]), "No active Owner membership.")
        )
    if not required_mfa_roles and (owners + admins) > 0:
        exceptions.append(
            _exception(
                "medium",
                "mfa_policy_not_configured",
                str(org["slug"]),
                "No mfa_required_roles policy is configured for an organization with "
                "privileged members.",
            )
        )

    api_keys: list[dict[str, Any]] = []
    active_keys = 0
    privileged_active_keys = 0
    stale_cutoff = now - timedelta(days=STALE_API_KEY_DAYS)
    grace_cutoff = now - timedelta(days=NEW_KEY_GRACE_DAYS)
    for row in key_rows:
        scopes = [str(scope) for scope in row["scopes"]]
        expires_at = row["expires_at"]
        revoked_at = row["revoked_at"]
        if revoked_at is not None:
            status = "revoked"
        elif expires_at is not None and _utc(expires_at) <= now:
            status = "expired"
        else:
            status = "active"
        privileged = any(scope in PRIVILEGED_SCOPES for scope in scopes)
        if status == "active":
            active_keys += 1
            if privileged:
                privileged_active_keys += 1
                if expires_at is None:
                    exceptions.append(
                        _exception(
                            "medium",
                            "privileged_key_without_expiry",
                            f"{row['name']} ({row['key_prefix']})",
                            "Active API key holds privileged scope(s) "
                            f"{sorted(set(scopes) & PRIVILEGED_SCOPES)} without an expiry.",
                        )
                    )
            created_at = row["created_at"]
            last_used_at = row["last_used_at"]
            unused_since_creation = created_at is not None and _utc(created_at) <= grace_cutoff
            stale = last_used_at is None or _utc(last_used_at) < stale_cutoff
            if unused_since_creation and stale:
                exceptions.append(
                    _exception(
                        "medium",
                        "stale_api_key",
                        f"{row['name']} ({row['key_prefix']})",
                        f"Active key has not been used in the last {STALE_API_KEY_DAYS} days.",
                    )
                )
        api_keys.append(
            {
                "id": str(row["id"]),
                "name": str(row["name"]),
                "key_prefix": str(row["key_prefix"]),
                "scopes": scopes,
                "project_id": str(row["project_id"]) if row["project_id"] else None,
                "status": status,
                "privileged": privileged,
                "created_at": _iso(row["created_at"]),
                "expires_at": _iso(expires_at),
                "last_used_at": _iso(row["last_used_at"]),
                "revoked_at": _iso(revoked_at),
            }
        )

    sso_providers: list[dict[str, Any]] = []
    enabled_sso = 0
    for row in sso_rows:
        enabled = bool(row["enabled"])
        if enabled:
            enabled_sso += 1
            if row["default_role"] == "admin":
                exceptions.append(
                    _exception(
                        "medium",
                        "sso_default_role_admin",
                        str(row["issuer"]),
                        "Enabled SSO provider maps new users to the Admin role by default.",
                    )
                )
        group_role_map = row["group_role_map"] if isinstance(row["group_role_map"], dict) else {}
        sso_providers.append(
            {
                "issuer": str(row["issuer"]),
                "allowed_domains": [str(d) for d in row["allowed_domains"]],
                "default_role": str(row["default_role"]),
                "group_role_map": {str(k): str(v) for k, v in group_role_map.items()},
                "enabled": enabled,
                "created_at": _iso(row["created_at"]),
            }
        )

    invitations: list[dict[str, Any]] = []
    stale_invitation_cutoff = now - timedelta(days=STALE_INVITATION_DAYS)
    for row in invitation_rows:
        expires_at = _utc(row["expires_at"])
        expired = expires_at <= now
        created_at = _utc(row["created_at"])
        if expired:
            exceptions.append(
                _exception(
                    "low",
                    "expired_invitation_open",
                    str(row["email"]),
                    "Invitation has expired but is not accepted or revoked.",
                )
            )
        elif created_at < stale_invitation_cutoff:
            exceptions.append(
                _exception(
                    "low",
                    "stale_pending_invitation",
                    str(row["email"]),
                    f"Invitation has been pending for more than {STALE_INVITATION_DAYS} days.",
                )
            )
        invitations.append(
            {
                "email": str(row["email"]),
                "role": str(row["role"]),
                "created_at": _iso(row["created_at"]),
                "expires_at": _iso(row["expires_at"]),
                "expired": expired,
            }
        )

    exceptions.sort(
        key=lambda item: (SEVERITY_ORDER[item["severity"]], item["code"], item["subject"])
    )
    return {
        "org_id": str(org_id),
        "name": str(org["name"]),
        "slug": str(org["slug"]),
        "plan": str(org["plan"]),
        "created_at": _iso(org["created_at"]),
        "required_mfa_roles": required_mfa_roles,
        "counts": {
            "members": len(members),
            "active_members": active_members,
            "owners": owners,
            "admins": admins,
            "privileged_members": owners + admins,
            "members_without_mfa": members_without_mfa,
            "api_keys": len(api_keys),
            "active_api_keys": active_keys,
            "privileged_active_api_keys": privileged_active_keys,
            "sso_providers": len(sso_providers),
            "enabled_sso_providers": enabled_sso,
            "pending_invitations": len(invitations),
            "active_sessions": int(session_row.get("active_sessions") or 0),
            "total_sessions": int(session_row.get("total_sessions") or 0),
        },
        "members": members,
        "api_keys": api_keys,
        "sso_providers": sso_providers,
        "pending_invitations": invitations,
        "sessions": {
            "active": int(session_row.get("active_sessions") or 0),
            "total": int(session_row.get("total_sessions") or 0),
            "latest_active_used_at": _iso(session_row.get("latest_active_used_at")),
        },
        "exceptions": exceptions,
        "review_required": any(item["severity"] in {"high", "medium"} for item in exceptions),
    }


def collect_access_review(
    conn: psycopg.Connection[Any],
    *,
    org_slug: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Collect the access review payload for one org or all orgs."""
    generated_at = _utc(now or datetime.now(UTC))
    with conn.cursor(row_factory=dict_row) as cur:
        if org_slug is None:
            cur.execute(
                """
                SELECT id, name, slug, plan, settings, created_at
                FROM orgs
                ORDER BY slug
                """
            )
        else:
            cur.execute(
                """
                SELECT id, name, slug, plan, settings, created_at
                FROM orgs
                WHERE slug = %s
                """,
                (org_slug,),
            )
        org_rows = list(cur.fetchall())
    if org_slug is not None and not org_rows:
        raise LookupError(f"organization not found: {org_slug}")

    organizations = [_review_org(conn, org, generated_at) for org in org_rows]
    severity_counts = {
        severity: sum(
            1
            for org in organizations
            for item in cast(list[dict[str, str]], org["exceptions"])
            if item["severity"] == severity
        )
        for severity in ("high", "medium", "low")
    }
    return {
        "kind": KIND,
        "generated_at": _iso(generated_at),
        "organizations": organizations,
        "summary": {
            "organizations": len(organizations),
            **severity_counts,
            "review_required": any(bool(org["review_required"]) for org in organizations),
        },
    }


def _md_cell(value: object) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(_md_cell(item) for item in value) or "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_markdown(payload: dict[str, Any]) -> str:
    """Render the access review payload as a reviewable Markdown packet."""
    lines: list[str] = [
        "# Access review evidence",
        "",
        f"- Generated: {payload['generated_at']}",
        f"- Kind: `{payload['kind']}`",
        "- Source: read-only database queries; excludes password hashes, API-key hashes, "
        "session tokens and SSO client secrets.",
        f"- Organizations in scope: {payload['summary']['organizations']}",
        f"- Exceptions: high {payload['summary']['high']}, medium {payload['summary']['medium']}, "
        f"low {payload['summary']['low']}",
        "",
    ]
    for org in cast(list[dict[str, Any]], payload["organizations"]):
        counts = cast(dict[str, int], org["counts"])
        lines.extend(
            [
                f"## {org['name']} (`{org['slug']}`)",
                "",
                f"- Org ID: `{org['org_id']}`",
                f"- Plan: {org['plan']}",
                f"- Required MFA roles: {_md_cell(org['required_mfa_roles'])}",
                f"- Members: {counts['active_members']} active / {counts['members']} total "
                f"(owners {counts['owners']}, admins {counts['admins']}, "
                f"without MFA {counts['members_without_mfa']})",
                f"- API keys: {counts['active_api_keys']} active / {counts['api_keys']} total "
                f"(privileged active {counts['privileged_active_api_keys']})",
                f"- Sessions: {counts['active_sessions']} active / "
                f"{counts['total_sessions']} total",
                f"- SSO providers: {counts['enabled_sso_providers']} enabled / "
                f"{counts['sso_providers']} total",
                f"- Pending invitations: {counts['pending_invitations']}",
                "",
                "### Members",
                "",
                "| Email | Name | Role | Status | MFA | Joined | Last session |",
                "|---|---|---|---|---|---|---|",
            ]
        )
        for member in cast(list[dict[str, Any]], org["members"]):
            lines.append(
                "| "
                + " | ".join(
                    _md_cell(value)
                    for value in (
                        member["email"],
                        member["name"],
                        member["role"],
                        member["status"],
                        member["mfa_enabled"],
                        member["joined_at"],
                        member["last_session_used_at"],
                    )
                )
                + " |"
            )
        if not org["members"]:
            lines.append("| — | — | — | — | — | — | — |")
        lines.extend(
            [
                "",
                "### API keys",
                "",
                "| Name | Prefix | Scopes | Status | Created | Expires | Last used | Revoked |",
                "|---|---|---|---|---|---|---|---|",
            ]
        )
        for key in cast(list[dict[str, Any]], org["api_keys"]):
            lines.append(
                "| "
                + " | ".join(
                    _md_cell(value)
                    for value in (
                        key["name"],
                        key["key_prefix"],
                        key["scopes"],
                        key["status"],
                        key["created_at"],
                        key["expires_at"],
                        key["last_used_at"],
                        key["revoked_at"],
                    )
                )
                + " |"
            )
        if not org["api_keys"]:
            lines.append("| — | — | — | — | — | — | — | — |")
        lines.extend(
            [
                "",
                "### SSO providers",
                "",
                "| Issuer | Allowed domains | Default role | Group map | Enabled | Created |",
                "|---|---|---|---|---|---|",
            ]
        )
        for provider in cast(list[dict[str, Any]], org["sso_providers"]):
            group_map = ", ".join(
                f"{group}→{role}" for group, role in sorted(provider["group_role_map"].items())
            )
            lines.append(
                "| "
                + " | ".join(
                    _md_cell(value)
                    for value in (
                        provider["issuer"],
                        provider["allowed_domains"],
                        provider["default_role"],
                        group_map or "—",
                        provider["enabled"],
                        provider["created_at"],
                    )
                )
                + " |"
            )
        if not org["sso_providers"]:
            lines.append("| — | — | — | — | — | — |")
        lines.extend(
            [
                "",
                "### Pending invitations",
                "",
                "| Email | Role | Created | Expires | Expired |",
                "|---|---|---|---|---|",
            ]
        )
        for invitation in cast(list[dict[str, Any]], org["pending_invitations"]):
            lines.append(
                "| "
                + " | ".join(
                    _md_cell(value)
                    for value in (
                        invitation["email"],
                        invitation["role"],
                        invitation["created_at"],
                        invitation["expires_at"],
                        invitation["expired"],
                    )
                )
                + " |"
            )
        if not org["pending_invitations"]:
            lines.append("| — | — | — | — | — |")
        lines.extend(
            [
                "",
                "### Exceptions",
                "",
                "| Severity | Code | Subject | Detail |",
                "|---|---|---|---|",
            ]
        )
        for item in cast(list[dict[str, str]], org["exceptions"]):
            lines.append(
                "| "
                + " | ".join(
                    _md_cell(value)
                    for value in (
                        item["severity"],
                        item["code"],
                        item["subject"],
                        item["detail"],
                    )
                )
                + " |"
            )
        if not org["exceptions"]:
            lines.append("| — | — | — | No exceptions detected. |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=None,
        help="operator read-only database URL "
        "(defaults to VERITAS_DATABASE_URL/development default)",
    )
    parser.add_argument(
        "--org", default=None, help="organization slug (default: all organizations)"
    )
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument("--output", type=Path, default=None, help="write packet to a file")
    parser.add_argument(
        "--now", default=None, help="evaluate relative ages at this ISO timestamp (testing)"
    )
    parser.add_argument(
        "--fail-on-exceptions",
        action="store_true",
        help="exit 1 when any medium/high exception is present",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    database_url = args.database_url or Settings(_env_file=None).database_url
    try:
        now = parse_now(args.now)
        conn = psycopg.connect(database_url)
    except (ValueError, psycopg.Error) as exc:
        print(f"access review failed: {exc}", file=sys.stderr)
        return 2
    try:
        conn.read_only = True
        try:
            payload = collect_access_review(conn, org_slug=args.org, now=now)
        except LookupError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        except psycopg.Error as exc:
            print(f"access review failed: {exc}", file=sys.stderr)
            return 2
    finally:
        conn.close()

    rendered = render_json(payload) if args.format == "json" else render_markdown(payload)
    if args.output is not None:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    if args.fail_on_exceptions and payload["summary"]["review_required"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
