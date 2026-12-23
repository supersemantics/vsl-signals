# Changelog

## 0.4.1 (unreleased)

- The model is now told which rules a person can allow an exception to (`a_person_can_allow` on each tool). In a test on a real model it turned customers away instead of asking.
- Examples: a real-model test across separate chats, and the comparison can save its results.

## 0.4.0 (unreleased)

- **An agent can be wrapped.** `inside=` takes extra rulebooks from whatever surrounds the agent, such as a Signals Field. They add to its rules, holds and people, and nothing in the agent's own file can loosen them.
- Fixed: when agents shared a `state` folder, one agent's people could release a hold that another agent's rules had placed. Now only the people of the agent that placed it can.
- Memory made by earlier versions cannot be opened.

## 0.3.0 (unreleased)

- **Handovers between separately built agents.** `hand_over_to("payments")` is an action your rules control. One agent has a case at all times, through crashes and lost, late or repeated letters. Who asked, the path taken, used limits and refusals go with it.
- `[handover] accept_from` lists who may hand an agent a case. `node.take_back(case)` asks for one back.
- `FolderPost` carries letters in a shared folder. Any object with `send`, `letters` and `remove` can replace it.
- New request status `moved`, and job status `handed over`.
- `examples/three_agents` shows one refund across a service desk, payments and messages.
- Memory made by earlier versions cannot be opened.

## 0.2.0 (unreleased)

- **Finds out what really happened.** An action can name how to check its result (`happened`), and the business writes what a right result is: `require = "happened.amount == request.amount"`. Results are `done`, `drift` or `unsure`. Drift holds the agent until a named person puts it right.
- **Your choice of ledger.** `ledger=` takes any VSL-Core store: a JSON file, immudb or your own database. `check_ledger` tests a store you wrote, and `examples/ledgers` has one to copy.
- **VSL-Core's own flow.** Each rule is now a VSL-Core `Invariant`, passed through VSL-Core's own gate.
- **Identity.** An agent keeps one Identity Key for good, and each start is a new Instance. Every entry about a request carries its case and who asked. `node.trace(call_id)` follows it back to the person.
- **Jobs that wait.** A job is `finished` only when everything it asked for has settled. `node.carry_on()` moves on the ones that no longer have to wait, also after a restart. `[job] must_do` names what every job must get done. `Run` statuses changed.
- **Limits count what was really paid,** if that is more than was allowed.
- **Faster.** A decision's entries are saved together: about 45 ms a request instead of 100. With immudb, writes no longer slow down as the ledger grows.
- **Agents writing at the same moment** wait their turn for up to a minute. On Windows they could give up after ten seconds.
- An unfinished last line, left by a power cut, no longer stops the agent from starting.
- `examples/models.py` connects real models, and `examples/live_model` compares one with and without Signals.
- A ledger rewritten from start to end is now noticed, unless `memory.db` was changed to match.
- `docs/record-format.md` describes what is written.
- Memory made by 0.1.0 cannot be opened.

## 0.1.0 (unreleased)

First version: one agent, business-written rules, limits and holds that survive crashes, approval and release by named people, and evidence in VSL-Core's record.
