"""Tests for the documentation link checker script."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[3]


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "vl_check_docs_links", ROOT / "scripts" / "check_docs_links.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_slugify_matches_github_heading_slugs() -> None:
    script = _load_script()
    assert script.slugify("10. UI/UX design") == "10-uiux-design"
    assert script.slugify("🔒 Security & Compliance") == "-security--compliance"
    assert script.slugify("The `event_hash` formula") == "the-event_hash-formula"
    assert script.slugify("License") == "license"


def test_heading_slugs_deduplicate_and_skip_fences() -> None:
    script = _load_script()
    text = "# Title\n## Repeat\n## Repeat\n```md\n## Not a heading\n```\n"
    assert script.heading_slugs(text) == {"title", "repeat", "repeat-1"}


def test_check_file_validates_relative_links_and_anchors(tmp_path: Path) -> None:
    script = _load_script()
    root = tmp_path.resolve()
    (root / "guide.md").write_text("# Guide\n\n## Setup steps\n", encoding="utf-8")
    doc = root / "doc.md"
    doc.write_text(
        "[ok](guide.md#setup-steps)\n"
        "[bad](missing.md)\n"
        "[anchor](guide.md#nope)\n"
        "[external](https://example.com/missing)\n"
        "[reference]: guide.md\n"
        "`[inline code](ignored.md)`\n"
        "```md\n[fenced](ignored.md)\n```\n",
        encoding="utf-8",
    )

    count, errors = script.check_file(doc, root, {})
    assert count == 5
    assert errors == [
        "doc.md:2: missing target: missing.md",
        "doc.md:3: missing anchor #nope in guide.md",
    ]


def test_check_file_rejects_paths_escaping_repository(tmp_path: Path) -> None:
    script = _load_script()
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    (tmp_path / "outside.md").write_text("# Outside\n", encoding="utf-8")
    doc = root / "doc.md"
    doc.write_text("[escape](../outside.md)\n", encoding="utf-8")

    count, errors = script.check_file(doc, root, {})
    assert count == 1
    assert errors == ["doc.md:1: link escapes repository: ../outside.md"]


def test_repository_docs_have_no_broken_links() -> None:
    script = _load_script()
    assert script.main() == 0
