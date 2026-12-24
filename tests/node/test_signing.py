"""With a list of approvers, only a person on it can approve, and only by signing."""
import base64
import json
import shutil
import tomllib
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, mldsa
from helping import approved, with_model
from shop import ANA, rules
from test_approval import HI, folder, team  # noqa: F401
from vsl_signals.cluster import Cluster
from vsl_signals.node import Node, RuleProblem, approval, signing

PASSWORD = "correct horse battery"
KIM = {"Ed25519": ed25519.Ed25519PrivateKey.generate(), "ML-DSA-65": mldsa.MLDSA65PrivateKey.generate(), "ML-DSA-87": mldsa.MLDSA87PrivateKey.generate(),
       "ML-DSA-44": mldsa.MLDSA44PrivateKey.generate(), "ECDSA-P256": ec.generate_private_key(ec.SECP256R1())}
LEE = {"Ed25519": ed25519.Ed25519PrivateKey.generate(), "ML-DSA-65": mldsa.MLDSA65PrivateKey.generate()}


def public(key):
    return base64.b64encode(signing._der(key.public_key())).decode()


def make(key, data):
    return key.sign(data, *([ec.ECDSA(hashes.SHA256())] if isinstance(key, ec.EllipticCurvePrivateKey) else []))


def listed(path, *people, needs=signing.BOTH, author="false", more=""):
    text = f"needs = {json.dumps(list(needs))}\nauthor_may_approve = {author}\n{more}"
    for name, role, keys in people:
        text += f"\n[[person]]\nname = \"{name}\"\nrole = \"{role}\"\npublic_keys = {json.dumps([k if isinstance(k, str) else public(k) for k in keys])}\n"
    path.write_text(text, "utf-8")
    return path


@pytest.fixture
def who(tmp_path_factory, monkeypatch):
    """A machine whose list has Kim and Lee."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setattr(signing, "_home", lambda: home / "mine")
    path = listed(home / "approvers.toml", ("Kim", "Lead", KIM.values()), ("Lee", "Lead", LEE.values()))
    monkeypatch.setenv(signing.LIST, str(path))
    return path


def signed(book, keys=KIM, methods=signing.BOTH, **changes):
    kept = approved(book, **changes)
    return {**kept, "signature": [{"method": m, "key": signing._id(signing._der(keys[m].public_key())),
                                   "signature": base64.b64encode(make(keys[m], signing.to_sign(kept))).decode()} for m in methods]}


BOOK = with_model(rules(rule=[]))


def begin(folder, kept, book=BOOK):
    return Node("a", rules=book, approval=kept, actions=[], state=folder / "s", who_is=str, model=HI, durable=False)


def test_a_signed_approval_is_accepted_and_goes_in_the_ledger(who, tmp_path):
    kept = signed(BOOK)
    node = begin(tmp_path, kept)
    assert node.run("x", caller=ANA).status == "finished"
    entry, = [e for e in node.ledger.store.all_entries() if e.payload.get("did") == "approved the rules"]
    assert [s["method"] for s in entry.payload["approval"]["signatures"]] == list(signing.BOTH)
    for s in entry.payload["approval"]["signatures"]:                 # the ledger alone is enough to check it again
        assert signing._valid(s["method"], KIM[s["method"]].public_key(), base64.b64decode(s["signature"]), signing.to_sign(entry.payload["approval"] | {
            "approved_by": {"person": "Kim", "role": "Lead", "at": entry.payload["approval"]["at"]}, "signature": []}))


def change(part, **values):
    return lambda k: {**k, part: {**k[part], **values}}


def swap(i, **values):
    return lambda k: {**k, "signature": [{**s, **values} if n == i else s for n, s in enumerate(k["signature"])]}


REVIEW = {"kind": "ai", "name": "Bot", "found": "fine", "at": "2026-01-01"}


@pytest.mark.parametrize("spoil, says", [
    (lambda k: {**k, "signature": []}, "not signed"),
    (lambda k: {**k, "signature": k["signature"][:1]}, "no ML-DSA-65 signature"),
    (lambda k: {**k, "signature": k["signature"][1:]}, "no Ed25519 signature"),
    (lambda k: {**k, "signature": [k["signature"][0]] * 2}, "no ML-DSA-65 signature"),
    (change("approved_by", at="2027-01-01T00:00:00+00:00"), "is not right"),
    (change("approved_by", person="Lee"), "not made with a key the list gives Lee"),
    (change("approved_by", person="kim"), "not on the list"),
    (change("approved_by", person="Zoe"), "not on the list"),
    (change("approved_by", role="Boss"), "another role"),
    (change("written_by", person="Ann"), "is not right"),
    (change("written_by", person=" KIM "), "whoever wrote them"),
    (change("written_by", assistant="another"), "is not right"),
    (lambda k: {**k, "reviewed_by": [REVIEW]}, "is not right"),
    (swap(0, method="ML-DSA-65"), "not made with a key"),
    (swap(1, signature=base64.b64encode(b"x" * 3309).decode()), "ML-DSA-65 signature on the approval is not right"),
    (swap(1, signature="AAAA"), "not right"), (swap(1, signature="not base64!"), "can't be read"), (swap(0, signature=5), "not filled in"),
    (swap(0, key="0" * 64), "not made with a key"), (lambda k: {**k, "signature": "yes"}, "can't be read|not filled in"),
    (lambda k: {**k, "signature": [*k["signature"], {"method": "none", "key": "x", "signature": "AAAA"}]}, "not made with a key")])
def test_a_changed_or_partly_signed_approval_does_not_count(who, tmp_path, spoil, says):
    with pytest.raises(RuleProblem, match=says):
        begin(tmp_path, spoil(signed(BOOK)))
    assert not (tmp_path / "s").exists()


def test_a_signature_is_only_for_the_rules_it_was_made_for(who, tmp_path):
    other = with_model(rules(rule=[]), calls=21)
    with pytest.raises(RuleProblem, match="changed since"):
        begin(tmp_path, signed(BOOK), other)
    with pytest.raises(RuleProblem, match="is not right"):              # and moving it to the other rules' hash does not help
        begin(tmp_path, {**signed(BOOK), "rules_hash": approval.rules_hash(other)}, other)


def test_someone_not_on_the_list_can_not_sign_as_someone_who_is(who, tmp_path):
    mallory = {"Ed25519": ed25519.Ed25519PrivateKey.generate(), "ML-DSA-65": mldsa.MLDSA65PrivateKey.generate()}
    for keys in (mallory, LEE):
        with pytest.raises(RuleProblem, match="not made with a key"):
            begin(tmp_path, signed(BOOK, keys))
    stolen = signed(BOOK, {**KIM, "Ed25519": mallory["Ed25519"]})       # breaking one method is not enough
    with pytest.raises(RuleProblem, match="not made with a key"):
        begin(tmp_path, stolen)


@pytest.mark.parametrize("text", [
    "", "needs = [", 'needs = []\nauthor_may_approve = true\n[[person]]\nname="K"', 'needs = ["MD5"]', "folder", "missing", "blank",
    "author", "twice", "no key", "spelling", "same key", "not a key", "wrong curve"])
def test_a_list_that_can_not_be_used_never_means_no_list(who, tmp_path, monkeypatch, text):
    kim = ("Kim", "Lead", list(KIM.values()))
    odd = {"author": lambda: listed(who, kim, author='"no"'), "twice": lambda: listed(who, kim, ("KIM", "Lead", LEE.values())),
           "no key": lambda: listed(who, ("Kim", "Lead", [KIM["Ed25519"]])), "spelling": lambda: listed(who, kim, more="need = 1\n"),
           "same key": lambda: listed(who, kim, ("Lee", "Lead", KIM.values())), "not a key": lambda: listed(who, ("Kim", "Lead", ["AAAA"])),
           "wrong curve": lambda: listed(who, ("Kim", "Lead", [*KIM.values(), ec.generate_private_key(ec.SECP384R1())])),
           "folder": lambda: monkeypatch.setenv(signing.LIST, str(tmp_path)), "missing": lambda: who.unlink(),
           "blank": lambda: monkeypatch.setenv(signing.LIST, "")}
    odd.get(text, lambda: who.write_text(text, "utf-8"))()
    for kept in (signed(BOOK), approved(BOOK)):
        with pytest.raises(RuleProblem, match="list of approvers"):
            begin(tmp_path, kept)


def test_without_the_package_nothing_signed_is_let_through(who, tmp_path, monkeypatch):
    monkeypatch.setattr(signing, "_load", lambda text: (_ for _ in ()).throw(ImportError("no cryptography")))
    with pytest.raises(RuleProblem, match=r"vsl-signals\[signed\]"):
        begin(tmp_path, signed(BOOK))


def test_without_a_list_it_works_as_before_but_a_signature_is_not_ignored(who, tmp_path, monkeypatch):
    monkeypatch.delenv(signing.LIST)
    assert "signatures" not in begin(tmp_path, approved(BOOK)).rules.approval.record()
    with pytest.raises(RuleProblem, match="no list to check it against"):
        begin(tmp_path / "2", signed(BOOK))


def test_the_list_decides_the_methods_and_whether_an_author_may_approve(who, tmp_path):
    kim = ("Kim", "Lead", KIM.values())
    listed(who, kim, needs=["ECDSA-P256"])
    begin(tmp_path / "1", signed(BOOK, methods=["ECDSA-P256"]))
    listed(who, kim, needs=["ML-DSA-87", "ML-DSA-44"])
    begin(tmp_path / "2", signed(BOOK, methods=["ML-DSA-87", "ML-DSA-44"]))
    with pytest.raises(RuleProblem, match="no ML-DSA-87 signature"):
        begin(tmp_path / "3", signed(BOOK, methods=["ML-DSA-65", "ML-DSA-44"]))
    own = {"written_by": {"person": "Kim", "assistant": "none", "at": "2026-01-01"}}
    with pytest.raises(RuleProblem, match="whoever wrote"):
        begin(tmp_path / "4", signed(BOOK, methods=["ML-DSA-87", "ML-DSA-44"], **own))
    listed(who, kim, author="true")
    assert begin(tmp_path / "5", signed(BOOK, **own)).rules.approval.by_the_author
    listed(who, ("Lee", "Lead", LEE.values()))                          # taken off the list, Kim's approvals stop counting
    with pytest.raises(RuleProblem, match="not on the list"):
        begin(tmp_path / "6", signed(BOOK))


def test_a_public_key_may_be_pasted_as_pem(who, tmp_path):
    pem = [k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode() for k in KIM.values()]
    listed(who, ("Kim", "Lead", pem))
    begin(tmp_path, signed(BOOK))


def test_a_field_and_a_cluster_need_signed_approvals_too(who, tmp_path):
    with pytest.raises(RuleProblem, match="not signed"):
        team(tmp_path / "f")
    file = tmp_path / "rules.toml"
    file.write_text('business = "T"\n[fields.left]\nagents = ["*"]\n[people]\napprove = ["L"]\nrelease = ["L"]\n[ai_calls]\ncalls_per_day = 1\n')
    approval._write(file, approved(tomllib.loads(file.read_text())))
    book = with_model({"business": "T", "people": {"release": ["Lead"]}, "if_a_fact_is_missing": "refuse"})
    around = {"business": "T", "agents": {"one": {}}, "people": {"approve": ["L"], "release": ["L"]}}

    def add(n):
        from vsl_signals.field import Agent
        from vsl_signals.node import Action
        return Cluster("all", rules=file, state=tmp_path / n, who_is=str, durable=False).add("left", rules=around, approval=signed(around), agents=[
            Agent("one", book, [Action("look", run=lambda c: None, risky=False)], HI, signed(book))])
    with pytest.raises(RuleProblem, match="cluster:all.*not signed"):
        add("c")
    approval._write(file, signed(tomllib.loads(file.read_text())))
    add("d")


# -- approving ------------------------------------------------------------------


def person(folder, name="Kim", passwords=(PASSWORD,), first=("Sam", "none")):
    said, answers, typed = [], iter((*first, name)), iter(passwords)
    done = approval._approve(str(folder / "rules.toml"), None, lambda q: q.split()[1] if q.startswith("Type ") else next(answers),
                             said.append, lambda q: next(typed))
    return done, "\n".join(said)


def key_for(who, *extra, name="Kim"):
    """Kim makes a key, and whoever keeps the list puts it there."""
    said, typed = [], iter([PASSWORD, PASSWORD])
    assert approval._key(["--name", name, "--role", "Lead", *extra], lambda q: next(typed), said.append) == 0
    block = "\n".join(said).split("\n\n", 1)[1]
    who.write_text(f'needs = ["Ed25519", "ML-DSA-65"]\nauthor_may_approve = false\n{block}\n', "utf-8")
    return block


def launch(folder):
    from vsl_signals.node.check import actions_in
    return Node("a", rules=folder / "rules.toml", actions=actions_in(folder / "agent.py"), state=folder / "s", who_is=str, model=HI, durable=False)


def test_a_person_makes_a_key_and_signs_with_a_password(who, folder, capsys):  # noqa: F811
    block = key_for(who)
    done, said = person(folder)
    assert done == 0 and "signed, with Ed25519 (built in) and ML-DSA-65 (built in)" in said
    assert launch(folder).rules.approval.person == "Kim"
    assert "already approved" in person(folder)[1]
    text = (folder / "rules.approval.toml").read_text("utf-8")
    kept = json.loads(signing._file("approval").read_text("utf-8"))
    seeds = [k.private_bytes_raw().hex() for k in signing._unlock("approval", PASSWORD).values()]
    for secret in (PASSWORD, *seeds):
        assert secret not in text + said + block + json.dumps(kept)
    assert approval.main(["envelope", str(folder / "rules.toml")]) == 0
    out = json.loads(capsys.readouterr().out)
    body = base64.b64decode(out["payload"])
    assert json.loads(body)["predicate"]["approved_by"]["person"] == "Kim"
    pae = b"DSSEv1 28 application/vnd.in-toto+json " + str(len(body)).encode() + b" " + body      # as the DSSE format says, by hand
    for s, k in zip(out["signatures"], tomllib.loads(block)["person"][0]["public_keys"], strict=True):
        serialization.load_der_public_key(base64.b64decode(k)).verify(base64.b64decode(s["sig"]), pae)


def test_a_late_review_or_a_change_removes_the_signature(who, folder):  # noqa: F811
    key_for(who)
    person(folder)
    approval.reviewed(folder / "rules.toml", "Bot", "ai", "wait")
    assert "signature" not in tomllib.loads((folder / "rules.approval.toml").read_text("utf-8"))
    assert person(folder, first=())[0] == 0
    launch(folder)


def test_what_goes_wrong_while_signing_approves_nothing(who, folder):  # noqa: F811
    with pytest.raises(ValueError, match="no key called"):
        person(folder)
    key_for(who)
    with pytest.raises(ValueError, match="doesn't open"):
        person(folder, passwords=("wrong password",))
    assert person(folder, name="Zoe")[0] == 1
    assert "whoever wrote them" in person(folder, first=("Kim", "none"))[1]
    listed(who, ("Kim", "Lead", KIM.values()))
    with pytest.raises(ValueError, match="doesn't fit any key"):
        person(folder)
    assert not (folder / "rules.approval.toml").exists()


def test_a_key_is_never_overwritten_and_needs_a_real_password(who):
    for typed in (["short", "short"], [PASSWORD, PASSWORD + "x"]):
        given = iter(typed)
        with pytest.raises(ValueError, match="no key was made"):
            approval._key(["--name", "K", "--role", "L"], lambda q: next(given), print)
        assert not signing._file("approval").exists()
    assert key_for(who) == key_for(who)                                 # the second time it only shows the same key
    kept = json.loads(signing._file("approval").read_text("utf-8"))
    kept["public"]["Ed25519"] = public(LEE["Ed25519"])
    signing._file("approval").write_text(json.dumps(kept), "utf-8")
    with pytest.raises(ValueError, match="doesn't open"):               # someone else's public key can't be slipped in
        signing._unlock("approval", PASSWORD)
    with pytest.raises(ValueError, match="can't be the name"):
        signing._file("../x")


def test_only_a_person_at_a_keyboard_makes_a_key(who, capsys):
    assert approval.main(["key", "--name", "K", "--role", "L"]) == 1
    assert "at a keyboard" in capsys.readouterr().out and not signing._file("approval").exists()


# -- the plug-ins ---------------------------------------------------------------


def plug(folder, *entries):
    text = "".join("[[signature]]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in e.items()) for e in entries)
    (folder / "signing.toml").write_text(text, "utf-8")
    return folder / "signing.toml"


class Aws:
    """The real AWS library, with every request checked by it, but nothing sent."""

    def __init__(self, monkeypatch):
        import boto3
        monkeypatch.setattr(signing, "_aws", lambda: self)
        self.real = boto3.client("kms", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")

    def ask(self, name, given, answer):
        from botocore.stub import Stubber
        with Stubber(self.real) as stub:
            stub.add_response(name, answer, given)
            return getattr(self.real, name)(**given)

    def sign(self, **given):
        method = given["KeyId"].removeprefix("alias/")
        assert given["SigningAlgorithm"] == signing._AWS[method] and given["MessageType"] == "RAW"
        return self.ask("sign", given, {"Signature": make(KIM[method], given["Message"])})

    def get_public_key(self, **given):
        return self.ask("get_public_key", given, {"PublicKey": signing._der(KIM[given["KeyId"].removeprefix("alias/")].public_key())})


class Google:
    """Google's own request and answer types, but nothing sent."""

    def __init__(self, monkeypatch):
        monkeypatch.setattr(signing, "_google", lambda: self)

    def asymmetric_sign(self, request):
        from google.cloud import kms
        r = kms.AsymmetricSignRequest(request)
        key = KIM[r.name]
        if r.name == "ECDSA-P256":
            from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
            assert not r.data
            return kms.AsymmetricSignResponse(signature=key.sign(r.digest.sha256, ec.ECDSA(Prehashed(hashes.SHA256()))))
        return kms.AsymmetricSignResponse(signature=key.sign(r.data))

    def get_public_key(self, request):
        from google.cloud import kms
        r = kms.GetPublicKeyRequest(request)
        key = KIM[r.name].public_key()
        if r.public_key_format == kms.PublicKey.PublicKeyFormat.NIST_PQC:
            return kms.PublicKey(public_key={"data": key.public_bytes_raw()})
        return kms.PublicKey(pem=key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode())


@pytest.mark.parametrize("provider", ["aws", "google"])
@pytest.mark.parametrize("methods", [["Ed25519", "ML-DSA-65"], ["ML-DSA-87"], ["ML-DSA-44"], ["ECDSA-P256"]])
def test_aws_and_google_sign_and_give_their_public_keys(who, folder, monkeypatch, provider, methods):  # noqa: F811
    (Aws if provider == "aws" else Google)(monkeypatch)
    file = plug(folder, *({"provider": provider, "method": m, "key": "alias/" + m if provider == "aws" else m} for m in methods))
    said = []
    approval._key(["--name", "Kim", "--role", "Lead", "--signing", str(file)], None, said.append)
    who.write_text(f"needs = {json.dumps(methods)}\nauthor_may_approve = false\n" + "\n".join(said).split("\n\n", 1)[1], "utf-8")
    assert person(folder, passwords=())[0] == 0
    assert [s["method"] for s in launch(folder).rules.approval.signatures] == methods


def test_a_long_review_still_fits_what_aws_accepts(who):
    long = {**approved(BOOK), "reviewed_by": [{**REVIEW, "found": "x" * 50_000}] * 5}
    assert len(signing.to_sign(long)) < 1500


def test_a_signer_of_your_own_and_one_that_lies(who, folder):  # noqa: F811
    key_for(who)
    given = tomllib.loads(who.read_text("utf-8"))["person"][0]["public_keys"][0]
    listed(who, ("Kim", "Lead", [given, KIM["ML-DSA-65"]]))
    (folder / "ours.py").write_text("from test_signing import KIM\ndef sign(data, method, key):\n    assert key == 'vault-7'\n    return KIM[method].sign(data)\n"
                                    "def lie(data, method, key):\n    return KIM[method].sign(data + b'!')\ndef text(data, method, key):\n    return 'ok'\n")
    mine = {"provider": "my own", "method": "ML-DSA-65", "key": "vault-7"}
    built = {"provider": "built in", "method": "Ed25519", "key": "approval"}
    for name, says in (("lie", "doesn't fit any key"), ("text", "not bytes"), ("none", "none")):
        plug(folder, built, {**mine, "function": f"ours.py:{name}"})
        with pytest.raises((ValueError, AttributeError), match=says):
            person(folder)
    plug(folder, built, {**mine, "function": "ours.py:sign"})
    assert person(folder)[0] == 0
    launch(folder)


@pytest.mark.parametrize("entry, says", [
    ({"provider": "azure"}, "provider must be"), ({"method": "RSA"}, "method must be"), ({"key": ""}, "needs key"), ({"region": "x"}, "unknown: region"),
    ({"provider": "my own"}, "needs function"), ({"function": "a.py:b"}, "needs function"), ({"method": "ECDSA-P256"}, "nothing for Ed25519"),
    ({"key": "sk-proj-" + "a1" * 20}, "looks like a secret key")])
def test_a_signing_file_that_is_wrong_says_so(who, folder, entry, says):  # noqa: F811
    good = {"provider": "aws", "method": "Ed25519", "key": "alias/x"}
    plug(folder, {**good, **entry}, {**good, "method": "ML-DSA-65"})
    with pytest.raises(ValueError, match=says):
        person(folder)


def test_a_signing_file_without_a_list_does_not_quietly_leave_it_unsigned(who, folder, monkeypatch):  # noqa: F811
    monkeypatch.delenv(signing.LIST)
    plug(folder, {"provider": "aws", "method": "Ed25519", "key": "x"})
    with pytest.raises(ValueError, match="should be signed"):
        person(folder)
