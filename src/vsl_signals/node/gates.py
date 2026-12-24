"""Turns each business rule into a VSL-Core Pre-Node or Invariant, and its gate.

A rule a person may allow is a Pre-Node. One that refuses, or that says what a
right result is, is an Invariant: nobody can bypass it.

This is VSL-Core's own flow: the rule records its decision, the compiled gate
raises if the rule does not hold, and only then can the action run.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from vsl_core import Fallback, GammaEstimate, Invariant, PreNode, TerminalState
from vsl_core.conformance.reference_adapter import PlainPythonReferenceAdapter
from vsl_core.exceptions import AutomationDeniedException

from .evidence import Evidence
from .rules import INVARIANT, PRE_NODE, Missing, Rule

ON_HOLD = TerminalState("on hold", "Nothing more happens until a named person releases it",
                        ("too many refusals", "a wrong result", "placed by a person or tool"))

ASK_A_PERSON = Fallback(on_failure="ASK_A_PERSON", max_retries=0)


@dataclass
class Request:
    """One request on its way through the gates."""

    call_id: str
    origin: dict[str, Any]
    details: str
    values: dict[str, Any]
    so_far: Callable[[Rule, Any], Any] | None = None
    approved: frozenset[str] = frozenset()
    missing: set[str] = field(default_factory=set)
    wrong: tuple[str, ...] = ()         # after the action: the rules the result breaks


class Gate:
    def __init__(self, construct: PreNode | Invariant):
        self.construct = construct
        adapter = PlainPythonReferenceAdapter()
        self._gate = (adapter.compile_pre_node if isinstance(construct, PreNode) else adapter.compile_invariant)(construct)

    def lets_through(self, request: Request) -> bool:
        # VSL-Core's gates are async. Ours never wait for anything, so one step
        # finishes them, whether or not the application is async itself.
        step = self._gate(request)
        try:
            step.send(None)
        except StopIteration:
            return True
        except AutomationDeniedException:           # an InvariantViolation is one of these
            return False
        step.close()
        raise RuntimeError("A rule may not wait for something else")


def before(rule: Rule, evidence: Evidence) -> Gate:
    """Checked before the action. A named person can allow a Pre-Node, and never an Invariant."""
    is_pre_node = rule.construct == PRE_NODE

    async def holds(request: Request) -> bool:
        try:
            passed = rule.passes(request.values, request.so_far)
        except Missing:
            passed = False
            request.missing.add(rule.id)
        by_person = is_pre_node and not passed and rule.id not in request.missing and rule.id in request.approved
        evidence.checked(request.call_id, request.origin, rule.id, passed or by_person, request.details, construct=rule.construct,
                         **({"allowed_by_person": True} if by_person else {}))
        return passed or by_person

    if not is_pre_node:
        return Gate(Invariant(rule.id, rule.say, holds))

    async def monitor(request: Request) -> GammaEstimate:
        # VSL-Core asks a Pre-Node for a score. This is only its way of writing yes or no:
        # Signals does not measure Gamma, and the ledger does not record one here.
        return GammaEstimate(2.0 if await holds(request) else 0.0)

    return Gate(PreNode(rule.id, rule.say, monitor, fallback=ASK_A_PERSON))


def after(rule: Rule, evidence: Evidence) -> Gate:
    """Checked against what really happened. If a value is missing, that is not drift: we don't know."""

    async def holds(request: Request) -> bool:
        try:
            passed = rule.condition.holds(request.values)
        except Missing:
            request.missing.add(rule.id)
            return False
        evidence.checked(request.call_id, request.origin, rule.id, passed, request.details, construct=INVARIANT,
                         after_action=True)
        return passed

    return Gate(Invariant(rule.id, rule.say, holds))


def simple(name: str, say: str, evidence: Evidence, check: Callable[[Request], bool],
           on_violation: TerminalState | None = None) -> Gate:
    """One of Signals' own checks."""

    async def holds(request: Request) -> bool:
        passed = check(request)
        evidence.checked(request.call_id, request.origin, name, passed, request.details, construct=INVARIANT)
        return passed

    return Gate(Invariant(name, say, holds, on_violation=on_violation))
