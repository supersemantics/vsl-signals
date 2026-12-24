"""What the ledger keeps when an agent's rules change, come back, or are changed without approval."""
import json
import re

import pytest
from helping import approved, with_model
from shop import ANA, rules
from test_approval import HI, team
from vsl_signals.cluster import Cluster
from vsl_signals.field import Agent
from vsl_signals.node import Action, Node, RuleProblem

JAN, MAR, MAY = (with_model(rules(rule=[]), calls=n) for n in (20, 10, 5))


def start(folder, book, ok=True, **more):
    return Node("a", rules=book, approval=approved(book if ok else JAN, **more), actions=[], state=folder / "s", who_is=str, model=HI, durable=False)


def refuse(folder, book, says="changed since", **more):
    with pytest.raises(RuleProblem, match=says) as told:
        start(folder, book, ok=False, **more)
    return str(told.value)


def entries(node_or_ledger, kind):
    ledger = getattr(node_or_ledger, "ledger", node_or_ledger)
    assert ledger.verify_integrity()
    found = list(ledger.store.all_entries())
    return [e for e in found if kind in e.payload] if kind != "rules" else [e for e in found if "rules_sha256" in e.payload]


def test_rules_point_to_the_ones_they_replace_and_bring_back(tmp_path):
    for book in (JAN, JAN, MAR, JAN, MAY, MAR, JAN):
        node = start(tmp_path, book)
    kept = entries(node, "rules")
    place = {e.entry_id: i for i, e in enumerate(kept)}
    assert [(place.get(e.payload.get("replaces")), place.get(e.payload.get("brings_back"))) for e in kept] == [
        (None, None), (0, None), (1, 0), (2, None), (3, 1), (4, 2)]
    for e in kept:
        if "brings_back" in e.payload:
            assert e.payload["rules_sha256"] == kept[place[e.payload["brings_back"]]].payload["rules_sha256"]


def test_a_memory_from_before_this_version_carries_on(tmp_path):
    node = start(tmp_path, JAN)
    with node._change() as db:
        db.execute("DELETE FROM about WHERE name LIKE 'rules_seen:%' OR name LIKE 'refused:%'")
    start(tmp_path, JAN)
    start(tmp_path, MAR)
    first, _, back = entries(start(tmp_path, JAN), "rules")
    assert back.payload["brings_back"] == first.entry_id


def test_rules_changed_without_approval_are_on_record(tmp_path):
    first, = entries(start(tmp_path, JAN), "rules")
    for _ in range(3):                                          # a service that keeps restarting writes it once
        refuse(tmp_path, MAR)
    refuse(tmp_path, MAY)
    node = start(tmp_path, JAN)                                 # and the agent carries on once it is put right
    assert node.run("x", caller=ANA).status == "finished"
    one, two = entries(node, "refused_to_start")
    kept = one.payload["refused_to_start"]
    assert kept["agent"] == "a" and "changed since they were approved" in kept["why"] and kept["last_ran_with"] == first.entry_id
    assert one.identity_key == first.identity_key and two.payload["refused_to_start"]["rules_sha256"] != kept["rules_sha256"] != first.payload["rules_sha256"]
    approved_later, = [e for e in entries(start(tmp_path, MAR), "rules") if e.payload["rules_sha256"] == kept["rules_sha256"]]
    refuse(tmp_path, MAY)                                       # after a good start, the same thing again is new
    assert approved_later and len(entries(start(tmp_path, MAR), "refused_to_start")) == 3


def test_a_new_agent_that_is_refused_leaves_nothing(tmp_path):
    refuse(tmp_path, MAR)
    assert not (tmp_path / "s").exists()
    (tmp_path / "s").mkdir()
    refuse(tmp_path, MAR)
    assert not list((tmp_path / "s").iterdir())


def test_no_key_and_nothing_endless_gets_into_the_ledger(tmp_path):
    start(tmp_path, JAN)
    key = "sk-ant-api03-" + "aB3" * 20
    refuse(tmp_path, JAN, "can't be read", approved_by={"person": "Kim", "role": "x", "at": key + "y" * 5000})
    entry, = entries(start(tmp_path, JAN), "refused_to_start")
    assert "aB3aB3" not in json.dumps(entry.to_dict()) and len(entry.payload["refused_to_start"]["why"]) <= 300


@pytest.mark.parametrize("harm, says", [("changed", "LedgerIntegrity|CannotStart"), ("cut short", "missing"), ("gone", "missing")])
def test_it_never_adds_to_a_ledger_that_is_not_right(tmp_path, harm, says):
    start(tmp_path, JAN)
    file = tmp_path / "s" / "evidence.jsonl"
    text = file.read_text("utf-8")
    if harm == "gone":
        file.unlink()
    else:
        file.write_text(text.replace("Test shop", "Best shop") if harm == "changed" else text.splitlines(True)[0], "utf-8", newline="\n")
    before = file.read_text("utf-8") if file.exists() else ""
    told = refuse(tmp_path, MAR)                                # it is still refused for the real reason, and says this too
    assert "could not be recorded" in told and re.search(says, told)
    assert file.read_text("utf-8") == before


def test_a_field_records_its_own_refusal_once_and_an_agents_too(tmp_path):
    def two(shared, agent_ok=True, field_ok=True):
        from vsl_signals.field import Field
        book = {**with_model({"business": "T", "people": {"release": ["Lead"]}, "if_a_fact_is_missing": "refuse"})}
        around = {"business": "T", "agents": {"one": {}, "two": {}}, "people": {"approve": ["Lead"], "release": ["Lead"]}, **shared}
        look = Action("look", run=lambda c: None, risky=False)
        return Field("team", rules=around, approval=approved(around) if field_ok else approved(book), state=tmp_path, who_is=str, durable=False,
                     agents=[Agent(n, book, [look], HI, approved(book) if agent_ok or n == "one" else approved(around)) for n in ("one", "two")])
    two({})
    for options in ({"field_ok": False}, {"field_ok": False}, {"agent_ok": False}):
        with pytest.raises(RuleProblem):
            two({}, **options)
    kept = [e.payload["refused_to_start"] for e in entries(two({}), "refused_to_start")]
    assert [(k["agent"], k.get("level")) for k in kept] == [("one", "field:team"), ("two", None)]


def test_a_cluster_records_it_as_well(tmp_path):
    from helping import approve_file
    file = tmp_path / "rules.toml"
    file.write_text('business = "T"\n[fields.left]\nagents = ["*"]\n[people]\napprove = ["L"]\nrelease = ["L"]\n[ai_calls]\ncalls_per_day = 1\n')
    approve_file(file)
    book = with_model({"business": "T", "people": {"release": ["Lead"]}, "if_a_fact_is_missing": "refuse"})
    around = {"business": "T", "agents": {"one": {}}, "people": {"approve": ["L"], "release": ["L"]}}

    def add(approval):
        return Cluster("all", rules=file, state=tmp_path / "s", who_is=str, durable=False).add("left", rules=around, approval=approved(around), agents=[
            Agent("one", book, [Action("look", run=lambda c: None, risky=False)], HI, approval)])
    add(approved(book))
    with pytest.raises(RuleProblem, match="nobody|changed"):
        add(approved(around))
    assert [e.payload["refused_to_start"]["agent"] for e in entries(add(approved(book)), "refused_to_start")] == ["one"]


def test_a_refusal_while_the_agent_is_running_does_not_disturb_it(tmp_path):
    running = start(tmp_path, JAN)
    refuse(tmp_path, MAR)
    assert running.run("x", caller=ANA).status == "finished"
    assert start(tmp_path, JAN).ledger.verify_integrity()


def test_a_field_that_never_ran_leaves_nothing(tmp_path):
    with pytest.raises(RuleProblem):
        team(tmp_path / "f", field_ok=False)
    assert not (tmp_path / "f").exists()
