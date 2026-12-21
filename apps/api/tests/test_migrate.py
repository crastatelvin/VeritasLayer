"""Tests for the SQL migration statement splitter."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[3]


def _load_migrate() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vl_migrate", ROOT / "db" / "migrate.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_split_simple_statements() -> None:
    migrate = _load_migrate()
    assert migrate.split_statements("CREATE TABLE a (id int); SELECT 1;") == [
        "CREATE TABLE a (id int)",
        "SELECT 1",
    ]


def test_split_respects_semicolons_in_strings_and_comments() -> None:
    migrate = _load_migrate()
    sql = "INSERT INTO t VALUES ('a;b'); -- comment; here\nSELECT 2;"
    statements = migrate.split_statements(sql)
    assert len(statements) == 2
    assert statements[0].startswith("INSERT INTO t VALUES ('a;b')")
    assert statements[1].strip().endswith("SELECT 2")
    assert "comment; here" in statements[1]


def test_split_keeps_dollar_quoted_function_bodies_together() -> None:
    migrate = _load_migrate()
    sql = """
    CREATE FUNCTION f() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'no; way';
    END;
    $$ LANGUAGE plpgsql;
    SELECT 1;
    """
    statements = migrate.split_statements(sql)
    assert len(statements) == 2
    assert "RAISE EXCEPTION" in statements[0]
    assert statements[1].strip() == "SELECT 1"


def test_split_handles_tagged_dollar_quotes() -> None:
    migrate = _load_migrate()
    sql = "SELECT $tag$ a; b $tag$; SELECT 2;"
    statements = migrate.split_statements(sql)
    assert len(statements) == 2
    assert "$tag$ a; b $tag$" in statements[0]
