"""A person's own signature on their approval. It is optional: pip install vsl-signals[signed]

The machine that runs the agent names a list of who may approve, in the
environment variable SIGNALS_APPROVERS. With it, an approval counts only if
someone on that list signed it, with every method the list asks for. Signals
always does the checking itself, with the public keys in the list.

What makes the signature is a plug-in, chosen in signing.toml: the one built
in, AWS, Google, or a function of your own. docs/signing.md has the details.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import re
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LIST = "SIGNALS_APPROVERS"
FILE = "signing.toml"
METHODS = ("Ed25519", "ECDSA-P256", "ML-DSA-44", "ML-DSA-65", "ML-DSA-87")
BOTH = ("Ed25519", "ML-DSA-65")             # today's method and a quantum-safe one
PROVIDERS = ("built in", "aws", "google", "my own")
TYPE = "application/vnd.in-toto+json"


def _strict(table: Any, needs: tuple[str, ...], may: tuple[str, ...], where: str) -> Mapping[str, Any]:
    """A misspelt word in these files must never quietly mean "no"."""
    if not isinstance(table, Mapping):
        raise ValueError(f"{where} is not filled in")
    if wrong := set(table) - set(needs) - set(may):
        raise ValueError(f"{where} has something unknown: {', '.join(sorted(wrong))}")
    for name in needs:
        if name not in table or table[name] in ("", []):
            raise ValueError(f"{where} needs {name}")
    return table


def _known(method: Any, where: str) -> str:
    if method not in METHODS:
        raise ValueError(f"{where}: the method must be one of {', '.join(METHODS)}")
    return method


# -- public keys ---------------------------------------------------------


def _load(public: str) -> tuple[str, Any, bytes]:
    """The method a public key is for, the key, and its bytes. The key decides the method, not what is written beside it."""
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519, mldsa
    raw = base64.b64decode("".join(re.sub(r"-----[A-Z ]+-----", "", public).split()), validate=True)
    key = s.load_der_public_key(raw)
    for method, kind in (("Ed25519", ed25519.Ed25519PublicKey), ("ECDSA-P256", ec.EllipticCurvePublicKey), ("ML-DSA-44", mldsa.MLDSA44PublicKey),
                         ("ML-DSA-65", mldsa.MLDSA65PublicKey), ("ML-DSA-87", mldsa.MLDSA87PublicKey)):
        if isinstance(key, kind) and (method != "ECDSA-P256" or isinstance(key.curve, ec.SECP256R1)):
            return method, key, _der(key)
    raise ValueError("this kind of public key can't be used")


def _der(public: Any) -> bytes:
    from cryptography.hazmat.primitives import serialization as s
    return public.public_bytes(s.Encoding.DER, s.PublicFormat.SubjectPublicKeyInfo)


def _id(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def _valid(method: str, key: Any, signature: bytes, data: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    try:
        key.verify(signature, data, *([ec.ECDSA(hashes.SHA256())] if method == "ECDSA-P256" else []))
        return True
    except InvalidSignature:
        return False


# -- who may approve ------------------------------------------------------


@dataclass(frozen=True)
class Approvers:
    needs: tuple[str, ...]
    author_may_approve: bool
    people: Mapping[str, tuple[str, dict[str, tuple[str, Any]]]]    # name: role, and key id: (method, key)


def approvers() -> Approvers | None:
    """The list this machine names, or None if it names none. A list that can't be used is an error, never None."""
    if LIST not in os.environ:
        return None
    try:
        data = _strict(tomllib.loads(Path(os.environ[LIST]).read_text(encoding="utf-8")), ("needs", "author_may_approve", "person"), (), "it")
        if not isinstance(data["needs"], list) or not isinstance(data["author_may_approve"], bool) or not isinstance(data["person"], list):
            raise ValueError("needs is a list of methods, author_may_approve is true or false, and each person is a [[person]]")
        needs = tuple(dict.fromkeys(_known(m, "needs") for m in data["needs"]))
        people: dict[str, tuple[str, dict[str, tuple[str, Any]]]] = {}
        seen: set[str] = set()
        for p in data["person"]:
            _strict(p, ("name", "role", "public_keys"), (), "a [[person]]")
            if not isinstance(p["name"], str) or not isinstance(p["role"], str) or not isinstance(p["public_keys"], list):
                raise ValueError("a [[person]] has a name, a role and a list of public_keys")
            if p["name"].strip().casefold() in {n.strip().casefold() for n in people}:
                raise ValueError(f"{p['name']} is there twice")
            keys = {}
            for text in p["public_keys"]:
                method, key, der = _load(text)
                if _id(der) in seen:
                    raise ValueError(f"{p['name']} has a public key that is there twice")
                seen.add(_id(der))
                keys[_id(der)] = (method, key)
            if missing := set(needs) - {m for m, _ in keys.values()}:
                raise ValueError(f"{p['name']} has no public key for {', '.join(sorted(missing))}")
            people[p["name"]] = (p["role"], keys)
        return Approvers(needs, data["author_may_approve"], people)
    except ImportError as error:
        raise ValueError(f"checking signatures needs one more package: pip install vsl-signals[signed] ({error})") from None
    except Exception as error:
        raise ValueError(f"the list of approvers in {LIST} can't be used ({type(error).__name__}: {error})") from None


# -- what is signed --------------------------------------------------------


def statement(kept: Mapping[str, Any]) -> bytes:
    """Everything the approval says, as an in-toto statement. Reviews go in as a hash, so it stays short enough for any service."""
    def only(part: Mapping[str, Any], *names: str) -> dict[str, Any]:
        return {n: part[n] for n in names}
    reviews = [only(r, "kind", "name", "found", "at") for r in kept.get("reviewed_by", [])]
    return json.dumps({
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": "rules", "digest": {"vslSignalsRules": kept["rules_hash"].removeprefix("sha256:")}}],
        "predicateType": "https://github.com/supersemantics/vsl-signals/approval/v1",
        "predicate": {"approved_by": {"kind": "person", **only(kept["approved_by"], "person", "role", "at")},
                      "written_by": only(kept["written_by"], "person", "assistant", "at"),
                      "reviews": len(reviews), "reviews_sha256": hashlib.sha256(json.dumps(reviews, sort_keys=True).encode()).hexdigest()},
    }, sort_keys=True, separators=(",", ":")).encode()


def to_sign(kept: Mapping[str, Any]) -> bytes:
    """The bytes a signature covers, as the DSSE format lays them out."""
    body = statement(kept)
    return b"DSSEv1 %d %s %d %s" % (len(TYPE), TYPE.encode(), len(body), body)


def envelope(kept: Mapping[str, Any]) -> dict[str, Any]:
    """The signed approval in the DSSE format, for other tools."""
    return {"payloadType": TYPE, "payload": base64.b64encode(statement(kept)).decode(),
            "signatures": [{"keyid": s["key"], "sig": s["signature"]} for s in kept.get("signature", [])]}


def problem(kept: Mapping[str, Any]) -> str:
    """Why the signatures on this approval don't count, or "" if they do, or if this machine asks for none."""
    found = kept.get("signature", [])
    try:
        who = approvers()
    except ValueError as error:
        return str(error)
    if who is None:
        return f"the approval is signed, but this machine has no list to check it against. Set {LIST}" if found else ""
    by = kept["approved_by"]
    if not found:
        return "the approval is not signed. A person on the list of approvers runs signals-approve"
    if by["person"] not in who.people:
        return f"{by['person']} is not on the list of approvers"
    role, keys = who.people[by["person"]]
    if by["role"] != role:
        return f"the list of approvers gives {by['person']} another role"
    if not who.author_may_approve and by["person"].strip().casefold() == kept["written_by"]["person"].strip().casefold():
        return "whoever wrote them may not approve them"
    data, good = to_sign(kept), set()
    for s in found:
        method, key = keys.get(s["key"], ("", None))
        if key is None or method != s["method"]:
            return f"a signature on the approval was not made with a key the list gives {by['person']}"
        if not _valid(method, key, base64.b64decode(s["signature"], validate=True), data):
            return f"the {method} signature on the approval is not right. The approval or the signature was changed"
        good.add(method)
    if missing := [m for m in who.needs if m not in good]:
        return f"the approval has no {' or '.join(missing)} signature"
    return ""


# -- the plug-ins ------------------------------------------------------------


@dataclass(frozen=True)
class Signer:
    provider: str
    method: str
    key: str
    function: str = ""
    folder: Path = Path()


def beside(rules: Path) -> Path:
    return rules.with_name(FILE)


def _home() -> Path:
    return Path.home() / ".vsl-signals"


def signers(file: Path | None, needs: tuple[str, ...] = ()) -> list[Signer]:
    """What signing.toml says, or the built-in signer for each method if there is no file."""
    from .approval import has_key
    path = next((p for p in (file, _home() / FILE) if p and p.exists()), None)
    if path is None:
        return [Signer("built in", m, "approval") for m in needs or BOTH]
    text = path.read_text(encoding="utf-8")
    if has_key(text):
        raise ValueError(f"There is something that looks like a secret key in {path.name}. Take it out: the file only names keys")
    listed = _strict(tomllib.loads(text), ("signature",), (), path.name)["signature"]
    if not isinstance(listed, list):
        raise ValueError(f"{path.name}: each signature is a [[signature]]")
    found = []
    for s in listed:
        _strict(s, ("provider", "method", "key"), ("function",), f"a [[signature]] in {path.name}")
        _known(s["method"], path.name)
        if s["provider"] not in PROVIDERS:
            raise ValueError(f"{path.name}: the provider must be one of {', '.join(PROVIDERS)}")
        if (s["provider"] == "my own") != ("function" in s):
            raise ValueError(f'{path.name}: provider "my own" needs function = "file.py:name", and no other provider has one')
        found.append(Signer(s["provider"], s["method"], s["key"], s.get("function", ""), path.parent))
    if len({s.method for s in found}) != len(found):
        raise ValueError(f"{path.name} has a method twice")
    if missing := [m for m in needs if m not in {s.method for s in found}]:
        raise ValueError(f"{path.name} has nothing for {', '.join(missing)}, which the list of approvers asks for")
    return found


def sign(kept: Mapping[str, Any], using: list[Signer], who: Approvers, secret: Callable[[str], str]) -> list[dict[str, str]]:
    """Ask each plug-in for its signature. Whether they count is decided by problem(), the same as when an agent starts."""
    data, made, opened = to_sign(kept), [], {}
    keys = who.people[kept["approved_by"]["person"]][1]
    for s in using:
        if s.provider == "built in":
            if s.key not in opened:
                opened[s.key] = _unlock(s.key, secret(f"The password for your key {s.key!r} (nothing shows as you type): "))
            if s.method not in opened[s.key]:
                raise ValueError(f"your key {s.key!r} can't make a {s.method} signature")
            signature = opened[s.key][s.method].sign(data)
        elif s.provider == "aws":
            signature = _aws().sign(KeyId=s.key, Message=data, MessageType="RAW", SigningAlgorithm=_AWS[s.method])["Signature"]
        elif s.provider == "google":
            what = {"digest": {"sha256": hashlib.sha256(data).digest()}} if s.method == "ECDSA-P256" else {"data": data}
            signature = _google().asymmetric_sign(request={"name": s.key, **what}).signature
        else:
            signature = _mine(s)(data, s.method, s.key)
        if not isinstance(signature, bytes):
            raise ValueError(f"the {s.provider} signer gave {type(signature).__name__}, not bytes")
        key = next((i for i, (m, k) in keys.items() if m == s.method and _valid(m, k, signature, data)), None)
        if key is None:
            raise ValueError(f"the {s.method} signature from {s.provider} doesn't fit any key the list of approvers gives you")
        made.append({"method": s.method, "key": key, "signature": base64.b64encode(signature).decode()})
    return made


def public_keys(using: list[Signer], secret: Callable[[str], str]) -> list[tuple[Signer, str]]:
    """The public key for each signer. Makes the built-in ones if they aren't there yet."""
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric import mldsa
    found = []
    for name in dict.fromkeys(u.key for u in using if u.provider == "built in"):
        if not _file(name).exists():
            _make(name, [u.method for u in using if u.provider == "built in" and u.key == name], secret)
    for u in using:
        if u.provider == "built in":
            public = json.loads(_file(u.key).read_text(encoding="utf-8"))["public"].get(u.method)
            if public is None:
                raise ValueError(f"your key {u.key!r} was made without {u.method}. Use another name for a new key")
        elif u.provider == "aws":
            public = base64.b64encode(_aws().get_public_key(KeyId=u.key)["PublicKey"]).decode()
        elif u.provider == "google":
            pq = u.method.startswith("ML-DSA")
            got = _google().get_public_key(request={"name": u.key, "public_key_format": "NIST_PQC" if pq else "PEM"})
            key = getattr(mldsa, f"MLDSA{u.method[-2:]}PublicKey").from_public_bytes(got.public_key.data) if pq else s.load_pem_public_key(got.pem.encode())
            public = base64.b64encode(_der(key)).decode()
        else:
            public = ""                                 # only they know where it is
        if public and _load(public)[0] != u.method:
            raise ValueError(f"the {u.provider} key {u.key} is for {_load(public)[0]}, not {u.method}")
        found.append((u, public))
    return found


# In AWS the key itself decides which size of ML-DSA it is.
_AWS = {"Ed25519": "ED25519_SHA_512", "ECDSA-P256": "ECDSA_SHA_256", **dict.fromkeys(("ML-DSA-44", "ML-DSA-65", "ML-DSA-87"), "ML_DSA_SHAKE_256")}


def _aws() -> Any:
    try:
        import boto3
    except ImportError:
        raise ValueError("signing with AWS needs one more package: pip install vsl-signals[aws]") from None
    return boto3.client("kms")


def _google() -> Any:
    try:
        from google.cloud import kms
    except ImportError:
        raise ValueError("signing with Google needs one more package: pip install vsl-signals[google]") from None
    return kms.KeyManagementServiceClient()


def _mine(s: Signer) -> Callable[[bytes, str, str], bytes]:
    file, _, name = s.function.rpartition(":")
    path = s.folder / file
    spec = importlib.util.spec_from_file_location("signals_signer", path) if file and path.is_file() else None
    if spec is None or spec.loader is None:
        raise ValueError(f'there is no signer at {s.function!r}. It looks like "file.py:name"')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, name)


# -- the built-in key: a file only its owner's password opens ------------------


def _file(name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
        raise ValueError(f"{name!r} can't be the name of a key. Use letters, numbers, - and _")
    return _home() / "keys" / f"{name}.json"


def _lock(password: str, salt: bytes) -> Any:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(hashlib.scrypt(password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=2**28, dklen=32))


def _make(name: str, methods: list[str], secret: Callable[[str], str]) -> None:
    from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa
    if "ECDSA-P256" in methods:
        raise ValueError("the built-in signer makes Ed25519 and ML-DSA signatures only")
    password = secret(f"Choose a password for your new key {name!r}, 12 characters or more (nothing shows as you type): ")
    if len(password) < 12:
        raise ValueError("no key was made: the password is shorter than 12 characters")
    if secret("The same password again: ") != password:
        raise ValueError("no key was made: the two passwords are not the same")
    made = {m: (ed25519.Ed25519PrivateKey if m == "Ed25519" else getattr(mldsa, f"MLDSA{m[-2:]}PrivateKey")).generate() for m in methods}
    public = {m: base64.b64encode(_der(k.public_key())).decode() for m, k in made.items()}
    salt, nonce = os.urandom(16), os.urandom(12)
    seeds = json.dumps({m: k.private_bytes_raw().hex() for m, k in made.items()}).encode()
    locked = _lock(password, salt).encrypt(nonce, seeds, json.dumps(public, sort_keys=True).encode())
    path = _file(name)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        json.dump({"public": public, "salt": salt.hex(), "nonce": nonce.hex(), "locked": locked.hex()}, file)


def _unlock(name: str, password: str) -> dict[str, Any]:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa
    if not _file(name).exists():
        raise ValueError(f"you have no key called {name!r} yet. Make one with signals-approve key")
    kept = json.loads(_file(name).read_text(encoding="utf-8"))
    try:
        seeds = json.loads(_lock(password, bytes.fromhex(kept["salt"])).decrypt(
            bytes.fromhex(kept["nonce"]), bytes.fromhex(kept["locked"]), json.dumps(kept["public"], sort_keys=True).encode()))
    except InvalidTag:
        raise ValueError(f"that password doesn't open the key {name!r}") from None
    return {m: ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(x)) if m == "Ed25519"
            else getattr(mldsa, f"MLDSA{m[-2:]}PrivateKey").from_seed_bytes(bytes.fromhex(x)) for m, x in seeds.items()}
