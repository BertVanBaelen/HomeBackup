"""Regenerate the committed OpenAPI file and the frontend types from the FastAPI app (CI task 2.3).

Run from the repository root with the backend installed:  python .github/scripts/gen_api.py
CI then fails on any `git diff` under homebackup/frontend/src/api/ (a stale file).

The app's version is not part of the check: `info.version` is copied from the committed file, so a
release (which bumps it) does not make the check fail. Same output format as backend/scripts_sample.py.
Pass an output path to write only the OpenAPI file there (no types, no change to the repository).
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from homebackup.main import create_app
from homebackup.store import Store

FRONTEND = Path(__file__).resolve().parents[2] / "homebackup" / "frontend"
OPENAPI = FRONTEND / "src" / "api" / "openapi.json"

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    spec = create_app(store=Store.demo(Path(tmp), start_running=False)).openapi()
spec["info"]["version"] = json.loads(OPENAPI.read_text(encoding="utf-8"))["info"]["version"]
text = json.dumps(spec, indent=1)  # the committed file has no trailing newline

if len(sys.argv) > 1:
    Path(sys.argv[1]).write_text(text, encoding="utf-8", newline="\n")
else:
    OPENAPI.write_text(text, encoding="utf-8", newline="\n")
    subprocess.run([shutil.which("npm") or "npm", "run", "api:types"], cwd=FRONTEND, check=True)
