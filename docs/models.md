# AI models: declared, capped and approved

An agent that uses an AI model **does not start** until its rules file says:

1. which models it may use, and why
2. when each one is used
3. how often a failed call may be tried again, and for which failures
4. the most calls it may make

and **a person has approved exactly that file**. There is no default for any of it.

If your agent already calls a model, for example in LangGraph, you don't need this page. Send each action through `node.ask()`, which works without a model.

## In the rules file

```toml
# What the model is told about its job.
about = "You handle refunds for an online shop. Be brief."

[[model]]
id = "MAIN"
provider = "claude"
name = "<model name>"
reason = "Good enough for short refund chats, at a low price"
use_when = "normally"
retry = {most_tries = 3, only_if = ["too busy", "service down", "timed out"], wait = "2 seconds"}

[[model]]
id = "BIG"
provider = "openai"
name = "<model name>"
reason = "Large refunds need more careful reading"
use_when = "job.amount > 500"
retry = {most_tries = 1}

[[model]]
id = "SPARE"
provider = "local"
name = "<model name>"
url = "http://localhost:11434/v1"
reason = "Keeps the desk open when the main service is down"
use_when = "MAIN failed"
retry = {most_tries = 1}

[ai_calls]
calls_per_job = 20
calls_per_day = 2000
tokens_per_day = 3000000
```

### Which model

| `provider` | What it is | Also needs |
|---|---|---|
| `"claude"` | Anthropic's own service | The key in `ANTHROPIC_API_KEY` |
| `"openai"` | OpenAI's own service | The key in `OPENAI_API_KEY` |
| `"local"` | A model on this machine, with an OpenAI-style address | `url` |
| `"another service"` | Any other service with an OpenAI-style address | `url`, and `key_from`: the name of the environment variable that holds the key, or `"none"` |
| `"claude code"` | Claude Code's own sign-in. Handy for trying things out | Claude Code installed |
| `"my own"` | A function you write | `model=` in the code |

- **Never write a key in the file.** `key_from` is only the name of an environment variable. If something in the rules looks like a key, even in a comment, the agent doesn't start and the rules can't be approved. It knows the common kinds, not every one.
- Signals sends a key only to the service it belongs to. It never writes it to the rules, the approval, the ledger or its memory. If your own model function fails, its error goes to your program's log as it is, so don't put keys in error messages.
- Signals asks for tools the way each service does. If a model can't use tools, add `tools = "as text"`.
- Claude has been tried live. The OpenAI-style connections have only been tested against a pretend service so far, so try yours with pretend actions first.
- `reason` is recorded in the ledger. Signals can't tell a good reason from a bad one. That is what the approver is for.
- Everything in the conversation is sent to the service, so choose one you may send that to.

### When it is used

- `"normally"`: exactly one model has this.
- About the job: `"job.amount > 500"`. Your code gives the detail: `node.run(goal, caller=..., job={"amount": 700})`. Take it from your own system, never from the model. The first model in the file that fits is used.
- `"MAIN failed"`: when `MAIN` has used up its tries, or failed in a way that isn't tried again. The job then stays with this model.

The AI never picks its own model. If the service says a different model answered, the answer isn't used.

If a case is handed to an agent with its own memory, the job's details don't go with it. That agent should not choose by them.

### Trying again

- `most_tries` counts the first one. `1` means never try again. The most is 10.
- `only_if` lists the failures that are tried again: `"too busy"`, `"service down"`, `"timed out"`. A wrong key, a bad request, an answer that is cut short, or a model that declines is never tried again.
- `wait` is the time before the second try. It doubles each time, up to a minute.
- If the agent crashes during a call, that call has used up a try.
- If a model declines, no other model is asked instead.

This is only for AI calls. Whether an *action* may be repeated is `safe_to_retry`.

### The cap

`calls_per_job` is required. **Every try counts, whatever came of it.** All models share the cap. `calls_per_day` and `tokens_per_day` cover the last 24 hours.

- Tokens are what the service reports. If a model doesn't report them, a token cap stops the agent, so use `calls_per_day` there.
- Tokens are only known after a call, so the last call can go past the token cap.

A [Field](field.md) or a [Cluster](cluster.md) can add one cap for all its agents, and say which models they may use:

```toml
[ai_calls]
calls_per_day = 5000
allowed_models = ["<model name>"]
```

## When no model can be asked

The job becomes `stopped`, and `run.why` says why.

- If it was a daily cap, `node.carry_on()` goes on once there is room.
- Otherwise someone looks at it, then calls `node.try_again(run_id)`. The tries start afresh. The cap does not.
- At `calls_per_job`, the job is `out of steps`.

`node.ai_calls(run_id)` lists every call: which model, what became of it, and the tokens. The ledger has the same, without any wording.

## A person approves

```
signals-approve rules.toml agent.py
```

It checks the rules, shows the whole file and what it means in words, and shows what changed since the last approval. The person then types their name, their role and a short code. The approval is kept in `rules.approval.toml` beside the rules: who wrote them, who reviewed them, who approved them, when, and a hash of the rules. It goes in the ledger when the agent starts. Keep the file with your code. If that is public, so are the names and roles in it, and the rules.

**Change anything in the rules, and the agent does not start until a person approves them again.** Comments and layout don't count.

An AI may write and review the rules. **Only a person approves them:**

```
signals-approve written rules.toml --by "Sam Lee" --assistant "<coding tool and its model>"
signals-approve reviewed rules.toml --by "<name>" --kind ai --found "<what it found>"
```

- The approver may be the author. The record then says so.
- A Field or Cluster has its own rules, so it needs its own approval: `signals-approve field_rules.toml`.
- If your rules are not in a file, give the approval as `Node(..., approval=...)`, `Agent(..., approval=...)`, `Field(..., approval=...)` or `cluster.add(..., approval=...)`.
- An agent without a model starts without an approval.

### The history

The ledger shows every set of rules the agent has run with, and who approved each. Entries are only ever added.

- New rules point to the ones they **replace**.
- Old rules that come back also point to the last time they were used.
- If the rules of an agent that has run before were changed without approval, even by one word or one decimal, it does not start, and **that is recorded too**, with the time and the hash of the changed rules.

The ledger keeps the hash of the rules, not their wording. It proves that something changed, not which word. Keep the files in version control to see that. Rules with a mistake in them, which can't be read as rules at all, also stop the agent, but are not recorded.

**What this does not prove:**

- It doesn't prove who typed the name. Anyone who can change these files could write an approval by hand. [Signed approvals](signing.md) stop that. Without them, keep the files where a second person must review changes, such as a protected branch.
- It covers the rules, not your code. An approver should know what `agent.py` does too.
- Which AI helped write the rules is what the author says.

## A model function of your own

```python
from vsl_signals import Ask, ModelFailed, Reply, Say

def my_model(messages, tools):
    try:
        answer = call_your_service(messages, tools)
    except YourServiceIsBusy:
        raise ModelFailed("too busy")               # a name the retry rule can use
    return Reply(Ask("refund", answer.args), tokens_in=answer.sent, tokens_out=answer.written, answered_by=answer.model)

Node(..., model=my_model)                           # or {"MAIN": my_model, "SPARE": other}
```

Returning only an `Ask` or a `Say` works too, but then tokens and the model's name aren't known. **Turn off any retries inside it.** Signals can't see or count them.
