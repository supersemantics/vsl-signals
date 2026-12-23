"""The loop between a model and its actions.

A model is any function: model(messages, tools) -> Ask or Say. It only ever
receives data and returns a request. It is given no way to reach the rules,
the memory or the actions themselves.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .memory import pack, unpack


@dataclass(frozen=True)
class Ask:
    action: str
    args: Mapping[str, Any]


@dataclass(frozen=True)
class Say:
    text: str


@dataclass(frozen=True)
class Run:
    """status: finished, held, or out of steps."""

    id: str
    status: str
    answer: str | None
    messages: list[dict[str, Any]]


def start_run(node, goal: str, caller: dict[str, Any], run_id: str) -> Run:
    if node.model is None:
        raise ValueError("This agent has no model")
    node._keys(caller)
    with node._memory.change() as db:
        row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?)", (run_id, node.name, pack(caller), "running",
                                                              pack([{"from": "goal", "text": goal}])))
        elif (row["agent"], row["caller"]) != (node.name, pack(caller)):
            raise ValueError(f"run_id {run_id} belongs to someone else")
    return carry_on(node, run_id)


def carry_on(node, run_id: str) -> Run:
    row = node._memory.rows("SELECT * FROM runs WHERE id=?", run_id)[0]
    caller, messages, status = unpack(row["caller"]), unpack(row["messages"]), row["status"]
    tools = [{"name": a.name, "about": a.about, "args": dict(a.args)} for a in node._actions.values()]

    def save() -> None:
        with node._memory.change() as db:
            db.execute("UPDATE runs SET status=?, messages=? WHERE id=?", (status, pack(messages), run_id))

    while status == "running":
        if messages[-1]["from"] != "model":
            if sum(m["from"] == "model" for m in messages) >= node.most_steps:
                status = "out of steps"
                save()
                break
            reply = node.model(unpack(pack(messages)), unpack(pack(tools)))   # copies, so it cannot edit ours
            if isinstance(reply, Say) and isinstance(reply.text, str):
                messages.append({"from": "model", "text": reply.text})
                status = "finished"
                save()
                break
            message = {"from": "model", "action": getattr(reply, "action", None), "args": getattr(reply, "args", None)}
            try:
                message = unpack(pack(message))
            except (TypeError, ValueError, RecursionError):
                message = {"from": "model", "action": None, "args": None}
            messages.append(message)
            save()                                  # saved before acting, so a restart repeats this step exactly
        asked = messages[-1]
        out = node.ask(asked["action"], asked["args"], caller=caller, call_id=f"{run_id}:{len(messages)}")
        messages.append({"from": "result", "status": out.status, "reason": out.reason, "result": out.result})
        if out.status == "held":
            status = "held"
        save()
    last = messages[-1]
    return Run(run_id, status, last.get("text") if status == "finished" else None, messages)
