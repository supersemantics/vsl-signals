"""The connections to AI models, against a pretend service."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from vsl_signals.node import Ask, ModelFailed, Say, connect
from vsl_signals.node.rules import Model

HELLO = [{"from": "goal", "text": "Say hello"}]
TOOLS = [{"name": "refund", "about": "Pay back", "args": {"order": "text", "amount": "number", "n": "whole number", "ok": "yes/no"},
          "a_person_can_allow": ["Over $500"]}, {"name": "do it now!", "about": "", "args": {}}]


@pytest.fixture
def serve():
    """serve(body, code) starts a service, and returns its address and what it was sent."""
    servers = []

    def start(body, code=200, **headers):
        got = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                got.append((self.path, dict(self.headers.items()), sent))
                out = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                for k, v in {"Content-Length": str(len(out)), **headers}.items():
                    self.send_header(k.replace("_", "-"), v)
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST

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


def ask(provider, url="", key="", tools=TOOLS, about="Be kind", **more):
    return connect.connection(Model("M", provider, "big", "r", "normally", 1, (), 0, url=url, key_from=key, **more), about)(HELLO, tools)


def openai(message, finish="stop", **more):
    return {"model": "big-2026-01-01", "choices": [{"message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 2}, **more}


def claude(*content, stop="end_turn"):
    return {"model": "big", "content": list(content), "stop_reason": stop,
            "usage": {"input_tokens": 5, "cache_read_input_tokens": 3, "output_tokens": 4}}


def test_a_service_in_the_openai_style(serve):
    call = {"function": {"name": "refund", "arguments": '{"order": "A1", "amount": 5}'}}
    url, got = serve(openai({"content": None, "tool_calls": [call, call]}, "tool_calls"))
    reply = ask("local", url)
    assert (reply.step, reply.tokens_in, reply.tokens_out, reply.answered_by) == (
        Ask("refund", {"order": "A1", "amount": 5}), 7, 2, "big-2026-01-01")
    path, headers, sent = got[0]
    assert path == "/v1/chat/completions" and "Authorization" not in headers and "Be kind" in sent["messages"][0]["content"]
    first, second = (t["function"] for t in sent["tools"])
    assert first["parameters"] == {"type": "object", "properties": {
        "order": {"type": "string"}, "amount": {"type": "number"}, "n": {"type": "integer"}, "ok": {"type": "boolean"}},
        "required": ["order", "amount", "n", "ok"], "additionalProperties": False}
    assert "Over $500" in first["description"] and second["name"] == "tool_2"


def test_a_strange_action_name_comes_back_as_it_was(serve):
    url, _ = serve(openai({"tool_calls": [{"function": {"name": "tool_2", "arguments": ""}}]}))
    assert ask("local", url).step == Ask("do it now!", {})


def test_claude_itself(serve, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "for-claude")
    url, got = serve(claude({"type": "thinking", "thinking": ""}, {"type": "text", "text": "Let me"},
                            {"type": "tool_use", "id": "t", "name": "refund", "input": {"order": "A1"}}, stop="tool_use"))
    monkeypatch.setattr(connect, "CLAUDE", url)
    reply = ask("claude", key="ANTHROPIC_API_KEY")
    assert (reply.step, reply.tokens_in, reply.tokens_out, reply.answered_by) == (Ask("refund", {"order": "A1"}), 8, 4, "big")
    path, headers, sent = got[0]
    headers = {k.lower(): v for k, v in headers.items()}
    assert (path, headers["x-api-key"], headers["anthropic-version"]) == ("/v1/messages", "for-claude", "2023-06-01")
    assert sent["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True} and sent["max_tokens"] > 0
    url, _ = serve(claude({"type": "text", "text": "All done"}))
    monkeypatch.setattr(connect, "CLAUDE", url)
    assert ask("claude", key="ANTHROPIC_API_KEY").step == Say("All done")


def test_a_model_without_tool_calling(serve):
    url, got = serve(openai({"content": '```json\n{"action": "refund", "args": {"order": "A1"}}\n```'}))
    assert ask("local", url, tools=TOOLS, **{}).step == Say('```json\n{"action": "refund", "args": {"order": "A1"}}\n```')
    model = Model("M", "local", "big", "r", "normally", 1, (), 0, url=url, tools="as text")
    assert connect.connection(model)(HELLO, TOOLS).step == Ask("refund", {"order": "A1"})
    assert "tools" not in got[-1][2] and '"refund"' in got[-1][2]["messages"][0]["content"]


@pytest.mark.parametrize("code, headers, kind", [
    (429, {}, "too busy"), (529, {}, "too busy"), (429, {"x_should_retry": "false"}, "bad request"), (500, {}, "service down"),
    (503, {}, "service down"), (408, {}, "timed out"), (504, {}, "timed out"), (401, {}, "not allowed"), (403, {}, "not allowed"),
    (400, {}, "bad request"), (404, {}, "bad request")])
def test_each_failure_has_its_own_name(serve, code, headers, kind):
    url, got = serve({"error": {"message": "secret words"}}, code, **headers)
    with pytest.raises(ModelFailed) as failed:
        ask("local", url)
    assert failed.value.kind == kind and "secret" not in str(failed.value) and len(got) == 1      # it never tries again by itself


@pytest.mark.parametrize("body, kind", [
    (openai({"content": "half an ans"}, "length"), "cut short"), (openai({"refusal": "No"}), "declined"),
    (openai({"content": ""}, "content_filter"), "declined"), ({"choices": []}, "bad answer"), ([], "bad answer"),
    (b"<html>", "bad answer"), (openai(None), "bad answer")])
def test_an_answer_that_can_not_be_used(serve, body, kind):
    url, _ = serve(body)
    with pytest.raises(ModelFailed) as failed:
        ask("local", url)
    assert failed.value.kind == kind


@pytest.mark.parametrize("stop, kind", [("refusal", "declined"), ("max_tokens", "cut short"), ("server_timeout", "cut short")])
def test_claude_stopping_early(serve, monkeypatch, stop, kind):
    monkeypatch.setenv("K", "k")
    monkeypatch.setattr(connect, "CLAUDE", serve(claude({"type": "text", "text": "hm"}, stop=stop))[0])
    with pytest.raises(ModelFailed) as failed:
        ask("claude", key="K")
    assert failed.value.kind == kind


def test_nobody_there():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(ModelFailed) as failed:
        ask("local", f"http://127.0.0.1:{port}/v1")
    assert failed.value.kind == "service down"


def test_the_conversation_and_the_key_go_nowhere_else(serve, monkeypatch):
    monkeypatch.setenv("OTHER_KEY", "for-other")
    end, reached = serve(openai({"content": "Hi"}))
    url, got = serve({}, 307, Location=end)
    with pytest.raises(ModelFailed):
        ask("another service", url, "OTHER_KEY")
    assert got[0][1]["Authorization"] == "Bearer for-other" and reached == []


def test_claude_code_makes_no_tries_of_its_own(monkeypatch):
    seen = {}
    said = {"is_error": False, "result": '{"say": "Hi"}', "stop_reason": "end_turn", "modelUsage": {"small": {}, "big": {}},
            "usage": {"input_tokens": 1, "cache_creation_input_tokens": 2, "output_tokens": 3}}

    def run(command, **options):
        seen.update(command=command, **options)
        return type("Done", (), {"stdout": json.dumps(said)})
    monkeypatch.setattr(connect.shutil, "which", lambda name: "claude")
    monkeypatch.setattr(connect.subprocess, "run", run)
    monkeypatch.setenv("CLAUDE_CODE_RETRY_WATCHDOG", "1")
    reply = ask("claude code")
    assert (reply.step, reply.tokens_in, reply.tokens_out, reply.answered_by) == (Say("Hi"), 3, 3, "big")
    assert seen["env"]["CLAUDE_CODE_MAX_RETRIES"] == "0" and "CLAUDE_CODE_RETRY_WATCHDOG" not in seen["env"]
    assert "--tools=" in seen["command"]
    said.update(is_error=True, api_error_status=529)
    with pytest.raises(ModelFailed, match="too busy"):
        ask("claude code")


@pytest.mark.parametrize("text, step", [
    ('{"say": "Hi"}', Say("Hi")), ('```json\n{"action": "refund", "args": {"a": 1}}\n```', Ask("refund", {"a": 1})),
    ('{"action": "x"} {"action": "y"}', Ask("x", {})), ("No JSON", Say("No JSON")), ("{broken", Say("{broken"))])
def test_replies_are_understood(text, step):
    assert connect.understand(text) == step


@pytest.mark.parametrize("provider", ["claude", "openai"])
@pytest.mark.parametrize("trouble", ["none", "refused", "repeats it", "redirect", "nobody there", "bad key"])
def test_a_key_is_never_written_anywhere(serve, tmp_path, monkeypatch, capfd, caplog, provider, trouble):
    """Runs a whole agent, then looks for the key in every file it made and everything it said."""
    from helping import approved, with_model
    from shop import ANA, rules
    from vsl_signals.node import Node
    key = ("sk-ant-api03-" if provider == "claude" else "some-other-kind.") + "aB3" * 20 + ("\nx" if trouble == "bad key" else "")
    monkeypatch.setenv("THE_KEY", key)
    good = claude({"type": "text", "text": "Hi"}) if provider == "claude" else openai({"content": "Hi"})
    good["model"] = "script"
    elsewhere, reached = serve(good)
    url, got = {"none": lambda: serve(good), "refused": lambda: serve({"error": {"message": f"bad key {key}"}}, 401),
                "repeats it": lambda: serve({**good, "model": key}), "redirect": lambda: serve({}, 302, Location=elsewhere),
                "nobody there": lambda: ("http://127.0.0.1:9/v1", []), "bad key": lambda: serve(good)}[trouble]()
    monkeypatch.setattr(connect, provider.upper(), url)
    book = with_model(rules(rule=[]), provider=provider, key_from="THE_KEY", retry={"most_tries": 1})
    node = Node("a", rules=book, approval=approved(book), actions=[], state=tmp_path / "s", who_is=str, durable=False)
    run = node.run("Say hi", caller=ANA)
    assert run.status == ("finished" if trouble == "none" else "stopped") and reached == []
    if trouble in ("none", "refused"):
        assert any(key in v for v in got[0][1].values()) and key not in json.dumps(got[0][2])       # sent as a header, never in the text
    said = "".join(capfd.readouterr()) + caplog.text + repr(run) + repr(node.ai_calls()) + repr(vars(node))
    kept = b"".join(f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())
    assert kept and b"aB3aB3" not in kept and "aB3aB3" not in said


def test_a_key_in_your_own_functions_error_is_not_kept(tmp_path):
    from shop import ANA, shop

    def model(messages, tools):
        raise RuntimeError("could not sign in with sk-ant-api03-" + "aB3" * 20)
    run = shop(tmp_path, model=model).run("x", caller=ANA)
    kept = b"".join(f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())
    assert run.status == "stopped" and "<key removed>" in run.why and b"aB3aB3" not in kept
