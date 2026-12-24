"""The ready-made connections to AI models, against a pretend service."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "examples" / "start_here"))
import agent  # noqa: E402
from vsl_signals import Ask, Say  # noqa: E402
from vsl_signals.models import chat, claude_code, understand  # noqa: E402


@pytest.fixture
def serve():
    """serve(reply) starts a service and returns its address and what it was sent."""
    servers = []

    def start(reply=None, redirect=None):
        got = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                got.append((self.path, self.headers.get("Authorization"), body))
                if redirect:
                    self.send_response(302)
                    self.send_header("Location", redirect)
                    self.end_headers()
                    return
                self.answer(reply(len(got)))

            def do_GET(self):
                got.append((self.path, self.headers.get("Authorization"), None))
                self.answer('{"say": "Hi"}')

            def answer(self, text):
                body = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}/v1", got
    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


HELLO = [{"from": "goal", "text": "Say hello"}]


def test_an_agent_runs_on_a_connected_model_and_the_rules_still_decide(serve, tmp_path):
    asks = ['{"action": "give_discount", "args": {"percent": -10}}', '{"action": "give_discount", "args": {"percent": 10}}',
            '{"say": "Done"}']
    url, got = serve(lambda n: asks[n - 1])
    run = agent.build(tmp_path / "state", chat("any", url, about="You run a shop.")).run("A discount?", caller={"id": "ana"})
    assert [m["status"] for m in run.messages if m["from"] == "result"] == ["refused", "done"]
    assert (run.status, run.answer, list(agent.SHOP.discounts.values())) == ("finished", "Done", [("ana", 10)])
    assert got[0][0] == "/v1/chat/completions" and "You run a shop." in got[0][2]["messages"][0]["content"]


def test_the_key_goes_only_where_it_was_meant_to(serve, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "for-openai")
    monkeypatch.setenv("OTHER_KEY", "for-other")
    url, got = serve(lambda n: '{"say": "Hi"}')
    assert chat("any", url + "/")(HELLO, []) == Say("Hi")
    chat("any", url, "OTHER_KEY")(HELLO, [])
    assert [key for _, key, _ in got] == [None, "Bearer for-other"]
    first, sent = serve(redirect=url)
    chat("any", first, "OTHER_KEY")(HELLO, [])
    assert sent[0][1] == "Bearer for-other" and got[-1][1] is None


def test_a_missing_key_is_said_at_the_start(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY is not set"):
        chat("any")


@pytest.mark.parametrize("text, step", [
    ('{"say": "Hi"}', Say("Hi")), ('```json\n{"action": "refund", "args": {"a": 1}}\n```', Ask("refund", {"a": 1})),
    ('{"action": "x"} {"action": "y"}', Ask("x", {})), ("No JSON", Say("No JSON")), ("{broken", Say("{broken"))])
def test_replies_are_understood(text, step):
    assert understand(text) == step


def test_a_model_name_is_only_a_name():
    with pytest.raises(ValueError):
        claude_code("x & del")
