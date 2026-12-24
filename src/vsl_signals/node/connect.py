"""Connects the models a rules file declares.

A model is sent text and a list of actions, and answers with one step. It is
never given the actions themselves, so everything it wants goes through the
rules. Nothing here tries again by itself: that is for the retry rule.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from .ai import ModelFailed, Reply, same_model
from .rules import Model
from .runner import Ask, Say

OPENAI = "https://api.openai.com/v1"
CLAUDE = "https://api.anthropic.com/v1"
LONGEST_ANSWER = 16000                              # tokens. Claude needs a number, and its thinking counts too
SCHEMA = {"text": "string", "number": "number", "whole number": "integer", "yes/no": "boolean"}

STEP = "You are an agent working on a job. Do one step at a time."
NATIVE = "Use one tool, or answer with a message when there is nothing left to do."
AS_TEXT = """To use a tool, answer with only this JSON: {"action": "<tool>", "args": {<its arguments>}}
When there is nothing left to do, answer with only this JSON: {"say": "<your message>"}"""
RULES = """If a tool says a person can allow something and that is all a request breaks, use the tool anyway. That sends it to a person to decide.
A result with status "waiting" is with a person, and you will be told when they decide. Say so, and don't ask again.
If something is refused, don't try to get round it."""


def prompt(messages: list, tools: list, about: str, native: bool = False) -> str:
    """The job so far, in words. It is all sent each time, so a restart or another model loses nothing."""
    listed = [] if native else ["Tools:\n" + json.dumps(tools, indent=1)]
    return "\n\n".join([STEP, NATIVE if native else AS_TEXT, RULES, *([about] if about else []), *listed,
                        "So far:\n" + "\n".join(json.dumps(m, default=float) for m in messages),
                        "Your next step:" if native else "Your next step, as JSON:"])


def understand(text: str) -> Ask | Say:
    """The model's step. Anything that isn't one counts as talking, which does nothing."""
    try:
        step = json.JSONDecoder().raw_decode(text[text.index("{"):])[0]
    except ValueError:
        step = {}
    if "action" in step:
        return Ask(step["action"], step.get("args") or {})
    return Say(str(step.get("say", text)))


def _tools(tools: list) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Each action as name, words and a schema, and the action each name stands for."""
    out, names = [], {}
    for i, t in enumerate(tools):
        name = t["name"] if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", t["name"]) else f"tool_{i + 1}"
        about = [t["about"] or t["name"], *(f"A person can allow an exception to: {x}" for x in t.get("a_person_can_allow", []))]
        names[name] = t["name"]
        out.append({"name": name, "about": ". ".join(about), "schema": {
            "type": "object", "properties": {k: {"type": SCHEMA[kind]} for k, kind in t["args"].items()},
            "required": list(t["args"]), "additionalProperties": False}})
    return out, names


class _StayHere(urllib.request.HTTPRedirectHandler):
    """The rules say where the conversation goes. A service can't send it, or the key, anywhere else."""

    def redirect_request(self, *_: Any) -> None:
        return None


_WEB = urllib.request.build_opener(_StayHere)


def _post(url: str, headers: Mapping[str, str], body: Mapping[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
    try:
        with _WEB.open(request, timeout=120) as answer:
            found = json.load(answer)
    except urllib.error.HTTPError as error:
        raise _failed(error.code, (error.headers or {}).get("x-should-retry")) from None
    except (TimeoutError, OSError, http.client.HTTPException) as error:
        slow = isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError)
        raise ModelFailed("timed out" if slow else "service down", type(error).__name__) from None
    except ValueError:
        raise ModelFailed("bad answer", "it was not JSON") from None
    if not isinstance(found, dict):
        raise ModelFailed("bad answer", "it was not what was expected")
    return found


def _failed(code: int, try_again: str | None = None) -> ModelFailed:
    said = f"the service answered {code}"
    if code in (401, 402, 403):
        return ModelFailed("not allowed", said)
    if try_again == "false":                        # the provider says that trying again won't help
        return ModelFailed("bad request", said)
    if code in (429, 529):
        return ModelFailed("too busy", said)
    if code in (408, 504):
        return ModelFailed("timed out", said)
    return ModelFailed("service down" if code >= 500 else "bad request", said)


def _key(model: Model) -> str:
    key = os.environ.get(model.key_from, "").strip()
    if not key:
        raise ModelFailed("not allowed", f"the environment variable {model.key_from} is not set")
    if not (key.isascii() and key.isprintable()):
        raise ModelFailed("not allowed", f"the environment variable {model.key_from} does not hold a key")
    return key


def _whole(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def connection(model: Model, about: str = "") -> Callable[[list, list], Reply]:
    """The function that asks this model for one step."""
    ask = {"claude": _claude, "claude code": _claude_code}.get(model.provider, _openai_style)

    def next_step(messages: list, tools: list) -> Reply:
        try:
            return ask(model, about, messages, tools)
        except (KeyError, IndexError, TypeError, AttributeError) as error:
            raise ModelFailed("bad answer", f"it was not what was expected ({type(error).__name__})") from None
    return next_step


def _openai_style(model: Model, about: str, messages: list, tools: list) -> Reply:
    native = model.tools == "native"
    listed, names = _tools(tools)
    body: dict[str, Any] = {"model": model.name, "messages": [{"role": "user", "content": prompt(messages, tools, about, native)}]}
    if native and listed:
        body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["about"], "parameters": t["schema"]}}
                         for t in listed]
    found = _post((model.url or OPENAI).rstrip("/") + "/chat/completions",
                  {"Authorization": f"Bearer {_key(model)}"} if model.key_from else {}, body)
    choice, used = found["choices"][0], found.get("usage") or {}
    said = choice["message"]
    if said.get("refusal") or choice.get("finish_reason") == "content_filter":
        raise ModelFailed("declined", "the model declined to answer")
    if choice.get("finish_reason") == "length":
        raise ModelFailed("cut short", "the answer was too long")
    if said.get("tool_calls"):
        call = said["tool_calls"][0]["function"]    # one step at a time
        try:
            args = json.loads(call["arguments"] or "{}")
        except ValueError:
            args = {}                               # the agent is told what the action needs
        step = Ask(names.get(call["name"], call["name"]), args)
    else:
        text = said.get("content") or ""
        step = understand(text) if not native or text.lstrip().startswith("{") else Say(text)
    return Reply(step, _whole(used.get("prompt_tokens")), _whole(used.get("completion_tokens")), found.get("model"))


def _claude(model: Model, about: str, messages: list, tools: list) -> Reply:
    native = model.tools == "native"
    listed, names = _tools(tools)
    body: dict[str, Any] = {"model": model.name, "max_tokens": LONGEST_ANSWER,
                            "messages": [{"role": "user", "content": prompt(messages, tools, about, native)}]}
    if native and listed:
        body["tools"] = [{"name": t["name"], "description": t["about"], "input_schema": t["schema"]} for t in listed]
        body["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
    found = _post(CLAUDE + "/messages", {"x-api-key": _key(model), "anthropic-version": "2023-06-01"}, body)
    if found.get("stop_reason") == "refusal":
        raise ModelFailed("declined", "the model declined to answer")
    if found.get("stop_reason") not in ("end_turn", "tool_use", "stop_sequence"):
        raise ModelFailed("cut short", f"the answer stopped early ({found.get('stop_reason')})")
    call = next((b for b in found["content"] if b["type"] == "tool_use"), None)
    text = "".join(b["text"] for b in found["content"] if b["type"] == "text")
    step = Ask(names.get(call["name"], call["name"]), call["input"]) if call else Say(text) if native else understand(text)
    return Reply(step, _all_in(found.get("usage")), _whole((found.get("usage") or {}).get("output_tokens")), found.get("model"))


def _all_in(used: Any) -> int | None:
    """Everything sent, including what the provider had kept from before."""
    if not isinstance(used, Mapping) or _whole(used.get("input_tokens")) is None:
        return None
    return sum(_whole(used.get(k)) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))


def _claude_code(model: Model, about: str, messages: list, tools: list) -> Reply:
    """Claude Code as a plain model: no tools, no settings, an empty folder, and no tries of its own."""
    if not re.fullmatch(r"[\w.-]+", model.name):
        raise ModelFailed("bad request", "that is not a model name")
    program = shutil.which("claude")
    if not program:
        raise ModelFailed("not allowed", "Claude Code is not installed")
    settings = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_RETRY_WATCHDOG"} | {"CLAUDE_CODE_MAX_RETRIES": "0"}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty:
        try:
            done = subprocess.run(
                [program, "-p", "--model", model.name, "--tools=", "--strict-mcp-config", "--setting-sources=",
                 "--no-session-persistence", "--system-prompt", "You are an agent.", "--output-format", "json"],
                input=prompt(messages, tools, about), capture_output=True, encoding="utf-8", cwd=empty, timeout=180, env=settings)
        except subprocess.TimeoutExpired:
            raise ModelFailed("timed out", "Claude Code took too long") from None
    try:
        found = json.loads(done.stdout[done.stdout.index("{"):])
    except ValueError:
        raise ModelFailed("bad answer", "Claude Code gave no answer") from None
    if found.get("is_error"):
        code = found.get("api_error_status")
        raise _failed(code) if isinstance(code, int) else ModelFailed("bad answer", "Claude Code reported an error")
    if found.get("stop_reason") == "refusal":
        raise ModelFailed("declined", "the model declined to answer")
    names = list(found.get("modelUsage") or {})     # it may use a small model too, for its own work
    answered = next((n for n in names if same_model(model.name, n)), names[0] if names else None)
    return Reply(understand(found["result"]), _all_in(found.get("usage")), _whole((found.get("usage") or {}).get("output_tokens")), answered)
