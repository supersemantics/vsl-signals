# Signals Cluster

Shared budgets, one agent per case, and one stop button for many agents, on one machine or several.

A Cluster wraps [Signals Fields](field.md), and a Field wraps [Signals Nodes](node.md). Each layer adds rules to the ones inside it. **Nothing inside can loosen them.**

It was tested as separate programs on one PC, not yet on separate machines.

## Why

100 agents in 4 separate programs each give one $30 refund at the same moment. The shop's limit is $1,000 a day. From a [copy of the repo](../README.md#try-it):

```
python examples/swarm/swarm.py
```

| | Paid | Waiting for a person |
|---|---|---|
| Every program alone | $3,000 | 0 |
| As a Cluster | $990 | 67 |

## The Cluster's file

```toml
business = "Online shop"

[fields.refunds-north]              # who may join. Agents can come and go while it runs
agents = ["north-*"]
[fields.refunds-south]
agents = ["south-*"]

[actions.refund]                    # what the rules below are about
args = {amount = "whole number"}
happened = ["amount"]

[[rule]]
id = "SHOP-01"
action = "refund"
say = "The whole shop refunds at most $1,000 a day"
add_up = "request.amount"
for_each = "everyone"
within = "1 day"
never_more_than = 1000
otherwise = "ask a person"

[hold]
after_refusals = 5
within = "1 day"
applies_to = "caller.id"            # or "cluster"
wrong_result_holds = "cluster"      # a wrong result anywhere stops everyone

[people]
approve = ["Head of finance"]
release = ["Head of finance"]
```

Rules are written as in a Node. `[job]`, `outside` and `[ai_calls]` work as in a Field. If any agent uses an AI model, a person must approve the Cluster's file too: `signals-approve cluster_rules.toml`. The hub passes the approval on to each machine. An agent with a risky action that isn't listed can't join, because its limits could be passed under another name.

## In VSL terms

Every agent is a **Constituent** of the Cluster. The Cluster's rules are **Cluster Pre-Nodes** and **Cluster Invariants**: they look at what all agents do in total. What they prevent is a **Cluster Inadmissible State**, where every agent kept its own rules and the group still broke the limit. `cluster.stop` is a **Terminal State** for everyone. [VOCABULARY.md](../VOCABULARY.md) explains every term for Node, Field and Cluster, and says where Signals doesn't fully match VSL yet.

## On one machine

```python
from vsl_signals import Agent, Cluster

cluster = Cluster("shop", rules="cluster_rules.toml", state="state", who_is=who_is)
north = cluster.add("refunds-north", rules="north_rules.toml", agents=[Agent(...), Agent(...)])
north.run("Refund A1 $30", caller={"id": "ana"})
```

## On several machines

One machine runs the hub. It keeps the Cluster's memory, ledger, letters and rules:

```
signals-hub key                     # make a key, and put it in SIGNALS_HUB_KEY on every machine
signals-hub run cluster_rules.toml --name shop --state state --host 0.0.0.0 --cert hub.pem --cert-key hub.key
```

Every other machine joins it, and gets the rules from it:

```python
cluster = Cluster.at("hub.example.com:7600", key=key, ca="hub.pem", who_is=who_is)
```

- **If the hub can't be reached, nothing happens.** Agents get `HubGone`; they never carry on with limits they can't see. When it is back, call `cluster.resume()`.
- **New rules:** restart the hub with the new file. Machines still on the old rules get `RulesChanged` until they are restarted.
- **Time:** every machine uses the hub's clock, so "1 day" means the same everywhere.
- **Moving work:** a Field's cases stay at the hub. Start the Field on another machine and it carries on.

## Every day

```python
cluster.carry_on()                          # now and then, on every machine
cluster.waiting()                           # what needs a person, from the agents running here
cluster.approve(call_id, proof)
cluster.case("case-1")                      # who has it, on any machine, and what was done
cluster.agents()                            # everyone who joined, and their open jobs
cluster.stop("Something is odd", by="monitoring")       # every agent on every machine
cluster.release("cluster:shop", proof, why="Checked")
```

| | Agent's people | Field's people | Cluster's people |
|---|---|---|---|
| Approve what an agent's rules ask | Yes | Yes | Yes |
| Approve what a Field's rules ask | No | Yes | Yes |
| Approve what the Cluster's rules ask | No | No | Yes |
| Release a stop of the whole Cluster | No | No | Yes |

## What it does not do

- **There is one hub.** While it is down, every agent waits. Back up its `state` folder.
- **Changes take turns.** Every decision in the Cluster goes through the hub one at a time. On our test PC, 100 decisions took a few seconds.
- **Whoever has the key can change the memory**, so it is worth as much as the `state` folder. There is one key for all machines, and it can't be limited to one Field yet.
- **Give agents different names.** Don't run the same agent on two machines at once: `resume()` on one could take the other's work for a crash.
- **Rules are not signed yet**, and neither are ledger entries or letters. Use it between machines you run yourself.
- A shared limit covers one action. It can't add refunds and vouchers together yet.
