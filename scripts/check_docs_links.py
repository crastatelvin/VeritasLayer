#!/usr/bin/env python3
"""Check relative Markdown links and heading anchors in the v2 documentation.

External URLs are not fetched (CI must not depend on third-party sites);
relative file links, fragment anchors and fenced-code exclusions are validated.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
TARGET_FILES = ("README.md", "AGENTS.md", "apps/web/README.md")
TARGET_DIRS = ("docs", "packages")
EXCLUDED_PARTS = {".venv", "node_modules", ".pgdata", ".git", ".pytest_cache"}
EXTERNAL_SCHEMES = ("http://", "https://", "mailto:", "tel:", "data:")

LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
REFERENCE_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(\S+)")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE_RE = re.compile(r"`[^`]*`")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def markdown_files(root: Path = ROOT) -> list[Path]:
    files = [root / rel for rel in TARGET_FILES if (root / rel).is_file()]
    for dirname in TARGET_DIRS:
        base = root / dirname
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.md")):
            if not any(part in EXCLUDED_PARTS for part in path.relative_to(root).parts):
                files.append(path)
    return files


def _iter_content_lines(text: str) -> list[tuple[int, str]]:
    """Return (1-based line number, line) pairs outside fenced code blocks."""
    lines: list[tuple[int, str]] = []
    in_fence = False
    fence_marker = ""
    for number, line in enumerate(text.splitlines(), start=1):
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
                continue
            if marker == fence_marker:
                in_fence = False
                continue
        if not in_fence:
            lines.append((number, line))
    return lines


def extract_links(text: str) -> list[tuple[int, str]]:
    links: list[tuple[int, str]] = []
    for number, line in _iter_content_lines(text):
        without_inline_code = INLINE_CODE_RE.sub("", line)
        for match in LINK_RE.finditer(without_inline_code):
            target = match.group(1).strip("<>")
            links.append((number, target))
        reference = REFERENCE_RE.match(without_inline_code)
        if reference:
            links.append((number, reference.group(1).strip("<>")))
    return links


def slugify(heading: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", heading)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*~]", "", text)
    text = text.strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s", "-", text)


def heading_slugs(text: str) -> set[str]:
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    for _, line in _iter_content_lines(text):
        match = HEADING_RE.match(line)
        if not match:
            continue
        base = slugify(match.group(2))
        count = counts.get(base, 0)
        counts[base] = count + 1
        slugs.add(base if count == 0 else f"{base}-{count}")
    return slugs


def check_file(path: Path, root: Path, slug_cache: dict[Path, set[str]]) -> tuple[int, list[str]]:
    text = path.read_text(encoding="utf-8")
    links = extract_links(text)
    errors: list[str] = []
    for line_number, target in links:
        if not target or target.startswith(EXTERNAL_SCHEMES):
            continue
        parts = urlsplit(target)
        relative_path = unquote(parts.path)
        fragment = unquote(parts.fragment)
        destination = path if relative_path == "" else (path.parent / relative_path)
        destination = destination.resolve()
        label = f"{path.relative_to(root)}:{line_number}"

        if not destination.is_relative_to(root.resolve()):
            errors.append(f"{label}: link escapes repository: {target}")
            continue
        if not destination.exists():
            errors.append(f"{label}: missing target: {target}")
            continue
        if fragment and destination.suffix == ".md" and destination.is_file():
            if destination not in slug_cache:
                content = destination.read_text(encoding="utf-8")
                slug_cache[destination] = heading_slugs(content)
            if fragment not in slug_cache[destination]:
                target_name = relative_path or path.name
                errors.append(f"{label}: missing anchor #{fragment} in {target_name}")
    return len(links), errors


def main() -> int:
    root = ROOT
    files = markdown_files(root)
    slug_cache: dict[Path, set[str]] = {}
    total_links = 0
    all_errors: list[str] = []
    for path in files:
        count, errors = check_file(path, root, slug_cache)
        total_links += count
        all_errors.extend(errors)
    if all_errors:
        for error in all_errors:
            print(f"error: {error}", file=sys.stderr)
        print(
            f"docs link check failed: {len(all_errors)} error(s) across {len(files)} files",
            file=sys.stderr,
        )
        return 1
    print(f"docs link check passed: {total_links} links in {len(files)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
