"""A person approves the rules before an agent with a model may run.

    signals-approve rules.toml agent.py            read the rules in plain words, then approve them
    signals-approve rules.toml                     the same, for a Field's or Cluster's rules
    signals-approve written rules.toml --by "Sam Lee" --assistant "<coding tool and model>"
    signals-approve reviewed rules.toml --by "<name>" --kind ai --found "<what it found>"

Anyone may say who wrote or reviewed the rules, including an AI. Only a person
approves: it is done by hand, at a keyboard. The approval is kept beside the
rules, in rules.approval.toml, with the time and a hash of the rules. Change
anything in the rules, and they need approving again.

    signals-approve key --name "Kim Lee" --role "Head of Support"     make your signing key, and show what goes in the list of approvers
    signals-approve envelope rules.toml                               the signed approval, in a format other tools read

Without signing, this is a lock, not proof of who someone is: whoever can
change these files could write another name. docs/signing.md has signing.
"""
from __future__ import annotations

import argparse
import difflib
import getpass
import hashlib
import json
import re
import secrets
import sys
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import signing


# What the keys of common services look like. A net for mistakes, not a promise to catch every key.
_KEY = re.compile(r"\b(?:sk-|gsk_|xai-|AIza|gh[pousr]_)(?=[\w-]*\d)[\w-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY")
KEY_IN_RULES = ("There is something that looks like a secret key in the rules. Take it out, and make a new key: this one may have "
                "been seen. Rules name the environment variable that holds the key, never the key itself")


def has_key(text: str) -> bool:
    return bool(_KEY.search(text))


def without_keys(text: str) -> str:
    return _KEY.sub("<key removed>", text)


@dataclass(frozen=True)
class Approval:
    rules_hash: str
    person: str
    role: str
    at: str
    written_by: Mapping[str, str]       # person, assistant, at
    reviewed_by: tuple[Mapping[str, str], ...] = ()
    signatures: tuple[Mapping[str, str], ...] = ()      # method, key, signature: checked against the list of approvers

    @property
    def by_the_author(self) -> bool:
        return self.person.strip().casefold() == self.written_by["person"].strip().casefold()

    def record(self) -> dict[str, Any]:
        """What the ledger keeps."""
        return {"rules_hash": self.rules_hash, "person": self.person, "role": self.role, "at": self.at,
                "written_by": dict(self.written_by), "reviewed_by": [dict(r) for r in self.reviewed_by],
                "by_the_author": self.by_the_author, **({"signatures": [dict(s) for s in self.signatures]} if self.signatures else {})}


def rules_hash(data: Mapping[str, Any]) -> str:
    """The same for the same rules, however the file is laid out. Everything in it counts, except comments."""
    def other(v: Any) -> Any:
        if isinstance(v, Decimal):
            return {"$number": str(v)}
        if isinstance(v, (date, time)):
            return {"$time": v.isoformat()}
        raise TypeError(f"{type(v).__name__} can't be in a rules file")
    return "sha256:" + hashlib.sha256(json.dumps(data, sort_keys=True, default=other).encode()).hexdigest()


def beside(rules: str | Path) -> Path:
    path = Path(rules)
    return path.with_name(path.stem + ".approval.toml")


def find(source: Any, data: Mapping[str, Any], given: Any = None) -> tuple[Approval | None, str]:
    """The approval of these rules, or why there is none. `given` is a file, its text, or what is in it."""
    if given is None and not isinstance(source, (str, Path)):
        return None, "nobody has approved them. Give approval="
    try:
        if not isinstance(given, Mapping):
            text = given if isinstance(given, str) and "\n" in given else _text(Path(given or beside(source)))
            if text is None:
                return None, "nobody has approved them. A person runs signals-approve"
            given = tomllib.loads(text)
        if given.get("rules_hash") != rules_hash(data):
            return None, "they have changed since they were approved. A person runs signals-approve"
        if "approved_by" not in given:
            return None, "they are written, but nobody has approved them. A person runs signals-approve"
        by, wrote = given["approved_by"], given["written_by"]
        reviews, signed = given.get("reviewed_by", []), given.get("signature", [])
        if by.get("kind", "person") != "person":
            return None, "only a person can approve them"
        for part, keys in ((by, ("person", "role", "at")), (wrote, ("person", "assistant", "at")),
                           *((r, ("kind", "name", "found", "at")) for r in reviews),
                           *((s, ("method", "key", "signature")) for s in signed)):
            if any(not isinstance(part.get(k), str) or not part[k].strip() for k in keys):
                return None, "the approval is not filled in: it needs " + ", ".join(keys)
        for part in (by, wrote, *reviews):
            datetime.fromisoformat(part["at"])
        if why := signing.problem(given):
            return None, why
        return Approval(given["rules_hash"], by["person"], by["role"], by["at"], {k: wrote[k] for k in ("person", "assistant", "at")},
                        tuple({k: r[k] for k in ("kind", "name", "found", "at")} for r in reviews),
                        tuple({k: s[k] for k in ("method", "key", "signature")} for s in signed)), ""
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, KeyError, AttributeError, TypeError, ValueError) as error:
        return None, f"the approval can't be read ({type(error).__name__}: {error})"


def not_approved(books: Iterable[Any]) -> list[str]:
    return [f"{book.level or 'The rules'}: {book.not_approved}" for book in books if book.approval is None]


# -- the file -----------------------------------------------------------


def _text(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.exists() else None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _quote(text: str) -> str:
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def _write(rules: Path, kept: Mapping[str, Any]) -> None:
    lines = ["# Made by signals-approve. The agent does not start if rules_hash is not that of the rules.",
             f"rules_hash = {_quote(kept['rules_hash'])}"]
    if kept.get("last_approved"):
        lines += ["# The rules as they were last approved, to show what has changed.", f"last_approved = {_quote(kept['last_approved'])}"]
    for part in ("written_by", "reviewed_by", "approved_by", "signature"):
        found = kept.get(part) or []
        for entry in [found] if isinstance(found, Mapping) else found:
            lines += ["", f"[[{part}]]" if part in ("reviewed_by", "signature") else f"[{part}]", *(f"{k} = {_quote(v)}" for k, v in entry.items())]
    beside(rules).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _open(rules: Path) -> tuple[str, dict[str, Any]]:
    """The rules' text, and what is kept about them. What was said of an earlier version is dropped."""
    text = rules.read_text(encoding="utf-8")
    if has_key(text):
        raise ValueError(KEY_IN_RULES)
    now = rules_hash(tomllib.loads(text, parse_float=Decimal))
    old = tomllib.loads(_text(beside(rules)) or "")
    if old.get("rules_hash") == now:
        return text, old
    return text, {"rules_hash": now, "last_approved": old.get("last_approved", "")}


def _reopen(kept: dict[str, Any]) -> None:
    for part in ("approved_by", "signature"):
        kept.pop(part, None)


def written(rules: str | Path, person: str, assistant: str) -> None:
    """Say who wrote these rules, and which AI coding assistant helped, with its model, or "none"."""
    path = Path(rules)
    _, kept = _open(path)
    _reopen(kept)
    _write(path, {**kept, "written_by": {"person": person, "assistant": assistant, "at": _now()}})


def reviewed(rules: str | Path, name: str, kind: str, found: str) -> None:
    """Add a review. It never approves anything."""
    path = Path(rules)
    _, kept = _open(path)
    if "written_by" not in kept:
        raise ValueError("Say who wrote these rules first: signals-approve written")
    _reopen(kept)                                   # whoever approves should see every review
    _write(path, {**kept, "reviewed_by": [*kept.get("reviewed_by", []), {"kind": kind, "name": name, "found": found, "at": _now()}]})


def _changes(before: str, now: str) -> list[str]:
    return [x for x in difflib.unified_diff(before.splitlines(), now.splitlines(), lineterm="", n=0) if x[:2] not in ("--", "++", "@@")]


def _seen(text: str) -> str:
    """Hidden characters are shown, so nothing in the rules can disguise what a person is approving."""
    return "".join(c if c.isprintable() or c in "\n\t" else f"<hidden character {ord(c):04x}>" for c in text)


def _approve(rules: str, actions: str | None, ask, tell, secret=getpass.getpass) -> int:
    def say(line: str) -> None:
        tell(_seen(line))
    path = Path(rules)
    text, kept = _open(path)
    text = text.replace("\r\n", "\n")
    now = find(path, tomllib.loads(text, parse_float=Decimal), kept)[0]
    if now:
        say(f"These rules are already approved, by {now.person} at {now.at}")
        return 0
    _reopen(kept)
    who = signing.approvers()
    if who is None and signing.beside(path).exists():
        raise ValueError(f"{signing.FILE} is here, so this approval should be signed. Set {signing.LIST} to the list of approvers first")
    using = signing.signers(signing.beside(path), who.needs) if who else []
    say(f"All of {path.name}:\n\n{text}")
    if actions:
        from .check import actions_in, check, show
        report = check(path, actions_in(actions))
        show(report, say)
        if not report.ready:
            say("Nothing was approved. Put the problems right first")
            return 1
    if kept.get("last_approved"):
        changes = _changes(kept["last_approved"], text)
        say("Changed since these rules were last approved (- before, + now):")
        for line in changes or ["(only the layout)"]:
            say(f"  {line}")
    else:
        say("These rules have never been approved before.")
    say("")
    if "written_by" not in kept:
        person = ask("Who wrote these rules? ")
        assistant = ask('Which AI coding assistant helped, and its model? ("none" if none did) ')
        if not person or not assistant:
            say("Nothing was approved: this must be filled in")
            return 1
        kept["written_by"] = {"person": person, "assistant": assistant, "at": _now()}
    wrote = kept["written_by"]
    say(f"Written by {wrote['person']}. AI coding assistant, as they declared it: {wrote['assistant']}")
    for r in kept.get("reviewed_by", []):
        say(f"Reviewed by {r['name']} ({'an AI' if r['kind'] == 'ai' else 'a person'}): {r['found']}")
    if not kept.get("reviewed_by"):
        say("Nobody else has reviewed them. You are the only check")
    say("\nApproving means you have read the rules above, and answer for them. An AI may not do this for you.")
    if who:
        say("It will be signed, with " + " and ".join(f"{s.method} ({s.provider})" for s in using))
    name = ask("Your name: ")
    if who and name not in who.people:
        say("Nothing was approved: that name is not on the list of approvers")
        return 1
    role = who.people[name][0] if who else ask("Your role: ")
    code = f"{secrets.randbelow(9000) + 1000}"
    if not name or not role or ask(f"Type {code} to approve: ") != code:
        say("Nothing was approved")
        return 1
    kept.update(last_approved=text, approved_by={"kind": "person", "person": name, "role": role, "at": _now()})
    if who:
        kept["signature"] = signing.sign(kept, using, who, secret)
    if why := find(path, tomllib.loads(text, parse_float=Decimal), kept)[1]:
        say(f"Nothing was approved: {why}")
        return 1
    if _open(path)[1]["rules_hash"] != kept["rules_hash"]:
        say("Nothing was approved: the rules changed while you were reading")
        return 1
    _write(path, kept)
    say(f"Approved. It is recorded in {beside(path).name}, and in the ledger when the agent starts")
    return 0


def _key(args: list[str], secret, tell) -> int:
    parser = argparse.ArgumentParser(prog="signals-approve key")
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", required=True)
    parser.add_argument("--signing", help=f"your {signing.FILE}, if you don't use the built-in signer")
    given = parser.parse_args(args)
    if given.signing and not Path(given.signing).exists():
        raise ValueError(f"there is no {given.signing}")
    found = signing.public_keys(signing.signers(Path(given.signing) if given.signing else None), secret)
    tell("Give this to whoever keeps the list of approvers. Nothing in it is secret:\n")
    tell(f"[[person]]\nname = {_quote(given.name)}\nrole = {_quote(given.role)}\npublic_keys = [")
    for s, public in found:
        tell(f"    {_quote(public or 'put your own public key here')},   # {s.method}, {s.provider}")
    tell("]")
    return 0


def main(args: list[str] | None = None) -> int:
    args = sys.argv[1:] if args is None else args
    try:
        if args[:1] in (["written"], ["reviewed"]):
            parser = argparse.ArgumentParser(prog=f"signals-approve {args[0]}")
            parser.add_argument("rules")
            parser.add_argument("--by", required=True)
            if args[0] == "written":
                parser.add_argument("--assistant", required=True, help='the AI coding assistant and its model, or "none"')
                given = parser.parse_args(args[1:])
                written(given.rules, given.by, given.assistant)
            else:
                parser.add_argument("--kind", required=True, choices=("ai", "person"))
                parser.add_argument("--found", required=True)
                given = parser.parse_args(args[1:])
                reviewed(given.rules, given.by, given.kind, given.found)
            print(f"Kept in {beside(given.rules).name}. A person must still approve the rules")
            return 0
        if args[:1] == ["envelope"] and len(args) == 2:
            _, kept = _open(Path(args[1]))
            if "signature" not in kept:
                raise ValueError("there is no signed approval of these rules")
            print(json.dumps(signing.envelope(kept), indent=2))
            return 0
        if args[:1] == ["key"]:
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                print("A person makes their own key, at a keyboard. If you are an AI, stop here and ask them to")
                return 1
            return _key(args[1:], getpass.getpass, print)
        if len(args) not in (1, 2) or args[0].startswith("-"):
            print(__doc__)
            return 2
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print("Only a person can approve rules, at a keyboard. If you are an AI, stop here and ask them to run: "
                  f"signals-approve {' '.join(args)}")
            return 1
        return _approve(args[0], args[1] if len(args) == 2 else None, lambda question: input(question).strip(), print)
    except (EOFError, KeyboardInterrupt):
        print("\nNothing was approved")
        return 1
    except Exception as error:                      # agent.py is their code, so anything can come out of it
        print(f"Nothing was approved. {type(error).__name__}: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
