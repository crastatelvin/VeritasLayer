"""Pytest configuration: Postgres test database fixture and Hypothesis profiles."""

from __future__ import annotations

import asyncio
import importlib.util
import os
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from types import ModuleType

import httpx
import psycopg
import pytest
from hypothesis import HealthCheck
from hypothesis import settings as hypothesis_settings

from veritas_api.main import create_app

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_TEST_DB_URL = "postgresql://127.0.0.1:55432/veritas_test"


def _load_migrate_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vl_migrate", ROOT / "db" / "migrate.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _database_url() -> str:
    return os.environ.get("VERITAS_TEST_DATABASE_URL", DEFAULT_TEST_DB_URL)


@pytest.fixture(scope="session")
def migrate_module() -> ModuleType:
    """The db/migrate.py module, for tests that exercise the migration runner."""
    return _load_migrate_module()


@pytest.fixture(scope="session")
def migrated_test_db(migrate_module: ModuleType) -> Iterator[str]:
    """Recreate the public schema in veritas_test, apply migrations and roles once."""
    url = _database_url()
    migrate = migrate_module
    try:
        conn = psycopg.connect(url, autocommit=True, connect_timeout=3)
    except Exception as exc:  # pragma: no cover - environment error path
        pytest.fail(
            f"cannot connect to test database at {url}: {exc}. "
            "Run `make db` first (local PostgreSQL on 127.0.0.1:55432)."
        )
    try:
        with conn.cursor() as cur:
            cur.execute("DROP SCHEMA IF EXISTS public CASCADE")
            cur.execute("CREATE SCHEMA public")
    finally:
        conn.close()

    conn = migrate.connect(url)
    try:
        applied = migrate.apply_migrations(conn, ROOT / "db" / "migrations")
        # Apply the real role/grant script so tests exercise veritas_app exactly as
        # deployments do (idempotent; run after tables exist).
        roles_script = ROOT / "scripts" / "db_roles.sql"
        if roles_script.is_file():
            statements = [
                statement
                for statement in (
                    migrate._strip_leading_comments(stmt)
                    for stmt in migrate.split_statements(roles_script.read_text(encoding="utf-8"))
                )
                if statement
            ]
            with conn.cursor() as cur:
                for statement in statements:
                    cur.execute(statement)
            conn.commit()
    finally:
        conn.close()

    # Seed the shipped compliance catalog through the real runtime role so tests
    # exercise the same grants and idempotent upsert path as project startup.
    async def _sync_catalog() -> None:
        from psycopg.rows import dict_row

        from veritas_api.compliance.catalog import sync_catalog

        async_conn = await psycopg.AsyncConnection.connect(url, row_factory=dict_row)
        try:
            await async_conn.execute("SET ROLE veritas_app")
            await sync_catalog(async_conn)
            await async_conn.commit()
        finally:
            await async_conn.close()

    asyncio.run(_sync_catalog())
    assert applied, "expected at least one migration to be applied"
    yield url


@pytest.fixture
def db_conn(migrated_test_db: str) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    """A connection to the migrated test DB inside a transaction rolled back after the test."""
    conn = psycopg.connect(migrated_test_db)
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


@pytest.fixture
async def async_db_conn(migrated_test_db: str) -> AsyncIterator[psycopg.AsyncConnection]:
    """Async connection with dict rows for testing async DB helpers."""
    from psycopg.rows import dict_row

    conn = await psycopg.AsyncConnection.connect(migrated_test_db, row_factory=dict_row)
    try:
        yield conn
    finally:
        await conn.rollback()
        await conn.close()


@pytest.fixture
def api_settings(migrated_test_db: str, tmp_path: Path):
    """Test settings whose DB connections SET ROLE to the real runtime role (RLS enforced)."""
    from veritas_api.settings import Settings

    return Settings(
        _env_file=None,
        env="test",
        log_level="WARNING",
        cors_origins="http://127.0.0.1:5173",
        database_url=migrated_test_db,
        db_role="veritas_app",
        data_dir=str(tmp_path / "data"),
        session_secret="test-session-secret-" + "x" * 32,
        api_key_pepper="test-api-key-pepper-" + "y" * 32,
        rate_limit_login_per_min=1000,
    )


@pytest.fixture
def api_app(api_settings):
    """The FastAPI application shared by all clients of one test."""
    return create_app(api_settings)


@pytest.fixture
async def client_factory(api_app) -> AsyncIterator[Callable[[], httpx.AsyncClient]]:
    """Create independent HTTP clients (separate cookie jars) for the same app."""
    app = api_app
    transport = httpx.ASGITransport(app=app)
    clients: list[httpx.AsyncClient] = []

    def make() -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        clients.append(client)
        return client

    yield make
    for client in clients:
        await client.aclose()
    await app.state.db_pool.close()


@pytest.fixture
async def api_client(client_factory) -> AsyncIterator[httpx.AsyncClient]:
    """HTTP client against the FastAPI app using the migrated test database."""
    yield client_factory()


def _register_hypothesis_profiles() -> None:
    hypothesis_settings.register_profile(
        "dev",
        max_examples=50,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    hypothesis_settings.register_profile(
        "ci",
        max_examples=200,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    hypothesis_settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


_register_hypothesis_profiles()
