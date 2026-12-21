"""Lazily constructed process services shared through ``app.state``.

Construction happens on first use so importing/creating the app never touches the
filesystem (tests and docs generation stay side-effect free), and so a misconfigured
deployment fails when the feature is used with a clear error.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from fastapi import Request

from .crypto import LocalKeyProvider
from .settings import Settings
from .storage import LocalFSStore, ObjectStore


def build_object_store(settings: Settings) -> ObjectStore:
    if settings.object_store != "local":
        raise NotImplementedError(
            "S3 object storage is not implemented yet (M4.9); use VERITAS_OBJECT_STORE=local"
        )
    return LocalFSStore(Path(settings.data_dir) / "objects")


def build_key_provider(settings: Settings) -> LocalKeyProvider:
    if settings.key_provider != "local":
        raise NotImplementedError(
            f"key provider {settings.key_provider!r} is not implemented yet (M4.9)"
        )
    return LocalKeyProvider(
        Path(settings.data_dir) / "keys",
        env=settings.env,
        allow_local_keys=settings.allow_local_keys,
    )


def get_object_store(request: Request) -> ObjectStore:
    store = getattr(request.app.state, "object_store", None)
    if store is None:
        store = build_object_store(request.app.state.settings)
        request.app.state.object_store = store
    return cast(ObjectStore, store)


def get_key_provider(request: Request) -> LocalKeyProvider:
    provider = getattr(request.app.state, "key_provider", None)
    if provider is None:
        provider = build_key_provider(request.app.state.settings)
        request.app.state.key_provider = provider
    return cast(LocalKeyProvider, provider)
