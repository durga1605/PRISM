#!/usr/bin/env bash
# Docstring-only pylint (C0114/C0115/C0116) — matches CI / server check.
set -euo pipefail
cd "$(dirname "$0")/.."
pylint . \
  --load-plugins=pylint_django \
  --ignore=env,.venv,venv \
  --disable=all \
  --enable=C0114,C0115,C0116
