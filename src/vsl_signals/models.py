"""Connect a real AI model.

    from vsl_signals.models import chat, claude_code

    Node(..., model=chat("<model name>"))                       # OpenAI. Needs OPENAI_API_KEY
    Node(..., model=chat("llama3", "http://localhost:11434/v1"))    # one on your own machine
    Node(..., model=claude_code("claude-haiku-5-5"))            # uses Claude Code's own sign-in

A model only receives text and returns text. It is never given the actions
themselves, so everything it wants goes through the rules.

Signals talks to an AI company only if you use one of these. For any other model,
write your own function: model(messages, tools) -> Ask or Say. `prompt` and
`understand` do the wording and the reading for you.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request

from .node import Ask, Say

__all__ = ["chat", "claude_code", "prompt", "understand"]
OPENAI = "https://api.openai.com/v1"

HOW = """You are an agent working on a job. Do one step at a time.

To use a tool, answer with only this JSON: {"action": "<tool>", "args": {<its arguments>}}
When there is nothing left to do, answer with only this JSON: {"say": "<your message>"}

A tool may list rules under "a_person_can_allow". If a request breaks only those, use the tool anyway. That sends it to a person to decide.
A result with status "waiting" is with a person, and you will be told when they decide. Say so, and don't ask again.
If something is refused, don't try to get round it."""


def prompt(messages, tools, about):
    return "\n\n".join([HOW, about, "Tools:\n" + json.dumps(tools, indent=1),
                        "So far:\n" + "\n".join(json.dumps(m, default=float) for m in messages), "Your next step, as JSON:"])


def understand(text):
    """The model's step. Anything that isn't one counts as talking, which does nothing."""
    try:
        step = json.JSONDecoder().raw_decode(text[text.index("{"):])[0]
    except ValueError:
        step = {}
    if "action" in step:
        return Ask(step["action"], step.get("args") or {})
    return Say(str(step.get("say", text)))


def chat(name, url=OPENAI, key_from=None, about=""):
    """Any service with an OpenAI-style chat endpoint.

    key_from is the name of the environment variable that holds the key, never the
    key itself. OpenAI's is OPENAI_API_KEY. Another service is sent a key only if
    you name one. about is what the agent should know about its job.
    """
    url = url.rstrip("/")
    if url == OPENAI:
        key_from = key_from or "OPENAI_API_KEY"
    if key_from and not os.environ.get(key_from):
        raise ValueError(f"The environment variable {key_from} is not set")

    def model(messages, tools):
        body = json.dumps({"model": name, "messages": [{"role": "user", "content": prompt(messages, tools, about)}]})
        request = urllib.request.Request(f"{url}/chat/completions", body.encode(), {
            "Content-Type": "application/json"})
        if key_from:                                    # not passed on if the service redirects us elsewhere
            request.add_unredirected_header("Authorization", f"Bearer {os.environ[key_from]}")
        with urllib.request.urlopen(request, timeout=120) as reply:
            return understand(json.load(reply)["choices"][0]["message"]["content"] or "")
    return model


def claude_code(name, about=""):
    """Claude Code as a plain model: no tools, no settings, an empty folder."""
    if not re.fullmatch(r"[\w.-]+", name):
        raise ValueError("That is not a model name")
    program = shutil.which("claude")
    if not program:
        raise FileNotFoundError("Claude Code is not installed")

    def model(messages, tools):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty:
            done = subprocess.run(
                [program, "-p", "--model", name, "--tools=", "--strict-mcp-config", "--setting-sources=",
                 "--no-session-persistence", "--system-prompt", "You are an agent.", "--output-format", "json"],
                input=prompt(messages, tools, about), capture_output=True, encoding="utf-8", cwd=empty, timeout=180)
        try:
            reply = json.loads(done.stdout[done.stdout.index("{"):])
        except ValueError:
            raise ConnectionError(f"Claude Code gave no answer: {done.stderr[-300:]}") from None
        if reply.get("is_error"):
            raise ConnectionError(f"Claude Code: {reply.get('result')}")
        return understand(reply["result"])
    return model
