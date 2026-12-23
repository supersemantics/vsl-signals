# The words a Field uses

Signals follows VSL, the VERBA Specification Language. This page covers the words that belong to a **Field**. The others are explained where they belong:

- Rules, outcomes, people, identity and drift: [Node vocabulary](https://github.com/supersemantics/vsl-signals-node/blob/main/VOCABULARY.md)
- Many Fields together: [Cluster vocabulary](https://github.com/supersemantics/vsl-signals-cluster/blob/main/VOCABULARY.md)

| Name | What it means | In the Field's file or code |
|---|---|---|
| **Field** | The shared Constraints a group of agents works inside. It wraps Nodes | `Field(...)`, and the agents listed under `[agents]` |
| **Field Constraint** | A limit on what the agents do together | A `[[rule]]` in the Field's file |
| **Field Pre-Node** | Something the Field needs before any of its agents may act | A rule checked before the action. With `otherwise = "ask a person"`, the Field's people can also satisfy it |
| **Field Invariant** | A Field Constraint that can't be bypassed | A rule that refuses, or one about the result |
| **Field Terminal State** | Every agent in the Field stops | `field.hold(...)`, or `wrong_result_holds = "field"` |
| **Field Governance Authority** | The people who decide for the whole Field | `[people]` in the Field's file |
| **Handover** | Passing a case from one agent to another. One agent has it at all times | `hands_to`, and `outside` for an agent beyond the Field |
| **What a case needs** | What must be done before a case is finished, whichever agent does it | `[job]` with `must_do` |

**A Field only adds.** An agent keeps its own Pre-Nodes, Invariants and Governance Authority. The Field's are checked as well, and nothing in an agent's file can loosen them.

In VSL, a Constraint can be understood as a field that behaviour moves in. That is where the name comes from. VSL-Core has no `Field` object: Signals builds a Field from VSL-Core's Invariants, Terminal States and ledger.
