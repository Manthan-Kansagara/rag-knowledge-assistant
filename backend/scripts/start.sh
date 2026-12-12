#!/bin/sh
set -eu

# Apply pending schema migrations before accepting traffic.
alembic upgrade head

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
