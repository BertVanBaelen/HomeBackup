import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from homebackup import ha


@pytest.fixture
def server(monkeypatch):
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"], seen["auth"] = self.path, self.headers["Authorization"]
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(404 if seen["body"].get("entity_id") == "script.missing" else 200)
            self.end_headers()
            self.wfile.write(b"[]")

        def do_DELETE(self):
            seen["deleted"] = self.path
            self.send_response(404 if self.path.endswith("gone") else 500 if self.path.endswith("broken") else 200)
            self.end_headers()  # no body: the answer is not read

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(ha, "BASE", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "tok")
    yield seen
    srv.shutdown()


def test_call_script_posts_script_turn_on_with_variables(server):
    assert ha.call_script("script.backup_ok", {"item": "Docs", "files": 3}) is None
    assert server["path"] == "/core/api/services/script/turn_on" and server["auth"] == "Bearer tok"
    assert server["body"] == {"entity_id": "script.backup_ok", "variables": {"item": "Docs", "files": 3}}


def test_call_script_reports_errors_instead_of_raising(server, monkeypatch):
    assert "404" in ha.call_script("script.missing", {})
    monkeypatch.setattr(ha, "BASE", "http://127.0.0.1:1")
    assert ha.call_script("script.x", {})
    monkeypatch.delenv("SUPERVISOR_TOKEN")
    assert ha.call_script("script.x", {}) == "Home Assistant API not available"


def test_call_script_refuses_anything_but_a_script(server):
    assert ha.call_script("light.kitchen", {}) and "path" not in server


def test_set_state_posts_and_removes_entities(server, monkeypatch):
    ha.set_state("sensor.homebackup_it5_last_result", {"state": "success", "attributes": {}})
    assert server["path"] == "/core/api/states/sensor.homebackup_it5_last_result"
    assert server["body"] == {"state": "success", "attributes": {}}
    ha.set_state("sensor.homebackup_it5_next_run", None)
    assert server["deleted"] == "/core/api/states/sensor.homebackup_it5_next_run"
    ha.set_state("sensor.gone", None)  # already removed is fine
    with pytest.raises(OSError):
        ha.set_state("sensor.broken", None)
    monkeypatch.delenv("SUPERVISOR_TOKEN")
    ha.set_state("sensor.x", None)  # outside HA: nothing
