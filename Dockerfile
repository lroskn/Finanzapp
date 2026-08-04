# syntax=docker/dockerfile:1

# ------------------------------------------------------------------------------
# Abhängigkeiten
#
# Das venv liegt bewusst unter /opt/venv und NICHT unter /app: im Dev-Setup wird
# ./ nach /app gebindmountet, und ein venv in /app wäre danach verschwunden.
# ------------------------------------------------------------------------------
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS deps

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /build
COPY pyproject.toml ./

# --no-install-project: nur die Abhängigkeiten. Der eigene Code kommt später
# per COPY und ändert diese Schicht damit nicht — der Cache überlebt jede
# Codeänderung.
RUN uv sync --no-install-project --no-dev


# pytest & Co. nur für das Dev-Image.
FROM deps AS deps-dev
RUN uv sync --no-install-project


# ------------------------------------------------------------------------------
# Gemeinsame Laufzeitbasis
# ------------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime-base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

# Nicht als root laufen. Feste UID, damit die Rechte auf den Volumes über
# Rebuilds hinweg stabil bleiben.
RUN groupadd --gid 1000 app \
 && useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash app

# /data muss im Image existieren und app gehören: Docker übernimmt beim ersten
# Mount eines leeren named volume die Rechte des darunterliegenden Verzeichnisses.
# Ohne das gehört das Volume root und der Upload scheitert mit EACCES.
RUN mkdir -p /data/receipts && chown -R app:app /data

WORKDIR /app


# ------------------------------------------------------------------------------
# Prod
# ------------------------------------------------------------------------------
FROM runtime-base AS runtime

COPY --from=deps --chown=app:app /opt/venv /opt/venv
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app app ./app

USER app
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]


# ------------------------------------------------------------------------------
# Dev — Code kommt per Bind-Mount, deshalb hier kein COPY des Codes
# ------------------------------------------------------------------------------
FROM runtime-base AS dev

COPY --from=deps-dev --chown=app:app /opt/venv /opt/venv

USER app
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
