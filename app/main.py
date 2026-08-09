from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse

from app.api.router import api_router
from app.config import get_settings
from app.db.session import dispose_engine
from app.logging import configure_logging
from app.web.views import LoginRedirect, login_redirect_response
from app.web.views import router as web_router

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()

    # Beim ersten Start ist das Volume leer. Anlegen statt beim ersten Upload
    # mit einem FileNotFoundError zu scheitern.
    settings.receipts_dir.mkdir(parents=True, exist_ok=True)
    log.info("Belegablage: %s", settings.receipts_dir)

    yield

    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="Finanz-App",
        description="Selbstgehostete Ausgabenerfassung. Zugriff über Tailscale.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(api_router)
    app.include_router(web_router)

    @app.exception_handler(LoginRedirect)
    async def _login_redirect(request: Request, exc: LoginRedirect) -> RedirectResponse:
        """Nicht angemeldet auf einer HTML-Seite → 303 auf /login.

        Die Dependency kann selbst keinen Response liefern, deshalb der Umweg
        über eine Exception. Für ``/api/*`` gilt das **nicht** — dort bleibt es
        bei 401, weil ein Shortcut mit einer Weiterleitung nichts anfangen kann.
        """
        return login_redirect_response(exc)

    return app


app = create_app()
