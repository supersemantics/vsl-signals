# Changelog

## 0.9.0 (2026-12-25): AI calls are declared, capped, recorded and approved

**An agent with a model does not start until its rules file says which models it may use and why, when each is used, how often to try again, and the most calls it may make. A person must then approve the file.** Before, `node.run()` called whatever function it was given, and the ledger didn't show it.

**What to change if you use `model=`:**

1. Add `[[model]]` and `[ai_calls]` to each agent's rules file. For a function of your own, use `provider = "my own"` and keep `model=`.
2. Remove `most_steps`. `calls_per_job` replaces it, and counts every try.
3. Have a person run `signals-approve rules.toml agent.py`, and `signals-approve` on a Field's or Cluster's rules.

If you only use `node.ask()`, nothing changes.

- **New: models built in.** Claude, OpenAI, a model on your own machine, any OpenAI-style service, and Claude Code, using each one's own way of asking for tools. Nothing extra to install. `examples/models.py` is gone.
- **New: a model is chosen by the rules,** by the job or because another failed. The AI never chooses. An answer from a model that isn't declared is not used.
- **New: the retry rule.** Signals never tries again unless the file says so, and never more than 10 times.
- **New: caps** on calls for each job and day, and on tokens for each day. A Field or Cluster can add one for all its agents, and list the models they may use.
- **New: every AI call is in the ledger,** with an ID, the model, why it was chosen, which try, what became of it, and the tokens. Never the wording. `node.ai_calls()` lists them.
- **New: `signals-approve`.** An AI may write and review the rules. Only a person approves them. It is kept with the time and a hash of the rules, and any change needs approving again.
- **New: a key pasted into the rules stops the agent,** even in a comment, so it doesn't get copied or published by mistake.
- **Changed:** if a model fails, `node.run()` no longer raises its error. The job becomes `stopped`, `run.why` says why, and `node.try_again()` starts it again.

**What has been tried with real models:** Claude, directly and through Claude Code. **OpenAI, a model on your own machine, and other OpenAI-style services have only been tested against a pretend service.** Try yours with pretend actions first, and tell us if something is wrong.

[docs/models.md](docs/models.md) has the details, and what an approval does not prove.

## 0.8.0 (2026-12-24): an approval covers only what the person was shown

- **Fixed: an approval could get past a rule that refuses.** If a fact was missing, the request went to a person. If the fact then turned up and broke the rule, the approval still let it through. Now the rule refuses.
- **Fixed: approving "a fact is missing" also approved whatever the fact turned out to be.** If it breaks a rule that asks a person, they are now asked again, with the real reason.
- **Fixed: approving a rule that has been reworded since.** If the rules file changes what a rule says while a request waits, the person is asked again, with the new words.
- A rule with `otherwise = "ask a person"` now runs as a VSL-Core `PreNode`. A rule that refuses, or one about the result, runs as an `Invariant`. Before, both were Invariants. This is so in a Node, a Field and a Cluster.
- The ledger says which it was (`construct`), and `signals-check` shows it beside each rule. Rules files and memory need no change.

## 0.7.0 (not yet released): one package

Node, Field and Cluster are now one repo and one package, `vsl-signals`. One install gives you all three. They work as before.

**Upgrading from the three separate packages:**

1. `pip uninstall vsl-signals-node vsl-signals-field vsl-signals-cluster`
2. Install `vsl-signals`.
3. Change the imports:

| Before | After |
|---|---|
| `from vsl_signals_node import Node` | `from vsl_signals import Node` |
| `from vsl_signals_field import Field` | `from vsl_signals import Field` |
| `from vsl_signals_cluster import Cluster` | `from vsl_signals import Cluster` |
| `vsl_signals_node.memory` and other inner parts | `vsl_signals.node.memory` |

Rules files, `state` folders, ledgers, `signals-check` and `signals-hub` stay the same.

- **Changed:** needs VSL-Core 0.6 (`super-semantics-vsl>=0.6,<0.7`).

Before 0.7.0: Node 0.6.1, Field 0.2.1 and Cluster 0.1.1. Their changes are in [docs/old-changelogs.md](docs/old-changelogs.md).
