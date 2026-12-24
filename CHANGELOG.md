# Changelog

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
