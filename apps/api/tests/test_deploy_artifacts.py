"""Deployment artifacts: structural checks for Docker, compose, Helm and Terraform.

These tests check the artifacts' structure and cross-references. Image builds and
Helm/Terraform applies are separate release-environment checks;
`scripts/restore_drill.py` provides executable DR evidence.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
DEPLOY = ROOT / "deploy"


def test_compose_is_well_formed_and_uses_no_latest_tags() -> None:
    compose = yaml.safe_load((DEPLOY / "compose.yaml").read_text())
    services = compose["services"]
    assert {"postgres", "migrate", "api", "worker", "web"} <= set(services)
    assert services["worker"]["command"] == ["vl-worker"]
    text = (DEPLOY / "compose.yaml").read_text()
    assert ":latest" not in text
    # postgres:18+ keeps data in a major-version subdirectory, so the volume
    # must target the parent directory or the server refuses to start.
    assert "pgdata:/var/lib/postgresql\n" in text
    assert "pgdata:/var/lib/postgresql/data" not in text
    # Secrets are required from the environment, never hardcoded defaults.
    assert "${VERITAS_SESSION_SECRET:?" in text
    assert "${VERITAS_API_KEY_PEPPER:?" in text
    assert (DEPLOY / "Dockerfile.api").is_file()
    assert (DEPLOY / "Dockerfile.web").is_file()
    dockerignore = (ROOT / ".dockerignore").read_text()
    for excluded in (".git", ".venv", "node_modules", ".pgdata", ".data"):
        assert excluded in dockerignore


def test_dockerfiles_run_non_root_and_pin_node_python() -> None:
    api = (DEPLOY / "Dockerfile.api").read_text()
    assert re.search(r"^USER 10001:10001$", api, re.MULTILINE)
    assert '"uvicorn", "veritas_api.main:app"' in api
    # Dependencies and workspace members install in separate layers; the
    # dependency layer must not install members, and the runtime install must
    # not be editable or the packages would be missing from the image.
    assert "--no-install-workspace" in api
    assert "uv sync --frozen --no-dev --all-packages --no-editable" in api
    assert "COPY packages/verifier/README.md packages/verifier/README.md" in api
    assert "COPY packages/sdk-python/README.md packages/sdk-python/README.md" in api
    assert ":latest" not in api
    web = (DEPLOY / "Dockerfile.web").read_text()
    assert "FROM nginx:" in web
    assert ":latest" not in web
    nginx = (DEPLOY / "nginx.conf").read_text()
    assert "proxy_buffering off" in nginx  # SSE live tail
    assert "try_files $uri $uri/ /index.html" in nginx
    # Everything the dev Vite proxy forwards must also be proxied on the
    # container web origin, or the SPA catch-all answers with HTML instead.
    vite = (ROOT / "apps" / "web" / "vite.config.ts").read_text()
    for path in ("/v1", "/healthz", "/readyz"):
        assert f'"{path}"' in vite
        assert path in nginx


def test_helm_chart_is_consistent() -> None:
    chart = yaml.safe_load((DEPLOY / "helm" / "veritaslayer" / "Chart.yaml").read_text())
    assert chart["apiVersion"] == "v2"
    values = yaml.safe_load((DEPLOY / "helm" / "veritaslayer" / "values.yaml").read_text())
    assert values["image"]["tag"] == chart["appVersion"]
    templates = DEPLOY / "helm" / "veritaslayer" / "templates"
    helpers = (templates / "_helpers.tpl").read_text()
    defined = set(re.findall(r'define "([^"]+)"', helpers))
    assert {"veritaslayer.fullname", "veritaslayer.labels", "veritaslayer.env"} <= defined
    used: set[str] = set()
    for path in templates.glob("*.yaml"):
        text = path.read_text()
        assert text.count("{{") == text.count("}}"), path.name
        used |= set(re.findall(r'include "([^"]+)"', text))
    assert used <= defined, f"templates include undefined helpers: {used - defined}"
    for required in (
        "deployment-api.yaml",
        "deployment-worker.yaml",
        "service.yaml",
        "secret.yaml",
    ):
        assert (templates / required).is_file()


def test_terraform_skeleton_has_core_resources() -> None:
    main = (DEPLOY / "terraform" / "main.tf").read_text()
    for resource in (
        "aws_vpc",
        "aws_db_instance",
        "aws_s3_bucket",
        "aws_s3_bucket_object_lock_configuration",
        "aws_kms_key",
    ):
        assert f'resource "{resource}"' in main, resource
    assert 'engine                       = "postgres"' in main or (
        "engine " in main and '"postgres"' in main
    )
    outputs = (DEPLOY / "terraform" / "outputs.tf").read_text()
    assert re.findall(r"^output ", outputs, re.MULTILINE)
    assert all("description =" in line for line in outputs.splitlines() if "description" in line)


def test_backup_and_restore_scripts_are_present_and_safe() -> None:
    backup = (ROOT / "scripts" / "backup.sh").read_text()
    restore = (ROOT / "scripts" / "restore.sh").read_text()
    assert "set -euo pipefail" in backup
    assert "set -euo pipefail" in restore
    assert "pg_dump" in backup
    assert "pg_restore" in restore
    assert "restore_replay.py" in restore
    drill = ROOT / "scripts" / "restore_drill.py"
    assert drill.is_file()
    assert "key_destruction_replay" in drill.read_text()
