#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -c "import fastapi,uvicorn,numpy,PIL,scipy,multipart,sqlalchemy,argon2" >/dev/null 2>&1 || python3 -m pip install -r requirements-web.txt
python3 app.py
