# VSL Signals

> **Coding agents (Claude Code, Codex and others): read [AGENTS.md](https://github.com/supersemantics/vsl-signals/blob/main/AGENTS.md) before you build anything.** It says how, and what never to do.

Runs AI agents inside rules their business wrote.

**The model asks. The rules decide.** A model can be tricked by a clever message, so Signals never relies on the model to behave. It can only ask for an action. The limits, the facts and the holds are kept where it cannot reach them.

One package, three layers:

| Layer | What it runs | Use it when |
|---|---|---|
| [**Node**](https://github.com/supersemantics/vsl-signals/blob/main/docs/node.md) | One agent | You have an agent that does something that matters, such as paying a refund |
| [**Field**](https://github.com/supersemantics/vsl-signals/blob/main/docs/field.md) | A team of Nodes | Several agents share a limit, or pass cases to each other |
| [**Cluster**](https://github.com/supersemantics/vsl-signals/blob/main/docs/cluster.md) | Many Fields | You have many agents at once, or several machines |

A Cluster wraps Fields, and a Field wraps Nodes. Each layer adds rules to the ones inside it. **Nothing inside can loosen them.** Start with a Node, and add a layer when you need it.

Version 0.10.0 is an early release for trying out, not for production. It needs Python 3.11 or newer.

## Install

```
pip install vsl-signals
```

```python
from vsl_signals import Node, Field, Cluster
```

## Connect your AI model

Signals includes no model of its own. You declare the ones the agent may use in its rules file, with a reason for each:

```toml
[[model]]
id = "MAIN"
provider = "claude"             # or "openai", "local", "another service", "claude code", "my own"
name = "<model name>"
reason = "Good enough for short refund chats, at a low price"
use_when = "normally"           # another could be "job.amount > 500" or "MAIN failed"
retry = {most_tries = 3, only_if = ["too busy", "service down", "timed out"], wait = "2 seconds"}

[ai_calls]
calls_per_job = 20              # every try counts
calls_per_day = 2000
```

**Without all of this, the agent does not start.** It also needs a person's approval:

```
signals-approve rules.toml agent.py
```

An AI may write and review the rules, but only a person approves them. The approval is recorded with the time and a hash of the rules. Change the rules, and they need approving again. For approvals nobody can fake by editing a file, have people [sign them](https://github.com/supersemantics/vsl-signals/blob/main/docs/signing.md), with a quantum-safe signature as well as today's kind.

`node.run()` then asks the model for its next step, checks it against the rules, does it if they allow it, and tells the model what happened, until the job is done. Every AI call is recorded: which model, why that one, which try, and the tokens it used.

[docs/models.md](https://github.com/supersemantics/vsl-signals/blob/main/docs/models.md) has the rest. If your agent already calls a model, for example in LangGraph, you need none of this: send each action through `node.ask()`.

## Try it

```
git clone https://github.com/supersemantics/vsl-signals
cd vsl-signals
pip install -e .
python examples/refund/refund_agent.py
python examples/refund_team/refund_team.py
python examples/swarm/swarm.py
```

No AI account is needed: the "models" are fixed scripts, and their rules come with a made-up approval.

| Example | What it shows |
|---|---|
| `refund_agent.py` | **Node:** a shop and a bank on the same code with different rules. One model has been completely fooled, and one bank pays 10 times too much |
| `refund_team.py` | **Field:** three agents with a $1,000 daily limit for the team. On their own they pay $1,200. As a Field they pay $900, and $300 waits for a person |
| `swarm.py` | **Cluster:** 100 agents in 4 programs, each giving a $30 refund at the same moment. On their own they pay $3,000. As a Cluster they pay $990, against a $1,000 limit |

## What a rule looks like

```toml
[[rule]]
id = "REF-02"
action = "refund"
say = "Refunds on an order never add up to more than was paid"
add_up = "request.amount"
for_each = "fact.order_id"
never_more_than = "fact.paid"

[people]
approve = ["Support lead"]
release = ["Support lead"]
```

Rules are written the same way in all three layers.

## Building your own

1. The business fills in [`RULES_FORM.md`](https://github.com/supersemantics/vsl-signals/blob/main/RULES_FORM.md), in its own words.
2. A developer, or a coding agent, copies [`examples/start_here`](https://github.com/supersemantics/vsl-signals/tree/main/examples/start_here) and connects your systems.
3. `signals-check rules.toml agent.py` says what is wrong or missing before anything runs.
4. A person reads the rules and approves them: `signals-approve rules.toml agent.py`.

[docs/node.md](https://github.com/supersemantics/vsl-signals/blob/main/docs/node.md) has the rest, including [what you must provide](https://github.com/supersemantics/vsl-signals/blob/main/docs/node.md#what-you-must-provide) and [what it does not do](https://github.com/supersemantics/vsl-signals/blob/main/docs/node.md#what-it-does-not-do). Read those two before you rely on it.

## More

- [docs/models.md](https://github.com/supersemantics/vsl-signals/blob/main/docs/models.md): AI models, retries, caps and approval
- [docs/signing.md](https://github.com/supersemantics/vsl-signals/blob/main/docs/signing.md): signed approvals, built in or with AWS, Google or your own service
- [VOCABULARY.md](https://github.com/supersemantics/vsl-signals/blob/main/VOCABULARY.md): the VSL name for each part, and where Signals doesn't fully match VSL yet
- [docs/record-format.md](https://github.com/supersemantics/vsl-signals/blob/main/docs/record-format.md): what is written to the ledger
- [CHANGELOG.md](https://github.com/supersemantics/vsl-signals/blob/main/CHANGELOG.md): what changed, and how to move from the three separate packages

Signals runs on [VSL-Core](https://github.com/supersemantics/VSL-Core). It works on its own. X-VERBA is a separate assurance layer that can use its records as evidence.

## Tests

```
pip install -e .[dev]
pytest -n 8
```

Apache 2.0 licence. See [LICENSE](https://github.com/supersemantics/vsl-signals/blob/main/LICENSE).
