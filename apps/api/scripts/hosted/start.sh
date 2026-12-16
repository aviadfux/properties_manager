#!/bin/sh
# How the hosted server starts (Dockerfile, docs/HOSTING.md): bring the database up to date, then serve the
# API and the manager app on the port the host gives. The host's free plan has no separate release step,
# so the migrations run here, before the server takes requests.
set -eu

python -m app.cli setup

# The owner's connection string is needed only for the step above: the server itself runs without it,
# so a fault in the server can never reach past row-level security. One process: the free plan has 512 MB.
exec env -u MIGRATION_DATABASE_URL uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --no-server-header
