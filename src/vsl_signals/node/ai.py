"""Every AI call goes through here, and is governed like any other action.

The business's file declares each model, why it is there, when it is used, how
often a failed call may be tried again, and the most calls a job may make. An
agent that has a model does not start without all of that.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from . import gates
from .approval import without_keys
from .memory import pack, unpack
from .rules import AiCalls, Missing, Model, Rulebook, among

log = logging.getLogger("vsl_signals")

CALLED = ("started", "worked", "failed", "gave up")     # these count towards a cap, whatever came of them
LONGEST_WAIT = 60                                       # seconds between two tries
DAY = 86400


class ModelFailed(Exception):
    """An AI call gave nothing that can be used. A model function of your own may raise it.

    kind is one a retry rule can name ("too busy", "service down" or "timed
    out"), or anything else, such as "declined", which is never tried again.
    """

    def __init__(self, kind: str, why: str = ""):
        self.kind, self.why = kind, why
        super().__init__(f"{kind}: {why}" if why else kind)


@dataclass(frozen=True)
class Reply:
    """A model's step, and what the call used. A model function of your own may return one."""

    step: Any                           # an Ask or a Say
    tokens_in: int | None = None
    tokens_out: int | None = None
    answered_by: str | None = None      # the model that answered, as the provider reports it


@dataclass
class Stop:
    """Why no answer came."""

    status: str                         # what becomes of the job: "stopped" or "out of steps"


def same_model(declared: str, answered: str) -> bool:
    """A provider may add a date or a tag to the name: "x" may answer as "x-2026-01-01" or "x:latest"."""
    return answered == declared or (answered.startswith(declared) and
                                    bool(re.fullmatch(r"-\d{8}|-\d{4}-\d{2}-\d{2}|:latest", answered[len(declared):])))


def problems(name: str, books: Iterable[Rulebook], given: Any) -> list[str]:
    """What keeps this agent from starting with the models it has."""
    own, *outer = books
    out = []
    mine = [m.id for m in own.models if m.provider == "my own"]
    if given is not None and not own.models:
        out.append("There is a model, but the rules do not declare it. Add a [[model]] with its reason, and [ai_calls]")
    elif given is not None and not mine:
        out.append('model= is only for a [[model]] whose provider is "my own". Signals connects to the others itself')
    functions = given if isinstance(given, Mapping) else {i: given for i in mine}
    out += [f'{i} is "my own", so give its function: model=' for i in mine if not callable(functions.get(i))]
    if isinstance(given, Mapping):
        out += [f'model= has {i}, but the rules have no [[model]] of that name that is "my own"' for i in given if i not in mine]
    for m in own.models:
        if m.key_from and not os.environ.get(m.key_from):
            out.append(f"{m.id}: the environment variable {m.key_from} is not set")
        if m.provider == "claude code" and not shutil.which("claude"):
            out.append(f"{m.id}: Claude Code is not installed")
    for book in outer:
        if book.ai and book.ai.allowed_models is not None:
            out += [f"{m.id} uses {m.name}, which {book.level} does not allow" for m in own.models
                    if m.name not in book.ai.allowed_models]
    return out


class AI:
    """One agent's AI calls."""

    def __init__(self, node):
        self.node = node
        self._connected: dict[str, Callable] = {}
        self._capped = {i: gates.simple(f"{b.level}/AI calls" if b.level else "AI calls",
                                        "AI calls stay within the cap, with a model that is declared", node._evidence,
                                        lambda request: not request.values["over"])
                        for i, b in enumerate(node.books) if b.ai}

    def _function(self, model: Model) -> Callable:
        if model.provider == "my own":
            given = self.node.model
            return given[model.id] if isinstance(given, Mapping) else given
        if model.id not in self._connected:
            from .connect import connection
            self._connected[model.id] = connection(model, self.node.rules.about)
        return self._connected[model.id]

    def _clean(self, text: str) -> str:
        """What a service or an error said, without any key, before it is kept."""
        for m in self.node.rules.models:
            key = os.environ.get(m.key_from, "").strip() if m.key_from else ""
            if key:
                text = text.replace(key, "<key removed>")
        return without_keys(text)

    # -- one step of a job ----------------------------------------------

    def next_step(self, run, caller: Mapping[str, Any], messages: list, tools: list) -> Any:
        """What the model asks or says next, or a Stop."""
        step, failed = len(messages), None
        while True:
            chosen = self._begin(run, caller, step)
            if isinstance(chosen, Stop):
                return chosen
            call_id, model, tries = chosen
            reply, failure = None, None
            try:
                got = self._function(model)(unpack(pack(messages)), unpack(pack(tools)))     # copies, so it can't change ours
                reply = got if isinstance(got, Reply) else Reply(got)
                if reply.answered_by is not None:       # it goes in the ledger, which can't be undone
                    reply = replace(reply, answered_by=self._clean(str(reply.answered_by))[:100])
                if reply.answered_by is not None and not same_model(model.name, reply.answered_by):
                    failure = ModelFailed("another model answered", f"{reply.answered_by} answered instead of {model.name}")
            except ModelFailed as error:
                failure = error
            except TimeoutError as error:
                failure = ModelFailed("timed out", str(error))
            except ConnectionError as error:
                failure = ModelFailed("service down", str(error))
            except Exception as error:              # a developer's own function can raise anything
                log.warning("The model function for %s failed", model.id, exc_info=True)
                failure = ModelFailed("error", f"{type(error).__name__}: {error}")
            again = failure is not None and failure.kind in model.only_if and tries < model.most_tries
            self._end(call_id, run, caller, model, tries, reply, failure, again)
            if failure is None:
                return reply.step
            if again:
                time.sleep(min(model.wait * 2 ** (tries - 1), LONGEST_WAIT))

    def _begin(self, run, caller, step: int):
        """Pick the model and use up one call, or say why there can't be one."""
        node = self.node
        with node._change() as db:
            rows = db.execute("SELECT * FROM ai_calls WHERE run=? ORDER BY n", (run["id"],)).fetchall()
            n = len(rows) + 1
            call_id = f"{run['id']}:ai:{n}"
            model, tries, why = self._choose(db, run, rows, step)
            if model is None:
                self._write(db, call_id, run, n, step, "", "", "no model", why)
                return Stop("stopped")
            origin = node._origin_for(db, run["in_case"], caller)
            over = {i: self._over(db, i, rows) for i in self._capped}
            for i, gate in self._capped.items():
                request = gates.Request(call_id, origin, f"{model.id} {run['id']}", values={"over": over[i]})
                if not gate.lets_through(request):
                    self._write(db, call_id, run, n, step, model.id, model.name, "over the cap", over[i])
                    return Stop("out of steps" if self._job_is_full(rows, i) else "stopped")
            self._write(db, call_id, run, n, step, model.id, model.name, "started", "")
        return call_id, model, tries + 1

    def _end(self, call_id, run, caller, model: Model, tries: int, reply, failure, again: bool) -> None:
        node = self.node
        with node._change() as db:
            status = "worked" if failure is None else "failed" if again else "gave up"
            db.execute("UPDATE ai_calls SET status=?, why=?, tokens_in=?, tokens_out=? WHERE id=?", (
                status, "" if failure is None else self._clean(str(failure)), reply and reply.tokens_in, reply and reply.tokens_out, call_id))
            node._evidence.asked_ai(call_id, node._origin_for(db, run["in_case"], caller), {
                "model": model.id, "provider": model.provider, "name": model.name, "used_when": model.use_when, "try": tries,
                "became": "worked" if failure is None else failure.kind if failure.kind in KNOWN else "error",
                "tokens_in": reply and reply.tokens_in, "tokens_out": reply and reply.tokens_out,
                "answered_by": reply and reply.answered_by})

    # -- which model ----------------------------------------------------

    def _choose(self, db, run, rows, step: int) -> tuple[Model | None, int, str]:
        """The model for this step, how often it has been tried already, and why there is none."""
        since = max((r["n"] for r in rows if r["status"] == "try again"), default=0)
        rows = [r for r in rows if r["n"] > since]
        found = db.execute("SELECT details FROM job_details WHERE in_case=?", (run["in_case"],)).fetchone()
        values = {"job": unpack(found["details"]) if found else {}}
        models = self.node.rules.models
        model = None
        try:
            model = next((m for m in models if m.condition and m.condition.holds(values)), None)
        except Missing as missing:
            return None, 0, f"The rules choose the model by {missing}, and this job does not have it"
        model = model or next(m for m in models if m.use_when == "normally")
        why = ""
        while model:
            mine = [r for r in rows if r["model"] == model.id]
            tries = sum(r["status"] in ("started", "failed") and r["step"] == step for r in mine)     # "started": a crash cut it off
            last = next((r for r in reversed(mine) if r["status"] == "gave up"), None)
            if not last and tries < model.most_tries:
                return model, tries, ""
            why = f"{model.id} failed ({last['why'] if last else 'the agent stopped part-way'})"
            if last and last["why"].startswith("declined"):
                return None, 0, why                 # another model must not be used to get round a no
            model = next((m for m in models if m.after == model.id), None)
        return None, 0, why + ", and no other model may be used"

    # -- the cap --------------------------------------------------------

    def _job_is_full(self, rows, level: int) -> bool:
        most = self.node.books[level].ai.calls_per_job
        return most is not None and sum(r["status"] in CALLED for r in rows) >= most

    def _over(self, db, level: int, rows) -> str:
        """Which cap at this level leaves no room for another call, in words."""
        book: Rulebook = self.node.books[level]
        cap: AiCalls = book.ai
        if self._job_is_full(rows, level):
            return f"This job has made all {cap.calls_per_job} AI calls it is allowed"
        if cap.calls_per_day is None and cap.tokens_per_day is None:
            return ""
        members = book.members or (self.node.name,)
        calls = tokens = unknown = 0
        for r in db.execute("SELECT agent, COUNT(*) AS calls, SUM(COALESCE(tokens_in,0)+COALESCE(tokens_out,0)) AS tokens, "
                            "SUM(CASE WHEN status='worked' AND (tokens_in IS NULL OR tokens_out IS NULL) THEN 1 ELSE 0 END) AS unknown "
                            f"FROM ai_calls WHERE at>? AND status IN ({','.join('?' * len(CALLED))}) GROUP BY agent",
                            (self.node._clock() - DAY, *CALLED)).fetchall():
            if r["agent"] == self.node.name or among(r["agent"], members):
                calls, tokens, unknown = calls + r["calls"], tokens + r["tokens"], unknown + r["unknown"]
        who = book.level or "The agent"
        if cap.calls_per_day is not None and calls >= cap.calls_per_day:
            return f"{who} has made all {cap.calls_per_day} AI calls it is allowed in a day"
        if cap.tokens_per_day is not None and unknown:
            return f"{who} has a cap on tokens, but a model did not say how many it used"
        if cap.tokens_per_day is not None and tokens >= cap.tokens_per_day:
            return f"{who} has used all {cap.tokens_per_day} tokens it is allowed in a day"
        return ""

    def has_room(self, run_id: str) -> bool:
        """May a stopped job go on by itself? Only if it stopped at a daily cap that has room again."""
        rows = self.node._memory.rows("SELECT * FROM ai_calls WHERE run=? ORDER BY n", run_id)
        if not rows or rows[-1]["status"] != "over the cap":
            return bool(rows) and rows[-1]["status"] == "try again"
        with self.node._memory.change() as db:
            return not any(self._over(db, i, rows) for i in self._capped)

    def try_again(self, run_id: str) -> None:
        with self.node._change() as db:
            run = db.execute("SELECT * FROM runs WHERE id=? AND agent=?", (run_id, self.node.name)).fetchone()
            if not run or run["status"] != "stopped":
                raise ValueError("That job is not stopped")
            n = db.execute("SELECT COUNT(*) AS n FROM ai_calls WHERE run=?", (run_id,)).fetchone()["n"] + 1
            self._write(db, f"{run_id}:ai:{n}", run, n, 0, "", "", "try again", "")

    def _write(self, db, call_id, run, n, step, model, name, status, why) -> None:
        db.execute("INSERT INTO ai_calls VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL,?)",
                   (call_id, self.node.name, run["id"], n, step, model, name, status, why, self.node._clock()))


KNOWN = {"too busy", "service down", "timed out", "declined", "not allowed", "bad request", "cut short", "another model answered"}
