"""An AI call is governed like any other action: declared, capped, retried only by the rule, and recorded."""
import json

import pytest
from helping import MINE, approved, with_model
from shop import ANA, BEN, Bank, child_code, rules, shop
from vsl_signals.node import Ask, ModelFailed, Node, Reply, RuleProblem, Say, ai, load_rules
from vsl_signals.node.actions import Action


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    slept = []
    monkeypatch.setattr(ai.time, "sleep", slept.append)
    return slept


def says(*todo):
    """Each item is a failure to raise or a step to return. The last one repeats."""
    def model(messages, tools):
        model.calls += 1
        now = todo[min(model.calls, len(todo)) - 1]
        if isinstance(now, Exception):
            raise now
        return now
    model.calls = 0
    return model


def build(folder, models, functions, caps=None, **options):
    book = {**rules(), "model": [{**MINE, **m} for m in models], "ai_calls": {"calls_per_job": 20, **(caps or {})}}
    bank = Bank(folder)
    pay = Action("refund", run=bank.pay, args={"order_id": "text", "amount": "number"}, fact_names=("order_id", "customer", "paid", "days"),
                 facts=lambda a, c: {"order_id": "A1", "customer": "ana", "paid": 80, "days": 1}, safe_to_retry=True)
    return Node("agent", rules=book, approval=approved(book), actions=[pay], state=folder / "state", who_is=str, durable=False,
                model=functions, **options)


ONE = {"id": "ONE"}
TWO = {"id": "TWO", "name": "second", "use_when": "ONE failed"}
DOWN, DONE = ModelFailed("service down"), Say("Done")
LEDGER = lambda node: [e.payload["ai_call"] for e in node.ledger.store.all_entries() if "ai_call" in e.payload]     # noqa: E731


def test_a_failure_the_rule_names_is_tried_again_and_the_wait_doubles(tmp_path, waits):
    node = build(tmp_path, [ONE], says(DOWN, DOWN, Reply(DONE, 10, 2, "script")))
    assert node.run("x", caller=ANA, run_id="j").status == "finished" and waits == [1, 2]
    assert [(c["id"], c["status"], c["tokens_in"]) for c in node.ai_calls("j")] == [
        ("j:ai:1", "failed", None), ("j:ai:2", "failed", None), ("j:ai:3", "worked", 10)]
    assert [(c["model"], c["used_when"], c["try"], c["became"], c["tokens_out"]) for c in LEDGER(node)] == [
        ("ONE", "normally", 1, "service down", None), ("ONE", "normally", 2, "service down", None), ("ONE", "normally", 3, "worked", 2)]
    assert node.ledger.audit().all_passed


def test_nothing_is_tried_more_often_than_the_rule_says(tmp_path, waits):
    model = says(DOWN)
    node = build(tmp_path, [ONE], model)
    run = node.run("x", caller=ANA)
    assert (run.status, model.calls, len(waits)) == ("stopped", 3, 2) and "no other model" in run.why
    assert len(node.ai_calls()) == 3                            # what stopped the job is not a call


@pytest.mark.parametrize("failure", [ModelFailed("too busy"), ModelFailed("not allowed"), ModelFailed("bad request"),
                                     ModelFailed("cut short"), RuntimeError("a bug"), TimeoutError()])
def test_a_failure_the_rule_does_not_name_is_never_tried_again(tmp_path, failure):
    model = says(failure)
    assert build(tmp_path, [ONE], model).run("x", caller=ANA).status == "stopped" and model.calls == 1


def test_one_try_means_one_try(tmp_path):
    model = says(DOWN)
    assert build(tmp_path, [{**ONE, "retry": {"most_tries": 1}}], model).run("x", caller=ANA).status == "stopped" and model.calls == 1


def test_a_backup_takes_over_and_stays(tmp_path):
    one, two = says(DOWN), says(Ask("refund", {"order_id": "A1", "amount": 5}), DONE)
    node = build(tmp_path, [ONE, TWO], {"ONE": one, "TWO": two})
    assert node.run("x", caller=ANA).status == "finished" and (one.calls, two.calls) == (3, 2)
    assert [c["used_when"] for c in LEDGER(node)][-1] == "ONE failed"


def test_another_model_is_not_a_way_round_a_no(tmp_path):
    two = says(DONE)
    run = build(tmp_path, [ONE, TWO], {"ONE": says(ModelFailed("declined")), "TWO": two}).run("x", caller=ANA)
    assert (run.status, two.calls) == ("stopped", 0) and "declined" in run.why


def test_the_job_chooses_the_model_and_the_first_that_fits_wins(tmp_path):
    used = {i: says(DONE) for i in ("ONE", "BIG", "HUGE")}
    node = build(tmp_path, [ONE, {"id": "BIG", "use_when": "job.amount > 500"}, {"id": "HUGE", "use_when": "job.amount > 900"}], used)
    for amount in (500, 501, 1000):
        node.run("x", caller=ANA, job={"amount": amount})
    assert {i: m.calls for i, m in used.items()} == {"ONE": 1, "BIG": 2, "HUGE": 0}
    with pytest.raises(ValueError, match="amount"):
        node.run("x", caller=ANA)


def test_the_answer_of_an_undeclared_model_is_not_used(tmp_path):
    model = says(Reply(Ask("refund", {"order_id": "A1", "amount": 5}), 1, 1, "script-mini"))
    run = build(tmp_path, [ONE], model).run("x", caller=ANA)
    assert run.status == "stopped" and "script-mini answered" in run.why and Bank(tmp_path).books() == []


@pytest.mark.parametrize("answered, same", [
    ("m", True), ("m-20260101", True), ("m-2026-01-01", True), ("m:latest", True), ("m-mini", False), ("m-5", False), ("m2", False), ("n", False)])
def test_what_counts_as_the_same_model(answered, same):
    assert ai.same_model("m", answered) == same


def test_the_cap_counts_every_try(tmp_path):
    model = says(DOWN, Ask("refund", {"order_id": "A1", "amount": 1}))
    run = build(tmp_path, [ONE], model, {"calls_per_job": 4}).run("x", caller=ANA)
    assert (run.status, model.calls) == ("out of steps", 4) and "all 4 AI calls" in run.why


def test_a_daily_cap_covers_every_job_and_frees_up_by_itself(tmp_path):
    now, model = [1_000_000.0], says(DONE)
    node = build(tmp_path, [ONE], model, {"calls_per_day": 2}, clock=lambda: now[0])
    assert [node.run("x", caller=c, run_id=r).status for c, r in ((ANA, "a"), (BEN, "b"), (ANA, "c"))] == ["finished", "finished", "stopped"]
    node.carry_on()
    assert model.calls == 2 and "in a day" in node.jobs()[2].why
    assert any("stopped_by" in e.payload for e in node.ledger.store.all_entries())
    now[0] += 86401
    node.carry_on()
    assert node.jobs()[2].status == "finished" and model.calls == 3


def test_a_token_cap_needs_the_tokens_to_be_known(tmp_path):
    (tmp_path / "2").mkdir()
    node = build(tmp_path, [ONE], says(Reply(DONE, 90, 20)), {"tokens_per_day": 100})
    assert [node.run("x", caller=ANA).status for _ in range(2)] == ["finished", "stopped"]
    node = build(tmp_path / "2", [ONE], says(DONE), {"tokens_per_day": 100})
    assert [node.run("x", caller=ANA).status for _ in range(2)] == ["finished", "stopped"]
    assert "did not say how many" in node.jobs()[1].why


def test_a_person_can_try_a_stopped_job_again_but_not_past_its_cap(tmp_path):
    node = build(tmp_path, [ONE], says(DOWN), {"calls_per_job": 5})
    node.run("x", caller=ANA, run_id="j")
    node.carry_on(), node.resume()
    assert node.jobs()[0].status == "stopped"
    assert node.try_again("j").status == "out of steps" and len(node.ai_calls("j")) == 5
    with pytest.raises(ValueError):
        node.try_again("j")


def test_a_crash_during_a_call_uses_up_a_try(tmp_path):
    from shop import Path
    done = child_code(tmp_path, "import os\nshop(folder, model=lambda m, t: os._exit(9)).run('x', caller=ANA, run_id='j')")
    assert done.returncode == 9, done.stderr
    model = says(DOWN)
    node = shop(Path(tmp_path), model=model)
    node.resume()
    assert node.jobs()[0].status == "stopped" and model.calls == 2      # three in all


def test_a_model_can_not_reach_the_history(tmp_path):
    def model(messages, tools):
        messages.clear(), tools.clear()
        return DONE
    assert build(tmp_path, [ONE], model).run("Hello", caller=ANA).messages[0]["text"] == "Hello"


def test_nothing_said_and_no_error_text_reaches_the_ledger(tmp_path):
    node = build(tmp_path, [ONE], says(RuntimeError("private words"), DONE))
    node.run("a private goal", caller=ANA)
    kept = json.dumps([e.payload for e in node.ledger.store.all_entries()], default=str)
    assert "private" not in kept and LEDGER(node)[0]["became"] == "error"


def test_the_ledger_says_which_models_and_why(tmp_path):
    node = build(tmp_path, [ONE], says(DONE))
    models = [e.payload["models"] for e in node.ledger.store.all_entries() if "models" in e.payload]
    assert models == [[{"id": "ONE", "provider": "my own", "name": "script", "reason": "A test", "use_when": "normally", "most_tries": 3,
                        "tried_again_if": ["service down"]}]]
    assert [e.payload["ai_calls"] for e in node.ledger.store.all_entries() if "ai_calls" in e.payload] == [{"calls_per_job": 20}]


# -- what the file must say ---------------------------------------------


def problems(change, caps={"calls_per_job": 5}):        # noqa: B006
    book = {"business": "T", "people": {"release": ["Lead"]}, "if_a_fact_is_missing": "refuse", "model": change, "ai_calls": caps}
    with pytest.raises(RuleProblem) as found:
        load_rules({k: v for k, v in book.items() if v is not None}, [])
    return "\n".join(found.value.problems) if hasattr(found.value, "problems") else str(found.value)


@pytest.mark.parametrize("change, says", [
    ({"reason": " "}, "reason is not filled in"), ({"reason": None}, "reason is not filled in"), ({"provider": "acme"}, "provider must be one of"),
    ({"retry": None}, "say how often"), ({"retry": {}}, "most_tries"), ({"retry": {"most_tries": 11, "only_if": ["too busy"], "wait": "1 second"}}, "10 at most"),
    ({"retry": {"most_tries": 2, "wait": "1 second"}}, "which failures"), ({"retry": {"most_tries": 2, "only_if": ["declined"], "wait": "1 second"}}, "only_if must"),
    ({"retry": {"most_tries": 2, "only_if": ["too busy"]}}, "wait should"), ({"retry": {"most_tries": 1, "wait": "1 second"}}, "nothing is tried again"),
    ({"use_when": "often"}, "use_when must be"), ({"use_when": "request.amount > 5"}, "use_when must be"), ({"use_when": "job.a > job.b"}, "use_when must be"),
    ({"use_when": "GHOST failed"}, "no model called GHOST"), ({"use_when": "M failed"}, "can never be used"), ({"use_when": "job.a > 5"}, "Exactly one"),
    ({"url": "http://x"}, "url is only for"), ({"provider": "local"}, "url should"), ({"provider": "local", "url": "http://example.com/v1"}, "not on this machine"),
    ({"provider": "local", "url": "http://localhost@example.com/v1"}, "url should"),
    ({"provider": "another service", "url": "http://x.com/v1", "key_from": "none"}, "https"), ({"provider": "another service", "url": "https://x.com/v1"}, "key_from must"),
    ({"provider": "openai", "key_from": "sk-abc123"}, "never the key itself"), ({"nme": "x"}, "misspelt")])
def test_a_model_must_be_fully_declared(change, says):
    assert says in problems([{k: v for k, v in {**MINE, **change}.items() if v is not None}])


@pytest.mark.parametrize("models, caps, says", [
    ([MINE], None, "calls_per_job"), ([MINE], {}, "calls_per_job"), ([MINE], {"calls_per_job": 0}, "1 or more"), ([MINE], {"calls_per_job": True}, "1 or more"),
    (None, {"calls_per_job": 5}, "no [[model]]"), (MINE, {"calls_per_job": 5}, "two brackets"), ([MINE, MINE], {"calls_per_job": 5}, "Two models are called"),
    ([MINE], {"calls_per_job": 5, "allowed_models": ["x"]}, "misspelt")])
def test_there_must_be_a_cap(models, caps, says):
    assert says in problems(models, caps)


def test_the_agent_does_not_start_without_what_its_models_need(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    book = with_model(rules(rule=[]))
    real = with_model(rules(rule=[]), provider="openai")
    for given, model, says in ((book, None, "give its function"), (rules(rule=[]), says_hi, "do not declare it"),
                               (book, {"X": says_hi, "M": says_hi}, "has X"), (real, None, "OPENAI_API_KEY is not set"),
                               (real, says_hi, "only for a")):
        with pytest.raises(RuleProblem, match=says):
            Node("a", rules=given, approval=approved(given), actions=[], state=tmp_path / "s", who_is=str, model=model)
    assert not (tmp_path / "s").exists()


def says_hi(messages, tools):
    return Say("Hi")
