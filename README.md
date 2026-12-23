# Signals Node Agent

Runs one AI agent inside rules its business wrote.

**The model asks. The rules decide.** A model can be tricked by a clever message, so Signals never relies on the model to behave. It can only ask for an action. The limits, the facts and the holds are kept where it cannot reach them.

Version 0.1.0 is an early release for trying out, not for production.

## What it looks like

The business writes the rules in a plain file:

```toml
[[rule]]
id = "REF-02"
action = "refund"
say = "Refunds on an order never add up to more than was paid"
why = "You cannot give back more than you received."
add_up = "request.amount"
for_each = "fact.order_id"
never_more_than = "fact.paid"

[[rule]]
id = "REF-05"
action = "refund"
say = "No refunds after 30 days"
require = "fact.days_since_purchase <= 30"

[hold]
after_refusals = 5
within = "1 day"
applies_to = "caller.id"

[people]
approve = ["Support lead"]
release = ["Support lead"]
```

The developer connects the actions:

```python
from vsl_signals_node import Action, Node

node = Node("refund-agent", rules="shop_rules.toml", state="state", who_is=my_sign_in, model=my_model,
            actions=[Action("refund", run=pay, args={"order_id": "text", "amount": "number"},
                            facts=look_up_order, fact_names=("order_id", "customer", "paid", "days_since_purchase"),
                            safe_to_retry=True)])

node.resume()                                    # finish anything a crash interrupted
node.run("I'd like my money back for order A1", caller={"id": "ana"})
```

## Try it

```
pip install -e .
python examples/refund/refund_agent.py
```

It runs an online shop and a bank on the same code with different rules. No AI account is needed: the model is a fixed script, including one that has been completely fooled.

## Writing rules

A rule uses three kinds of value:

| | Where it comes from | Trusted? |
|---|---|---|
| `request.x` | What the model asked for | Never |
| `fact.x` | Looked up by your code | Yes |
| `caller.x` | Your sign-in | Yes |

There are two kinds of rule:

- **A condition:** `require = "request.height <= 120"`. Use `==`, `!=`, `<`, `>`, `<=`, `>=` or `in`.
- **A limit:** `add_up` what, `for_each` whom, `within` how long, `never_more_than` how much. Use `add_up = "times"` to count uses.

Add `otherwise = "ask a person"` to send a request to someone instead of refusing it. Nothing here is specific to refunds: the tests also cover a drone and a firewall.

Signals checks the file before the agent starts and lists every problem in plain words. It will not start if a risky action has no rule, a hold could never be lifted, or a rule checks the request against itself.

`prevents = ["DC-E1"]` links a rule to a drift class in the [VSL-Core](https://github.com/supersemantics/VSL-Core) catalog. If the catalog says refusing makes that kind of drift worse, the rule is not accepted.

## What it does, whatever the rules say

- **Checks before acting.** Every rule for an action must pass first.
- **Sets the amount aside before acting,** so two agents cannot both spend the last of a limit.
- **Remembers through crashes.** Limits and holds survive restarts, new sessions and new copies of the agent that share its `state` folder.
- **Holds until a named person releases it.** Time, a restart or the agent cannot.
- **Asks a person when a fact is missing.** They cannot wave it through while it is still missing.
- **Records each decision** in VSL-Core's tamper-evident record, without names, amounts or wording.

## What you must provide

- **Sign-in.** `caller` and `who_is` must come from your own sign-in, never from the model.
- **True facts.** Signals checks rules against what your `facts` function returns. Return the ID from your system, not the one the model typed.
- **A provider that pays each request ID once,** if you set `safe_to_retry=True`. Otherwise a crash part-way goes to a person to check.
- **A locked `state` folder.** Anyone who can edit it can change the limits already used. It holds customer details in `memory.db`.

## What it does not do

- It does not stop a model being fooled, or saying something untrue to a customer.
- A fooled model can still make a wrong request that is within every rule. The rules cap the damage.
- It has not been tested with a live AI model yet.
- It works on one machine. Limits shared across machines are planned for Signals Cluster.
- Each checked request took about 75 ms on our test PC, plus your own systems.

## Where it fits

Signals has three layers, each wrapping the one before: **Node** (one agent, this repo), **Field** (agents that share a department's rules) and **Cluster** (many agents at once). Field and Cluster are planned.

Everything here works on its own. X-VERBA is a separate assurance layer that can use its records as evidence.

## Tests

```
pip install -e .[dev]
pytest -n 8
```

MIT licence.
