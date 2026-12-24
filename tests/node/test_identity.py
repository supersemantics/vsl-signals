"""Who the agent is, and who asked."""
from shop import ANA, BEN, Bank, refund, rules, shop
from vsl_core import Invariant, PreNode
from vsl_signals.node import Ask, Say


def test_an_agent_keeps_its_identity_and_each_start_is_a_new_instance(tmp_path):
    first = shop(tmp_path)
    second = shop(tmp_path, book=rules(business="Renamed"), model=lambda m, t: Say("a new model"))
    other = shop(tmp_path, name="other")
    assert first.instance.identity_key == second.instance.identity_key != other.instance.identity_key
    assert len({n.instance.instance_id for n in (first, second, other)}) == 3


def test_every_entry_says_which_agent_and_who_asked(tmp_path):
    node = shop(tmp_path)
    ana, ben = refund(node, "A1", 5), refund(node, "B1", 5, BEN)
    entries = list(node.ledger.store.all_entries())
    assert {(e.identity_key, e.instance_id) for e in entries} == {
        (str(node.instance.identity_key), node.instance.instance_id)}
    asked = {c: {e.payload["origin"]["asked_by"] for e in entries if e.decision_id == c} for c in (ana.call_id, ben.call_id)}
    assert all(len(who) == 1 for who in asked.values()) and asked[ana.call_id] != asked[ben.call_id]
    assert node.trace(ana.call_id)["asked_by"] == ANA


def test_requests_from_one_job_share_a_case(tmp_path):
    def model(messages, tools):
        return Ask("refund", {"order_id": "A1", "amount": 1}) if len(messages) < 4 else Say("Done")
    node = shop(tmp_path, model=model)
    node.run("x", caller=ANA, run_id="job")
    assert {e.payload["origin"]["case"] for e in node.ledger.store.all_entries() if e.decision_id} == {"job"}
    assert node.trace("job:2")["case"] == "job" and node.trace("job:2")["through"] == [str(node.instance.identity_key)]


def test_a_person_stepping_in_does_not_change_who_asked(tmp_path):
    book = rules()
    book["rule"][2]["never_more_than"] = 100
    node = shop(tmp_path, Bank(tmp_path), book=book)
    out = refund(node, "A2", 200)
    node.approve(out.call_id, "lead-proof")
    origins = [e.payload["origin"] for e in node.ledger.store.all_entries() if e.decision_id == out.call_id]
    assert len(origins) > 8 and all(o == origins[0] for o in origins)


def test_a_rule_is_a_pre_node_if_a_person_may_allow_it_and_an_invariant_if_not(tmp_path):
    node = shop(tmp_path, look=lambda call: None)
    kinds = {r.id: PreNode if r.otherwise == "ask a person" and not r.afterwards else Invariant for r in node.rules.rules}
    assert {i: type(g.construct) for i, g in node._gates.items()} == kinds and set(kinds.values()) == {PreNode, Invariant}
    refund(node, "A1", 5)
    said = {e.payload["primitive_name"]: e.payload["construct"] for e in node.ledger.store.all_entries() if "primitive_name" in e.payload}
    assert said and all(said[i] == ("Pre-Node" if k is PreNode else "Invariant") for i, k in kinds.items() if i in said)
    assert set(said.values()) == {"Pre-Node", "Invariant"}
    assert not any("gamma" in key for e in node.ledger.store.all_entries() for key in e.payload)     # we don't measure it
