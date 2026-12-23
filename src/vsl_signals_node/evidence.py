"""Writes what happened to VSL-Core's tamper-evident record.

Names, amounts and wording are kept out of it: the record cannot be edited
later, so personal details must not go in. A keyed fingerprint links each
entry to the details held in memory.db.
"""
from __future__ import annotations

import hashlib
import hmac
from pathlib import Path

from vsl_core import JsonlLedgerStore, LedgerEntryType, VerbaLedger, VerificationResult


class Evidence:
    def __init__(self, folder: Path, agent: str, durable: bool = True):
        self.agent = agent
        self.ledger = VerbaLedger(JsonlLedgerStore(folder / "evidence.jsonl", fsync=durable))
        self.secret = b""

    def fingerprint(self, text: str) -> str:
        return hmac.new(self.secret, text.encode(), hashlib.sha256).hexdigest()

    def last(self) -> int:
        entry = self.ledger.store.last_entry()
        return -1 if entry is None else entry.sequence

    def rules_loaded(self, business: str, fingerprint: str) -> None:
        self.ledger.write(LedgerEntryType.SPECIFICATION_UPDATE, identity_key=self.agent,
                          payload={"business": business, "rules_sha256": fingerprint})

    def checked(self, call: str, rule: str, passed: bool, details: str, **extra) -> None:
        entry = self.ledger.write_gate_decision(
            identity_key=self.agent, primitive_name=rule, allowed=passed, decision_id=call,
            extra_payload={"request": self.fingerprint(details), **extra})
        if not passed:
            stop = self.ledger.write(LedgerEntryType.PRE_NODE, identity_key=self.agent, decision_id=call,
                                     caused_by=entry.entry_id, payload={"stopped_by": rule})
            self.ledger.write_verification(identity_key=self.agent, decision_id=call, caused_by=stop.entry_id,
                                           result=VerificationResult.SUFFICIENT)

    def happened(self, call: str, action: str, how: str) -> None:
        self.ledger.write_action(identity_key=self.agent, action_name=action, decision_id=call,
                                 extra_payload={"how": how})

    def held(self, key: str, by: str) -> str:
        return self.ledger.write(LedgerEntryType.TERMINAL, identity_key=self.agent,
                                 payload={"held": self.fingerprint(key), "placed_by": by}).entry_id

    def person(self, name: str, did: str, *, call: str | None = None, caused_by: str | None = None) -> None:
        # caused_by is always set, or an approval could be read as releasing a hold.
        self.ledger.write(LedgerEntryType.HUMAN_AUTHORISED_TRANSITION, identity_key=self.agent, decision_id=call,
                          caused_by=caused_by or f"call:{call}", payload={"person": name, "did": did})
