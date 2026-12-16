# The whole system in one image, for the hosted server (docs/HOSTING.md): the API, the manager app it
# serves, and Tesseract with Hebrew for scanned PDF files. Built from the repository root:
#   docker build -t properties-manager .
# No secrets go into the image: they come from the host's environment settings when it starts.

# ---------- the manager app (apps/admin), built to static files ----------
FROM node:24-slim AS admin
WORKDIR /src/apps/admin
COPY apps/admin/package.json apps/admin/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/admin ./
# The type check also reads a few of the API's test files (answers the screens are compared with).
COPY apps/api /src/apps/api
RUN npm run build

# ---------- the API, which also serves the app ----------
FROM python:3.14-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Text recognition for scanned PDF files, with the Hebrew and English languages (app/ocr.py).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-heb tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
WORKDIR /app/api
# The libraries first, exactly as locked: rebuilt only when the lock file changes.
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY apps/api/alembic.ini ./
COPY apps/api/migrations ./migrations
COPY apps/api/app ./app
COPY apps/api/scripts/hosted/start.sh ./start.sh
COPY --from=admin /src/apps/admin/dist /app/admin

# Runs as a user without rights to change its own code.
RUN useradd --system --uid 10001 --no-create-home app && chmod 0555 start.sh
USER app

ENV PATH="/app/api/.venv/bin:$PATH" \
    ENVIRONMENT=production \
    ADMIN_DIST=/app/admin \
    PORT=8000
EXPOSE 8000
CMD ["./start.sh"]
