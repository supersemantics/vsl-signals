import pytest
from shop import ANA, BEN, Bank, refund, rules, shop
from vsl_signals.node import Action, Node


def held(tmp_path, **options):
    node = shop(tmp_path, **options)
    for _ in range(3):
        assert refund(node, "B1", 5).status == "refused"
    return node


def test_a_hold_outlives_restarts_other_agents_and_time(tmp_path):
    now = [1000.0]
    held(tmp_path, clock=lambda: now[0])
    now[0] += 10 * 86400
    for name in ("agent", "a-new-copy"):
        assert refund(shop(tmp_path, name=name, clock=lambda: now[0]), "A1", 10).status == "held"


def test_one_customers_hold_does_not_stop_another(tmp_path):
    assert refund(held(tmp_path), "B1", 10, BEN).status == "done"


def test_only_the_named_person_can_release(tmp_path):
    node = held(tmp_path)
    key = node.holds()[0]["key"]
    for proof in ("other-proof", "Lead", "", None):
        with pytest.raises(PermissionError):
            node.release(key, proof, why="please")
    with pytest.raises(ValueError):
        node.release(key, "lead-proof", why=" ")
    assert not node.ledger.audit().all_passed         # an open hold shows in the audit
    node.release(key, "lead-proof", why="Spoke to the customer")
    assert refund(node, "A1", 10).status == "done"
    assert refund(node, "B1", 5).status == "refused" and not node.holds()   # the count started again
    assert node.ledger.audit().all_passed


def test_refusals_stop_counting_when_the_business_says(tmp_path):
    now = [1000.0]
    node = shop(tmp_path, clock=lambda: now[0])
    for _ in range(4):
        refund(node, "B1", 5)
        now[0] += 86400 * 0.6
    assert not node.holds()


def test_another_tool_can_hold_the_agent(tmp_path):
    node = shop(tmp_path)
    node.hold("Looks odd", by="monitoring")
    assert refund(node, "A1", 1, BEN).status == "held"


def test_a_person_decides_what_is_over_the_limit(tmp_path):
    book = rules()
    book["rule"][2]["never_more_than"] = 100
    bank = Bank(tmp_path)
    node = shop(tmp_path, bank, book=book)
    out = refund(node, "A2", 200)
    assert out.status == "waiting" and bank.books() == []
    with pytest.raises(PermissionError):
        node.approve(out.call_id, "other-proof")
    assert node.approve(out.call_id, "lead-proof").status == "done"
    with pytest.raises(ValueError):
        node.approve(out.call_id, "lead-proof")
    assert len(bank.books()) == 1


def test_approval_covers_only_what_the_person_saw(tmp_path):
    book = rules()
    book["rule"][2]["never_more_than"] = 100
    bank = Bank(tmp_path)
    node = shop(tmp_path, bank, book=book)
    first, second = refund(node, "A2", 300), refund(node, "A2", 300)
    assert node.approve(first.call_id, "lead-proof").status == "done"
    assert node.approve(second.call_id, "lead-proof").status == "refused"   # 600 on a 450 order
    assert len(bank.books()) == 1


def test_a_missing_fact_goes_to_a_person_and_nobody_can_wave_it_through(tmp_path):
    down = [True]

    def facts(args, caller):
        if down[0]:
            raise ConnectionError
        from shop import look_up
        return look_up(args, caller)
    bank = Bank(tmp_path)
    node = shop(tmp_path, bank, facts=facts)
    out = refund(node, "A1", 80)
    assert out.status == "waiting"
    assert node.approve(out.call_id, "lead-proof").status == "waiting" and bank.books() == []
    down[0] = False
    assert node.approve(out.call_id, "lead-proof").status == "done"


def test_declined_is_final(tmp_path):
    node = shop(tmp_path, facts=lambda a, c: {})
    out = refund(node, "A1", 80)
    node.decline(out.call_id, "lead-proof")
    with pytest.raises(ValueError):
        node.approve(out.call_id, "lead-proof")


def test_the_caller_must_be_known(tmp_path):
    with pytest.raises(ValueError):
        refund(shop(tmp_path), "A1", 1, {})


def test_no_personal_details_in_the_permanent_record(tmp_path):
    node = shop(tmp_path)
    refund(node, "A1", 77)
    refund(node, "B1", 77)
    text = (tmp_path / "state" / "evidence.jsonl").read_text()
    assert '"ana"' not in text and "77" not in [w.strip('",:{} ') for w in text.split()] and "A1" not in text


def test_only_the_agent_that_placed_a_hold_can_have_it_released(tmp_path):
    from shop import rules
    one = shop(tmp_path)
    two = shop(tmp_path, name="two", book=rules(people={"approve": ["Someone else"], "release": ["Someone else"]}))
    for _ in range(3):
        refund(one, "B1", 5)
    key = one.holds()[0]["key"]
    with pytest.raises(PermissionError, match="agent placed this hold"):
        two.release(key, "other-proof", why="x")
    one.release(key, "lead-proof", why="ok")


def late_fact(tmp_path, otherwise, new_words=None):
    """One rule on a fact that can't be looked up at first. Then it can, and it breaks the rule."""
    known, paid = {}, []

    def facts(args, caller):
        return {"n": known["n"]}

    def book(say):
        return {"business": "T", "people": {"approve": ["Boss"], "release": ["Boss"]}, "hold": {"after_refusals": 9, "applies_to": "caller.id"},
                "rule": [{"id": "most", "action": "pay", "say": say, "require": "fact.n <= 5", "otherwise": otherwise},
                         {"id": "a", "action": "pay", "say": "a is at most 10", "require": "request.a <= 10"}]}

    def start(say):
        return Node("late", rules=book(say), state=tmp_path, who_is=lambda proof: "Boss", durable=False, actions=[
            Action("pay", run=lambda call: paid.append(call.id), args={"a": "number"}, facts=facts, fact_names=("n",))])
    node = start("n is at most 5")
    out = node.ask("pay", {"a": 1}, caller={"id": "ana"})
    assert out.status == "waiting" and "A fact is missing" in out.reason
    known["n"] = 99
    if new_words:
        node = start(new_words)
    return node, node.approve(out.call_id, "x"), paid


def test_nobody_can_approve_past_an_invariant(tmp_path):
    node, out, paid = late_fact(tmp_path, "refuse")
    assert (out.status, out.reason, paid) == ("refused", "n is at most 5", [])


def test_a_person_sees_the_real_reason_before_allowing_it(tmp_path):
    node, out, paid = late_fact(tmp_path, "ask a person")
    assert (out.status, out.reason, paid) == ("waiting", "n is at most 5", [])
    assert node.approve(out.call_id, "x").status == "done" and paid == [out.call_id]


def test_new_wording_while_it_waits_does_not_turn_missing_into_agreed(tmp_path):
    node, out, paid = late_fact(tmp_path, "ask a person", new_words="No more than 5")
    assert (out.status, out.reason, paid) == ("waiting", "No more than 5", [])
    assert node.approve(out.call_id, "x").status == "done" and paid == [out.call_id]


def test_a_rule_reworded_after_it_was_shown_is_asked_again(tmp_path):
    big = rules()
    node = shop(tmp_path, book=big)
    first = refund(node, "A2", 450)
    assert first.status == "done"
    out = refund(node, "A1", 80)
    assert (out.status, out.reason) == ("waiting", "Customer limit")
    big = rules(rule=[{**r, "say": "Customer limit; no exceptions over $50"} if r["id"] == "customer" else r for r in big["rule"]])
    node = shop(tmp_path, book=big)
    again = node.approve(out.call_id, "lead-proof")
    assert (again.status, again.reason) == ("waiting", "Customer limit; no exceptions over $50")
    assert node.approve(out.call_id, "lead-proof").status == "done"


def test_one_approval_covers_every_reason_shown_even_with_semicolons(tmp_path):
    book = rules(rule=[{**r, "say": r["say"] + "; ask first"} if r["id"] in ("customer", "all") else r for r in rules()["rule"]])
    node = shop(tmp_path, book=book)
    refund(node, "B1", 100, caller=BEN)
    refund(node, "A2", 450)
    out = refund(node, "A1", 80)
    assert out.reason == "Customer limit; ask first; Shared limit; ask first"
    assert node.approve(out.call_id, "lead-proof").status == "done"
