# The words a Cluster uses

Signals follows VSL, the VERBA Specification Language. This page covers the words that belong to a **Cluster**. The others are explained where they belong:

- Rules, outcomes, people, identity and drift: [Node vocabulary](https://github.com/supersemantics/vsl-signals-node/blob/main/VOCABULARY.md)
- Agents that share rules: [Field vocabulary](https://github.com/supersemantics/vsl-signals-field/blob/main/VOCABULARY.md)

| Name | What it means | In the Cluster's file or code |
|---|---|---|
| **Cluster** | A higher-order identity formed when Nodes act together. It needs rules that none of them has alone | `Cluster(...)`. It wraps Fields |
| **Constituent** | An agent that belongs to the Cluster | The agents listed under each `[fields.…]`. Patterns such as `"worker-*"` let them come and go |
| **Cluster Pre-Node** | Something the Cluster needs before any agent may act, based on what they all do | A rule checked before the action, such as one total for everyone. With `otherwise = "ask a person"`, the Cluster's people can also satisfy it |
| **Cluster Invariant** | A Constraint on the whole Cluster that can't be bypassed | A rule that refuses, or one about the result |
| **Cluster Inadmissible State** | An outcome that must not occur across the group, even if every agent kept its own rules | What the Cluster's rules prevent. In the example, 100 allowed refunds that add up to $3,000 against a $1,000 limit |
| **Cluster Terminal State** | Every agent on every machine stops | `cluster.stop(...)`, or `wrong_result_holds = "cluster"` |
| **Cluster Governance Authority** | The people who decide for the whole Cluster | `[people]` in the Cluster's file |
| **Cluster Key** | One identity for the whole group, made from its constituents' Identity Keys | Not built yet. See below |
| **Hub** | The program that keeps one memory, ledger and clock for all machines. Signals' own word | `signals-hub` |

**Why a Cluster needs its own rules:** every agent can be within its limits while the group is not. That is what a Cluster Pre-Node is for.

## Where Signals does not fully match yet

- **Cluster Key:** each agent has its own Identity Key, and the ledger records which Cluster it is inside by name. The Cluster has no key of its own.
- **VSL-Core's `Cluster` objects** (`Cluster`, `ClusterPreNode`, `ClusterInadmissibleState`) describe a Cluster. Signals doesn't create them. It checks the Cluster's rules with VSL-Core's `Invariant`, as a Node does.
