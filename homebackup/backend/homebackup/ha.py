"""Home Assistant via the Supervisor proxy (needs `homeassistant_api: true`). Outside HA every call returns None."""

import json
import os
import re
import urllib.error
import urllib.request

BASE = "http://supervisor"
SCRIPT_ID = r"script\.[a-z0-9_]+"
NO_API = "Home Assistant API not available"


def _request(path: str, body: dict | None = None, method: str | None = None, answer: bool = True):
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    headers = {"Authorization": f"Bearer {token}"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    req = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
        return json.load(r) if answer else None


def _get(path: str):
    try:
        return _request(path)
    except (OSError, ValueError):
        return None


def time_zone() -> str:
    return (_get("/core/api/config") or {}).get("time_zone") or os.environ.get("TZ") or "UTC"


def scripts() -> list[str] | None:
    states = _get("/core/api/states")
    return None if states is None else sorted(s["entity_id"] for s in states if s["entity_id"].startswith("script."))


def call_script(entity_id: str, variables: dict) -> str | None:
    """Starts a HA script without waiting for it. Returns None on success, else a short error (never raises)."""
    if not re.fullmatch(SCRIPT_ID, entity_id):
        return f"Not a script: {entity_id}"
    if not os.environ.get("SUPERVISOR_TOKEN"):
        return NO_API
    try:
        _request("/core/api/services/script/turn_on", {"entity_id": entity_id, "variables": variables})
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except (OSError, ValueError) as e:
        return str(e) or type(e).__name__
    return None


def set_state(entity_id: str, state: dict | None):
    """Sets an entity's state ({"state", "attributes"}), or removes it when state is None (already gone is fine).
    Raises OSError when Home Assistant cannot be reached or refuses; does nothing outside HA."""
    path = f"/core/api/states/{entity_id}"
    try:
        _request(path, state, None if state is not None else "DELETE", answer=False)
    except urllib.error.HTTPError as e:
        if not (state is None and e.code == 404):
            raise
