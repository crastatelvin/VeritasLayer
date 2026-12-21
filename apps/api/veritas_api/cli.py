"""``vl-api`` process entry point (uvicorn)."""

from __future__ import annotations


def main() -> None:
    import uvicorn

    from .settings import get_settings

    settings = get_settings()
    uvicorn.run(
        "veritas_api.main:app",
        host=settings.api_host,
        port=settings.api_port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
