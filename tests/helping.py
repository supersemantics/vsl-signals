"""Rules with a model, and a pretend person's approval of them."""
import tomllib
from decimal import Decimal
from pathlib import Path

from vsl_signals.node.approval import _write, rules_hash

AT = "2026-01-02T03:04:05+00:00"
PARTS = {"written_by": {"person": "Sam", "assistant": "none", "at": AT}, "approved_by": {"person": "Kim", "role": "Lead", "at": AT}}
MINE = {"id": "M", "provider": "my own", "name": "script", "reason": "A test", "use_when": "normally",
        "retry": {"most_tries": 3, "only_if": ["service down"], "wait": "1 second"}}


def with_model(book, calls=20, **model):
    return {**book, "model": [{**MINE, **model}], "ai_calls": {"calls_per_job": calls}}


def approved(book, **changes):
    return {"rules_hash": rules_hash(book), **PARTS, **changes}


def approve_file(path):
    _write(Path(path), approved(tomllib.loads(Path(path).read_text("utf-8"), parse_float=Decimal)))
    return path
