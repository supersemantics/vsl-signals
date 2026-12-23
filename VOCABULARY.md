# The words we use

Signals follows VSL, the VERBA Specification Language. A rules file is written in plain words so a business can write it. This page gives the VSL name for each part.

The definitions come from [VSL-Core](https://github.com/supersemantics/VSL-Core), which Signals runs on. Each layer of Signals explains its own words:

| Layer | What it governs | Its words |
|---|---|---|
| **Node** | One agent | This page |
| **Field** | Agents that share rules | [Field vocabulary](https://github.com/supersemantics/vsl-signals-field/blob/main/VOCABULARY.md) |
| **Cluster** | Many Fields, on one machine or several | [Cluster vocabulary](https://github.com/supersemantics/vsl-signals-cluster/blob/main/VOCABULARY.md) |

## Rules

| VSL name | What it means | In Signals |
|---|---|---|
| **Constraint** | A limit on what may happen | Any `[[rule]]` |
| **Pre-Node** | Something that must be satisfied before a step may happen | A rule checked before the action. With `otherwise = "ask a person"`, a named person can also satisfy it |
| **Invariant** | A Constraint that can't be bypassed | A rule that refuses, and a rule about the result, such as `happened.amount == request.amount` |
| **Fallback** | What happens when a Pre-Node isn't satisfied | `otherwise`: refuse, or ask a person |
| **Specification** | The rules as a versioned file a machine can read | The rules file. Its fingerprint goes in the ledger whenever it changes |

## What a request becomes

| VSL name | What it means | In Signals |
|---|---|---|
| **Node** | Where behaviour settles into a state. It is an Allowed Node or a Drift Node | One agent, the place where each request settles |
| **Allowed State**, or Allowed Node | An outcome that met everything it had to | `done` |
| **Inadmissible State**, or Drift Node | An outcome that must not occur | `drift`: something other than what was allowed happened |
| **Drift** | A step taken without its Pre-Node, or a result the rules don't allow | Recorded in the ledger, both when a rule stops a request and when a result is wrong |
| **Terminal State** | Nothing more happens automatically | A hold. After too many refusals, a wrong result, or when a person or tool places one |

`unsure`, `failed`, `refused` and `waiting` are Signals' own words. They mean what they say.

## People

| VSL name | What it means | In Signals |
|---|---|---|
| **Governance Authority** | The named role that may approve exceptions and lift a Terminal State | `[people]` |
| **Human-Authorised Transition** | A step that only a named person can allow, on record | `approve`, `decline`, `settle` and `release` |
| **Re-Enablement** | Starting again after a Terminal State, with the root cause and a proposed rule change | `release`, in part. See below |

## Identity and records

| VSL name | What it means | In Signals |
|---|---|---|
| **Identity Key** | Which agent this is, for good | Made once and kept in the `state` folder |
| **Instance** | One run of that agent | New each time it starts |
| **VERBA Ledger** | The chain of records of what was decided and done | `node.ledger`. See [what is written](docs/record-format.md) |

## Kinds of drift

| VSL name | What it means | In Signals |
|---|---|---|
| **Drift Class** | A named way AI can drift. VSL-Core lists 45, such as `DC-E1`, Threshold Assault: probing for the edge of a limit | `prevents = ["DC-E1"]` on a rule |
| **Stabilisation Operator** | A named way to respond to a Drift Class, such as `SO-1`, Boundary Enforcement | A rule that refuses is `SO-1`. If the catalog says `SO-1` makes a Drift Class worse, the rule must ask a person instead |

`prevents` says what a rule is for. It doesn't prove the rule works. VSL-Core explains [all the operators](https://github.com/supersemantics/VSL-Core/blob/main/docs/stabilisation-operators-and-frameworks.md).

## Words that belong to Field

Explained in the [Field vocabulary](https://github.com/supersemantics/vsl-signals-field/blob/main/VOCABULARY.md):

- **Field**: the shared Constraints a group of agents works inside
- **Field Constraint, Pre-Node and Invariant**: rules that count what every agent in the Field does
- **Field Terminal State**: a hold that stops every agent in the Field
- **Field Governance Authority**: the people who decide for the whole Field
- **Handover**: passing a case from one agent to another

## Words that belong to Cluster

Explained in the [Cluster vocabulary](https://github.com/supersemantics/vsl-signals-cluster/blob/main/VOCABULARY.md):

- **Cluster**: agents acting together, with rules none of them has alone
- **Constituent**: an agent that belongs to the Cluster
- **Cluster Key**: one identity for the whole group
- **Cluster Pre-Node and Cluster Invariant**: rules on what the agents do in total
- **Cluster Inadmissible State**: an outcome that must not occur across the group, even if every agent kept its own rules
- **Cluster Terminal State**: a hold that stops every agent on every machine
- **Hub**: the program that keeps one count for all machines

## Where Signals does not fully match yet

- **Pre-Node and Invariant** run as the same VSL-Core object inside, an `Invariant`. The ledger shows which rule decided and whether a person allowed it, but not which of the two it is.
- **Refusing once** does not start a Terminal State. In VSL, breaking an Invariant does. In Signals the business sets how many refusals start a hold.
- **Re-Enablement:** `release` needs a named person and a reason. It doesn't ask for a root cause or a rule change, and it writes a Human-Authorised Transition, not a Re-Enablement entry.
- **Proofing and Binding**, VSL's checks before a new Specification is used, are not here. `signals-check` finds mistakes in a rules file, but nobody has to approve a new one.
- **Gamma**, VSL's measure of whether governance is strong enough, is not calculated here. That is the work of X-VERBA, the assurance layer.
