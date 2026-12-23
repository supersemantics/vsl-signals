"""Signals Node: the only way from what a model asks to something happening."""
from __future__ import annotations

import secrets
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .actions import Action, Call, DidNotHappen
from .evidence import Evidence
from .memory import Memory, add_measures, get, pack, put, tally, unpack, used
from .rules import KINDS, Missing, RuleProblem, load_rules, number, value_of
from .runner import carry_on, start_run


class CannotStart(RuntimeError):
    """The agent's memory and its evidence do not agree."""


class NotAllowed(PermissionError):
    """This person may not do that."""


@dataclass(frozen=True)
class Outcome:
    """What became of one request.

    done      it happened
    refused   a rule said no
    waiting   a person must decide
    held      on hold until a named person releases it
    failed    it was allowed, but certainly did not happen
    unsure    it was allowed, and may or may not have happened
    started   another copy of the agent is doing it now
    invalid   the request made no sense
    """

    status: str
    reason: str
    call_id: str
    result: Any = None


class Node:
    """One agent. Give two agents the same `state` folder to share limits.

    who_is turns proof of identity (a sign-in token, say) into a person's
    name, or None. It must never be reachable by the model.
    """

    def __init__(self, name: str, *, rules: str | Path | Mapping[str, Any], actions: Iterable[Action],
                 state: str | Path, who_is: Callable[[Any], str | None], model: Callable | None = None,
                 most_steps: int = 20, clock: Callable[[], float] = time.time, durable: bool = True):
        actions = list(actions)
        problems = [f"Two actions are called {a.name}" for a in actions if [x.name for x in actions].count(a.name) > 1]
        for a in actions:
            problems += [f"{a.name}: {k} must be one of {', '.join(sorted(KINDS))}"
                         for k, kind in a.args.items() if kind not in KINDS]
        if problems:
            raise RuleProblem(dict.fromkeys(problems))
        self.name, self.model, self.most_steps = name, model, most_steps
        self._actions = {a.name: a for a in actions}
        self._who_is, self._clock = who_is, clock
        self.rules = load_rules(rules, actions)
        folder = Path(state)
        folder.mkdir(parents=True, exist_ok=True)
        self._memory = Memory(folder, durable)
        self._evidence = Evidence(folder, name, durable)
        with self._memory.change() as db:
            self._check_history(db)
            add_measures(db, self.rules.rules)
            if get(db, f"rules:{name}") != self.rules.fingerprint:
                self._evidence.rules_loaded(self.rules.business, self.rules.fingerprint)
                put(db, f"rules:{name}", self.rules.fingerprint)
            self._mark(db)

    def _check_history(self, db) -> None:
        """A lost memory would quietly reset every limit and hold."""
        seen, last = get(db, "evidence"), self._evidence.last()
        if seen is None and last >= 0:
            raise CannotStart("There is evidence of earlier work, but the memory of it is gone. "
                              "Restore memory.db, or every limit and hold would start again")
        if seen is not None and last < int(seen):
            raise CannotStart("Some evidence is missing. Restore evidence.jsonl")
        if not self._evidence.ledger.verify_integrity():
            raise CannotStart("The evidence has been changed since it was written")
        if get(db, "secret") is None:
            put(db, "secret", secrets.token_hex(32))
        self._evidence.secret = bytes.fromhex(get(db, "secret"))

    def _mark(self, db) -> None:
        put(db, "evidence", str(self._evidence.last()))

    # -- the agent asks -------------------------------------------------

    def ask(self, action: str, args: Mapping[str, Any], *, caller: Mapping[str, Any],
            call_id: str | None = None) -> Outcome:
        """Check one request and, if every rule passes, do it.

        `caller` comes from your sign-in, never from the model. Asking again
        with the same call_id returns the first answer and does nothing new.
        """
        call_id = call_id or uuid.uuid4().hex
        caller = dict(caller)
        self._keys(caller)                          # fails here if caller is incomplete
        problem, clean = self._understand(action, args)
        found = self._memory.rows("SELECT * FROM calls WHERE id=?", call_id)
        if found:
            return self._again(found[0], action, clean, caller)
        if problem:
            with self._memory.change() as db:
                self._save(db, call_id, str(action), "invalid", problem, caller, {}, {}, ())
                self._evidence.checked(call_id, "request makes sense", False, problem)
                self._mark(db)
            return Outcome("invalid", problem, call_id)
        facts = self._look_up(self._actions[action], clean, caller)
        with self._memory.change() as db:
            row = db.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
            if row:
                return self._again(row, action, clean, caller)
            status, reason, asked = self._decide(db, call_id, action, clean, facts, caller)
            self._save(db, call_id, action, status, reason, caller, clean, facts, asked)
            if status == "refused":
                self._hold_if_needed(db, caller)
            self._mark(db)
        return self._do(call_id) if status == "started" else Outcome(status, reason, call_id)

    def _understand(self, action: Any, args: Any) -> tuple[str | None, dict[str, Any]]:
        if not isinstance(action, str) or action not in self._actions:
            return "There is no such action", {}
        wanted = self._actions[action].args
        if not isinstance(args, Mapping) or set(args) != set(wanted):
            return f"{action} needs exactly: {', '.join(wanted) or 'nothing'}", {}
        clean = {}
        for name, kind in wanted.items():
            value = args[name]
            if kind == "number":
                value = number(value)
            elif not isinstance(value, str if kind == "text" else bool):
                value = None
            if value is None:
                return f"{name} must be {'a number' if kind == 'number' else kind}", {}
            clean[name] = value
        return None, clean

    def _again(self, row, action, args, caller) -> Outcome:
        if row["status"] != "invalid" and (row["action"], row["request"], row["caller"], row["agent"]) != (
                action, pack(args), pack(caller), self.name):
            raise ValueError(f"call_id {row['id']} was already used for a different request")
        return self._outcome(row)

    def _look_up(self, action: Action, args: dict, caller: dict) -> dict[str, Any]:
        if action.facts is None:
            return {}
        try:
            facts = dict(action.facts(dict(args), dict(caller)))
            pack(facts)
            return facts
        except Exception:                           # any failure means we don't know
            return {}

    # -- the rules decide -----------------------------------------------

    def _decide(self, db, call_id, action, args, facts, caller, approved=frozenset()):
        """Returns (status, reason, rules a person must decide on)."""
        now, details = self._clock(), pack([args, facts, caller])
        for key in self._keys(caller):
            if db.execute("SELECT 1 FROM holds WHERE key=?", (key,)).fetchone():
                self._evidence.checked(call_id, "not on hold", False, details)
                return "held", "On hold until released by " + " or ".join(self.rules.can_release), ()
        values = {"request": args, "fact": facts, "caller": caller}
        refused, waiting = [], []
        rules = self.rules.for_action(action)

        def so_far(rule, key):
            return used(db, rule, key, -1e18 if rule.within is None else now - rule.within)

        for rule in rules:
            try:
                passed, unknown = rule.passes(values, so_far), False
            except Missing:
                passed, unknown = False, True
            by_person = not passed and not unknown and rule.id in approved
            self._evidence.checked(call_id, rule.id, passed or by_person, details,
                                   **({"allowed_by_person": True} if by_person else {}))
            if passed or by_person:
                continue
            otherwise = self.rules.if_missing if unknown else rule.otherwise
            reason = f"A fact is missing, so this can't be checked: {rule.say}" if unknown else rule.say
            (refused if otherwise == "refuse" else waiting).append((rule.id, reason))
        if not rules:
            self._evidence.checked(call_id, "marked as not risky", True, details)
        for status, found in (("refused", refused), ("waiting", waiting)):
            if found:
                return status, "; ".join(r for _, r in found), tuple(i for i, _ in found)
        return "started", "", ()

    def _keys(self, caller: Mapping[str, Any]) -> list[str]:
        """Everything this request could be on hold under."""
        keys = [f"agent:{self.name}"]
        if self.rules.hold and self.rules.hold.applies_to != "agent":
            try:
                value = value_of(self.rules.hold.applies_to, {"caller": caller})
            except Missing:
                raise ValueError(f"The rules need {self.rules.hold.applies_to}. "
                                 "Your application must supply it") from None
            keys.append(f"{self.rules.hold.applies_to}:{pack(value)}")
        return keys

    def _hold_if_needed(self, db, caller) -> None:
        hold = self.rules.hold
        if not hold:
            return
        key = self._keys(caller)[-1]
        since = -1e18 if hold.within is None else self._clock() - hold.within
        released = db.execute("SELECT upto FROM releases WHERE key=?", (key,)).fetchone()
        count = db.execute("SELECT COUNT(*) FROM calls WHERE hold_key=? AND status='refused' AND at>? AND rowid>?",
                           (key, since, released["upto"] if released else 0)).fetchone()[0]
        if count >= hold.after:
            self._place(db, key, f"{count} refusals", "the rules")

    def _place(self, db, key: str, why: str, by: str) -> None:
        if not db.execute("SELECT 1 FROM holds WHERE key=?", (key,)).fetchone():
            db.execute("INSERT INTO holds VALUES(?,?,?,?,?)",
                       (key, why, by, self._clock(), self._evidence.held(key, by)))

    # -- it happens -----------------------------------------------------

    def _do(self, call_id: str) -> Outcome:
        row = self._memory.rows("SELECT * FROM calls WHERE id=?", call_id)[0]
        action = self._actions[row["action"]]
        call = Call(call_id, unpack(row["request"]), unpack(row["fact"]), unpack(row["caller"]))
        status, reason, result = "done", "", None
        try:
            result = action.run(call)
            try:
                pack(result)
            except (TypeError, ValueError):
                result = str(result)
        except DidNotHappen as error:
            status, reason = "failed", str(error)
        except Exception as error:
            status, reason = "unsure", f"It may or may not have happened ({type(error).__name__})"
        with self._memory.change() as db:
            db.execute("UPDATE calls SET status=?, reason=?, result=? WHERE id=?",
                       (status, reason, pack(result), call_id))
            if status != "failed":
                self._evidence.happened(call_id, action.name, status)
            self._mark(db)
        return Outcome(status, reason, call_id, result)

    def _save(self, db, call_id, action, status, reason, caller, args, facts, asked) -> None:
        db.execute("INSERT INTO calls VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (call_id, self.name, action, status, reason, self._clock(), self._keys(caller)[-1],
                    pack(args), pack(facts), pack(caller), pack(asked), None))
        if status != "invalid":
            tally(db, call_id)

    def _outcome(self, row) -> Outcome:
        return Outcome(row["status"], row["reason"], row["id"], unpack(row["result"]))

    # -- people decide --------------------------------------------------

    def _person(self, proof: Any, allowed: tuple[str, ...], to_do: str) -> str:
        name = self._who_is(proof)
        if name is None or name not in allowed:
            raise NotAllowed(f"Only {' or '.join(allowed) or 'nobody'} can {to_do}")
        return name

    def waiting(self) -> list[dict[str, Any]]:
        """Requests a person must decide on, or whose outcome is unknown."""
        return [{"call_id": r["id"], "action": r["action"], "status": r["status"], "reason": r["reason"],
                 "request": unpack(r["request"]), "facts": unpack(r["fact"]), "caller": unpack(r["caller"])}
                for r in self._memory.rows("SELECT * FROM calls WHERE agent=? AND status IN ('waiting','unsure') "
                                           "ORDER BY rowid", self.name)]

    def approve(self, call_id: str, proof: Any) -> Outcome:
        """Let one waiting request through. Every other rule is checked again."""
        person = self._person(proof, self.rules.can_approve, "approve this")
        row = self._waiting(self._memory.rows("SELECT * FROM calls WHERE id=?", call_id))
        args, caller = unpack(row["request"]), unpack(row["caller"])
        facts = self._look_up(self._actions[row["action"]], args, caller)
        with self._memory.change() as db:
            row = self._waiting(db.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchall())
            self._evidence.person(person, "approved", call=call_id)
            status, reason, asked = self._decide(db, call_id, row["action"], args, facts, caller,
                                                 frozenset(unpack(row["asked"])))
            if status == "held":
                self._mark(db)
                return Outcome("held", reason, call_id)     # still waiting once released
            db.execute("UPDATE calls SET status=?, reason=?, at=?, fact=?, asked=? WHERE id=?",
                       (status, reason, self._clock(), pack(facts), pack(asked), call_id))
            tally(db, call_id)
            self._mark(db)
        return self._do(call_id) if status == "started" else Outcome(status, reason, call_id)

    def decline(self, call_id: str, proof: Any) -> Outcome:
        person = self._person(proof, self.rules.can_approve, "decline this")
        with self._memory.change() as db:
            self._waiting(db.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchall())
            # Not counted as a refusal: a person's "no" is not an attempt to get round a rule.
            db.execute("UPDATE calls SET status='declined', reason='A person said no' WHERE id=?", (call_id,))
            self._evidence.person(person, "declined", call=call_id)
            self._mark(db)
        return Outcome("declined", "A person said no", call_id)

    def _waiting(self, rows):
        if not rows or rows[0]["status"] != "waiting" or rows[0]["agent"] != self.name:
            raise ValueError("That request is not waiting for a person")
        return rows[0]

    def settle(self, call_id: str, proof: Any, *, happened: bool) -> Outcome:
        """Say what really became of an "unsure" request, after checking."""
        person = self._person(proof, self.rules.can_approve, "settle this")
        status = "done" if happened else "failed"
        with self._memory.change() as db:
            changed = db.execute("UPDATE calls SET status=?, reason='Settled by a person' "
                                 "WHERE id=? AND agent=? AND status='unsure'", (status, call_id, self.name)).rowcount
            if not changed:
                raise ValueError("That request's outcome is not in doubt")
            self._evidence.person(person, f"settled as {status}", call=call_id)
            self._mark(db)
        return Outcome(status, "Settled by a person", call_id)

    def holds(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._memory.rows("SELECT key, why, placed_by, at FROM holds ORDER BY at")]

    def hold(self, why: str, *, by: str, key: str | None = None) -> None:
        """Hold the whole agent, or one key from holds(). Other tools may call this."""
        with self._memory.change() as db:
            self._place(db, key or f"agent:{self.name}", why, by)
            self._mark(db)

    def release(self, key: str, proof: Any, *, why: str) -> None:
        """Lift a hold. Nothing else can: not time, a restart or the agent."""
        person = self._person(proof, self.rules.can_release, "release a hold")
        if not isinstance(why, str) or not why.strip():
            raise ValueError("Say why the hold is being released")
        with self._memory.change() as db:
            row = db.execute("SELECT entry FROM holds WHERE key=?", (key,)).fetchone()
            if not row:
                raise ValueError("There is no such hold")
            db.execute("DELETE FROM holds WHERE key=?", (key,))
            db.execute("INSERT INTO releases VALUES(?, (SELECT COALESCE(MAX(rowid),0) FROM calls)) "
                       "ON CONFLICT(key) DO UPDATE SET upto=excluded.upto", (key,))
            self._evidence.person(person, f"released a hold: {why}", caused_by=row["entry"])
            self._mark(db)

    # -- running --------------------------------------------------------

    def run(self, goal: str, *, caller: Mapping[str, Any], run_id: str | None = None):
        """Let the model work on a goal until it answers, is held, or runs out of steps."""
        return start_run(self, goal, dict(caller), run_id or uuid.uuid4().hex)

    def resume(self) -> list[Outcome]:
        """After a crash: finish what was under way. Call it once, before new work."""
        outcomes = []
        for row in self._memory.rows("SELECT * FROM calls WHERE agent=? AND status IN ('started','unsure') "
                                     "ORDER BY rowid", self.name):
            action = self._actions.get(row["action"])
            held = any(h["key"] in self._keys(unpack(row["caller"])) for h in self.holds())
            if action and action.safe_to_retry and not held:
                outcomes.append(self._do(row["id"]))
                continue
            reason = "The agent stopped part-way. A person must check whether it happened"
            with self._memory.change() as db:
                db.execute("UPDATE calls SET status='unsure', reason=? WHERE id=? AND status='started'",
                           (reason, row["id"]))
            outcomes.append(Outcome("unsure", reason, row["id"]))
        if self.model:
            for row in self._memory.rows("SELECT id FROM runs WHERE agent=? AND status='running'", self.name):
                carry_on(self, row["id"])
        return outcomes
