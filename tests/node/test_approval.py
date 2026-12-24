"""Only a person approves the rules, and any change needs approving again."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from helping import MINE, approve_file, approved, with_model
from shop import ANA, rules
from vsl_signals.cluster import Cluster
from vsl_signals.field import Agent, Field
from vsl_signals.node import Action, Node, RuleProblem, Say, approval

START = Path(__file__).parents[2] / "examples" / "start_here"
HI = lambda m, t: Say("Hi")         # noqa: E731


@pytest.fixture
def folder(tmp_path):
    shutil.copy(START / "rules.toml", tmp_path), shutil.copy(START / "agent.py", tmp_path)
    return tmp_path


def start(folder, **more):
    from vsl_signals.node.check import actions_in
    return Node("a", rules=folder / "rules.toml", actions=actions_in(folder / "agent.py"), state=folder / "s", who_is=str, model=HI, durable=False, **more)


def approve(folder, *answers, code=None, actions=True):
    said, asked = [], []

    def ask(question):
        asked.append(question)
        if question.startswith("Type "):
            return code or question.split()[1]
        return answers[len(asked) - 1]
    done = approval._approve(str(folder / "rules.toml"), str(folder / "agent.py") if actions else None, ask, said.append)
    return done, "\n".join(said)


def test_an_agent_with_a_model_waits_for_a_person(folder):
    with pytest.raises(RuleProblem, match="nobody has approved"):
        start(folder)
    assert not (folder / "s").exists()
    done, said = approve(folder, "Sam", "a coding tool, model 1", "Kim", "Shop owner")
    assert done == 0 and "at most 3 tries" in said and "never been approved" in said and "only check" in said
    node = start(folder)
    entries = list(node.ledger.store.all_entries())
    entry, = [e for e in entries if e.payload.get("did") == "approved the rules"]
    kept = entry.payload
    assert "models" in next(e.payload for e in entries if e.entry_id == entry.caused_by)
    assert (kept["person"], kept["approval"]["role"], kept["approval"]["written_by"]["assistant"]) == ("Kim", "Shop owner", "a coding tool, model 1")
    assert kept["approval"]["by_the_author"] is False and kept["approval"]["rules_hash"] == node.rules.approval.rules_hash
    assert sum(e.payload.get("did") == "approved the rules" for e in start(folder).ledger.store.all_entries()) == 1


def test_any_change_needs_approving_again_and_is_shown(folder):
    approve(folder, "Sam", "none", "sam", "Owner")
    assert start(folder).rules.approval.by_the_author
    file = folder / "rules.toml"
    text = file.read_text("utf-8")
    file.write_text("# a comment\n" + text.replace("\n", "\r\n"), "utf-8", newline="")
    start(folder)                                               # the layout doesn't matter
    file.write_text(text.replace("most_tries = 3", "most_tries = 9"), "utf-8")
    with pytest.raises(RuleProblem, match="changed since they were approved"):
        start(folder)
    done, said = approve(folder, "Sam", "none", "Kim", "Owner")
    assert done == 0 and "-retry = {most_tries = 3" in said and "+retry = {most_tries = 9" in said


@pytest.mark.parametrize("answers, code", [(("Sam", "none", "Kim", "Owner"), "no"), (("Sam", "none", "", "Owner"), None), (("Sam", "", "Kim", "Owner"), None)])
def test_leaving_something_out_approves_nothing(folder, answers, code):
    assert approve(folder, *answers, code=code)[0] == 1
    with pytest.raises(RuleProblem):
        start(folder)


def test_rules_that_do_not_pass_the_check_can_not_be_approved(folder):
    file = folder / "rules.toml"
    file.write_text(file.read_text("utf-8").replace("not_answered = []", 'not_answered = ["Who?"]'), "utf-8")
    done, said = approve(folder, "Sam", "none", "Kim", "Owner")
    assert done == 1 and "Put the problems right first" in said


def test_an_ai_may_write_and_review_but_not_approve(folder):
    def run(*args):
        return subprocess.run([sys.executable, "-m", "vsl_signals.node.approval", *map(str, args)], capture_output=True, text=True,
                              input="Kim\nOwner\n1234\n", timeout=60)
    file = folder / "rules.toml"
    assert run("reviewed", file, "--by", "Bot", "--kind", "ai", "--found", "fine").returncode == 1        # nobody has said who wrote them
    assert run("written", file, "--by", "Sam", "--assistant", "a coding tool, model 1").returncode == 0
    assert run("reviewed", file, "--by", "Bot", "--kind", "ai", "--found", 'the "cap" is\nhigh').returncode == 0
    told = run(file, folder / "agent.py")
    assert told.returncode == 1 and "Only a person can approve" in told.stdout
    with pytest.raises(RuleProblem, match="nobody has approved"):
        start(folder)
    done, said = approve(folder, "Kim", "Owner")
    assert done == 0 and "Reviewed by Bot (an AI)" in said
    assert start(folder).rules.approval.reviewed_by[0]["found"] == 'the "cap" is\nhigh'
    assert run("reviewed", file, "--by", "Lee", "--kind", "person", "--found", "wait").returncode == 0     # a late review reopens it
    with pytest.raises(RuleProblem, match="nobody has approved"):
        start(folder)


@pytest.mark.parametrize("change", [
    {"approved_by": {"kind": "ai", "person": "Bot", "role": "x", "at": "2026-01-01"}}, {"approved_by": {"person": "Kim", "role": "", "at": "2026-01-01"}},
    {"approved_by": {"person": "Kim", "role": "x", "at": "today"}}, {"approved_by": "Kim"}, {"written_by": {}}, {"rules_hash": "sha256:0"},
    {"reviewed_by": [5]}, {"reviewed_by": [{"kind": "ai"}]}])
def test_an_approval_that_is_not_right_does_not_count(tmp_path, change):
    book = with_model(rules(rule=[]))
    with pytest.raises(RuleProblem):
        Node("a", rules=book, approval=approved(book, **change), actions=[], state=tmp_path, who_is=str, model=HI)


def test_a_person_sees_the_whole_file_and_nothing_hidden(folder):
    file = folder / "rules.toml"
    file.write_text(file.read_text("utf-8").replace("Be kind and brief.", "Be kind.\u202e \\u001b[2K"), "utf-8")
    _, said = approve(folder, "Sam", "none", "Kim", "Owner")
    assert "[people]" in said and "Be kind.<hidden character 202e>" in said and "\x1b" not in said and "\u202e" not in said
    assert "already approved, by Kim" in approve(folder)[1]


def test_an_approval_that_does_not_count_is_not_called_approved(folder):
    approve(folder, "Sam", "none", "Kim", "Owner")
    file = folder / "rules.approval.toml"
    file.write_text(file.read_text("utf-8").replace('kind = "person"', 'kind = "ai"'), "utf-8")
    with pytest.raises(RuleProblem, match="only a person"):
        start(folder)
    assert "Approved." in approve(folder, "Kim", "Owner")[1]


def test_a_broken_approval_file_is_said_plainly(folder):
    for junk in ("rules_hash = ", "\xff\xfe"):
        (folder / "rules.approval.toml").write_text(junk, "latin-1")
        with pytest.raises(RuleProblem, match="can't be read"):
            start(folder)


def test_the_hash_tells_a_number_from_words():
    from decimal import Decimal
    hashes = {approval.rules_hash({"x": v}) for v in (500, "500", Decimal("500.0"), "500.0", True, "true")}
    assert len(hashes) == 6


def test_an_agent_without_a_model_needs_no_approval(tmp_path):
    Node("a", rules=rules(rule=[]), actions=[], state=tmp_path, who_is=str)


def team(folder, agent_ok=True, field_ok=True, model=MINE, **shared):
    book = {**with_model({"business": "T", "people": {"release": ["Lead"]}, "if_a_fact_is_missing": "refuse"}), "model": [model]}
    around = {"business": "T", "agents": {"one": {}}, "people": {"approve": ["Lead"], "release": ["Lead"]}, **shared}
    return Field("team", rules=around, approval=approved(around) if field_ok else None, state=folder, who_is=str, durable=False,
                 agents=[Agent("one", book, [Action("look", run=lambda c: None, risky=False)], HI, approved(book) if agent_ok else None)])


def test_a_field_needs_its_own_approval_and_can_limit_its_agents(tmp_path):
    f = team(tmp_path / "ok", ai_calls={"calls_per_day": 1, "allowed_models": ["script"]})
    cases = [f.run("x", caller=ANA) for _ in range(2)]
    assert [f.case(c)["status"] for c in cases] == ["finished", "stopped"]
    assert "field:team has made all 1 AI calls" in f["one"].jobs()[1].why
    for i, (options, says) in enumerate((({"agent_ok": False}, "one: The rules: nobody"), ({"field_ok": False}, "field:team: nobody"),
                                         ({"ai_calls": {"allowed_models": ["other"]}}, "does not allow"))):
        with pytest.raises(RuleProblem, match=says):
            team(tmp_path / str(i), **options)
        assert not (tmp_path / str(i)).exists()


def test_a_cluster_needs_its_own_approval(tmp_path):
    text = 'business = "T"\n[fields.left]\nagents = ["*"]\n[people]\napprove = ["L"]\nrelease = ["L"]\n[ai_calls]\ncalls_per_day = 1\n'
    file = tmp_path / "rules.toml"
    file.write_text(text)
    book = with_model({"business": "T", "people": {"release": ["Lead"]}, "if_a_fact_is_missing": "refuse"})
    around = {"business": "T", "agents": {"one": {}}, "people": {"approve": ["L"], "release": ["L"]}}

    def add(n):
        cluster = Cluster("all", rules=file, state=tmp_path / n, who_is=str, durable=False)
        return cluster.add("left", rules=around, approval=approved(around), agents=[
            Agent("one", book, [Action("look", run=lambda c: None, risky=False)], HI, approved(book))])
    with pytest.raises(RuleProblem, match="cluster:all"):
        add("a")
    approve_file(file)
    f = add("b")
    assert [f.case(f.run("x", caller=ANA))["status"] for _ in range(2)] == ["finished", "stopped"]


def test_the_examples_say_that_nobody_real_approved_them():
    files = list((Path(__file__).parents[2] / "examples").rglob("*.approval.toml"))
    assert len(files) >= 10 and all("Nobody real approved this" in f.read_text("utf-8") and "made up" in f.read_text("utf-8") for f in files)


KEYS = ["sk-ant-api03-" + "aB3" * 20, "sk-proj-" + "x1" * 20, "gsk_" + "a1" * 20]


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("place", ["# {}\n", 'about = "{}"\n'])
def test_a_key_pasted_into_the_rules_stops_everything_and_is_not_repeated(folder, key, place):
    file = folder / "rules.toml"
    file.write_text(place.format(key) + "\n".join(x for x in file.read_text("utf-8").splitlines() if not x.startswith("about")), "utf-8")
    with pytest.raises(RuleProblem, match="secret key") as told:
        start(folder)
    assert key not in str(told.value)
    with pytest.raises(ValueError, match="secret key"):
        approval.written(file, "Sam", "none")
    with pytest.raises(ValueError, match="secret key"):
        approve(folder, "Sam", "none", "Kim", "Owner", actions=False)
    assert not (folder / "rules.approval.toml").exists()


def test_ordinary_words_are_not_taken_for_keys():
    for text in ("risk-assessment-for-refunds-over-500-dollars", "task-1234567890-1234567890-abc", "sk-short1", "claude-haiku-5-5", "sha256:" + "a1" * 32):
        assert not approval.has_key(text)
