"""The tools can read their data from WireMock instead of local files, and get the same answers.
A tiny stand-in server below plays WireMock using the real stub files in wiremock/mappings,
so these tests check the stubs and the client together."""
import json
import pathlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from novabank.core import tools_impl
from novabank.core.agent_clients import InProcessAgentClient
from novabank.core.workflow import process_application

MAPPINGS = pathlib.Path(__file__).resolve().parents[1] / "wiremock" / "mappings"
CUSTOMERS = ["C-1001", "C-1002", "C-1003", "C-1004", "C-1005"]


class FakeWireMock:
    def __init__(self):
        stubs = [json.loads(p.read_text()) for p in MAPPINGS.glob("*.json")]
        self.stubs = {(s["request"]["method"], s["request"]["urlPath"]): s["response"] for s in stubs}
        self.delay, self.status_override = 0.0, None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(outer.delay)
                path = self.path.split("?")[0]
                resp = outer.stubs.get(("GET", path))
                if outer.status_override:
                    code, body = outer.status_override, b"boom"
                elif resp is None:
                    code, body = 404, b"<html>No response could be found</html>"
                else:
                    code, body = resp["status"], json.dumps(resp["jsonBody"]).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def wiremock(monkeypatch):
    fake = FakeWireMock()
    yield fake
    fake.server.shutdown()


def local(fn, *args, monkeypatch):
    monkeypatch.delenv("NOVABANK_EXTERNAL_URL", raising=False)
    return fn(*args)


def test_there_is_a_stub_for_every_customer_and_service():
    names = {p.stem for p in MAPPINGS.glob("*.json")}
    for cid in CUSTOMERS:
        assert {f"credit-bureau-{cid}", f"fraud-screening-{cid}", f"document-service-{cid}"} <= names


def test_wiremock_answers_match_the_local_files(wiremock, monkeypatch):
    for cid in CUSTOMERS:
        for fn, args in [(tools_impl.get_credit_profile, (cid,)), (tools_impl.get_documents, (cid,)),
                         (tools_impl.check_fraud_signals, (cid, 6000, 5000))]:
            expected = local(fn, *args, monkeypatch=monkeypatch)
            monkeypatch.setenv("NOVABANK_EXTERNAL_URL", wiremock.url)
            assert fn(*args) == expected, (fn.__name__, cid)


def test_unknown_customer_is_not_found_not_an_error(wiremock, monkeypatch):
    monkeypatch.setenv("NOVABANK_EXTERNAL_URL", wiremock.url)
    assert tools_impl.get_credit_profile("C-9999") == {"found": False, "customer_id": "C-9999"}
    assert tools_impl.get_documents("C-9999")["found"] is False


def test_slow_or_broken_service_is_a_real_tool_failure(wiremock, monkeypatch):
    monkeypatch.setenv("NOVABANK_EXTERNAL_URL", wiremock.url)
    monkeypatch.setenv("NOVABANK_EXTERNAL_TIMEOUT", "0.3")
    wiremock.delay = 1.0
    with pytest.raises(RuntimeError, match="too slow"):
        tools_impl.get_credit_profile("C-1001")
    wiremock.delay, wiremock.status_override = 0, 503
    with pytest.raises(RuntimeError, match="503"):
        tools_impl.get_credit_profile("C-1001")
    wiremock.server.shutdown()
    wiremock.server.server_close()
    with pytest.raises(RuntimeError, match="unreachable"):
        tools_impl.get_credit_profile("C-1001")


def test_whole_workflow_gives_the_same_answer_through_wiremock(wiremock, monkeypatch):
    app = {"product": "vehicle", "amount": 20000, "term_months": 48, "stated_income": 6200, "vehicle_price": 26000, "notes": "x"}
    user = {"id": "C-1001", "name": "Maya Chen"}
    monkeypatch.delenv("NOVABANK_EXTERNAL_URL", raising=False)
    expected = process_application(app, user, "A-1", InProcessAgentClient(), "t")
    monkeypatch.setenv("NOVABANK_EXTERNAL_URL", wiremock.url)
    got = process_application(app, user, "A-1", InProcessAgentClient(), "t")
    assert got["recommendation"] == expected["recommendation"] and got["results"] == expected["results"]


def test_stub_files_match_the_data(tmp_path):
    import subprocess
    import sys
    before = {p.name: p.read_text() for p in MAPPINGS.glob("*.json")}
    subprocess.run([sys.executable, str(MAPPINGS.parents[1] / "scripts" / "gen_wiremock.py")], check=True, capture_output=True)
    assert {p.name: p.read_text() for p in MAPPINGS.glob("*.json")} == before
