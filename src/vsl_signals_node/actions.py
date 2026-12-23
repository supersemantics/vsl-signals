"""What an agent can do."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any


class DidNotHappen(Exception):
    """An action raises this when it is certain nothing happened.

    Any other error means the outcome is unknown, so its share of every
    limit stays used until someone settles it.
    """


@dataclass(frozen=True)
class Call:
    """What an action's code receives. `id` stays the same on every retry."""

    id: str
    args: Mapping[str, Any]
    facts: Mapping[str, Any]
    caller: Mapping[str, Any]


@dataclass(frozen=True)
class Action:
    """One thing the agent can do.

    run            does it. Receives a Call.
    args           what the model may fill in: {"amount": "number"}.
                   Kinds: "number", "text", "yes/no".
    facts          looks up the truth for a request: facts(args, caller) -> dict.
                   Raise any error if something cannot be found.
    fact_names     every name `facts` returns.
    risky          True unless it changes nothing. A risky action needs a rule.
    safe_to_retry  True only if repeating the same Call.id cannot do it twice.
    """

    name: str
    run: Callable[[Call], Any]
    args: Mapping[str, str] = field(default_factory=dict)
    about: str = ""
    facts: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]] | None = None
    fact_names: tuple[str, ...] = ()
    risky: bool = True
    safe_to_retry: bool = False
