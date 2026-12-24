# Signed approvals

A person must approve an agent's rules before it may use an AI model ([AI models](models.md)). Without signing, anyone who can change the files could type someone else's name. **With signing, an approval counts only if someone on your list signed it.**

Signing is optional. It is made to last: by default each approval has two signatures, today's method (Ed25519) and a quantum-safe one (ML-DSA-65), and both must be right.

```
pip install vsl-signals[signed]
```

## Set it up once

**1. Each approver makes a key,** on their own computer:

```
signals-approve key --name "Kim Lee" --role "Head of Support"
```

It asks for a password, which locks the key, and nothing shows as you type. The key stays in `.vsl-signals/keys` in their home folder. It then prints a few lines, with nothing secret in them.

**2. Someone else keeps the list.** Put those lines in a file:

```toml
needs = ["Ed25519", "ML-DSA-65"]        # every approval must have all of these
author_may_approve = false              # may the person who wrote the rules approve them?

[[person]]
name = "Kim Lee"
role = "Head of Support"
public_keys = ["MCowBQYDK2VwAyEA...", "MIIHsjALBglghkgBZQMEAxIDggehA..."]
```

**3. Name the list on every machine that runs an agent,** and on the approvers' own:

```
SIGNALS_APPROVERS=/etc/signals/approvers.toml
```

**This setting is what turns signing on.** From then on, an unsigned approval does not count on that machine, for a Node, a Field or a Cluster. If the list is missing or has a mistake in it, no agent with a model starts.

Keep the list where the people and AI tools that write the rules can't change it. Whoever can change it decides who may approve.

## Approve

As before: `signals-approve rules.toml agent.py`. It now also asks for the password. The signatures are kept in `rules.approval.toml`, and go in the ledger with the approval.

What is signed: the hash of the rules, who approved them, their role, when, who wrote them, the AI assistant they named, and the hash of every review. Change any of it, and the signatures no longer fit.

## Use AWS, Google or something else

Fill in `signing.toml`, beside the rules or in `.vsl-signals` in your home folder. No code changes.

```toml
[[signature]]
provider = "aws"
method   = "Ed25519"
key      = "alias/kim-today"

[[signature]]
provider = "aws"
method   = "ML-DSA-65"
key      = "alias/kim-quantum-safe"
```

| `provider` | `key` is | Install |
|---|---|---|
| `"built in"` | A name you choose | `vsl-signals[signed]` |
| `"aws"` | The key's ID, ARN or alias in AWS KMS | `vsl-signals[aws]` |
| `"google"` | The full name of the key version in Cloud KMS: `projects/.../cryptoKeyVersions/1` | `vsl-signals[google]` |
| `"my own"` | Whatever your function needs | `vsl-signals[signed]` |

You can mix them. AWS and Google use the sign-in already on the computer. The file only names keys: **never put a secret in it.**

Then show what goes in the list: `signals-approve key --name "Kim Lee" --role "Head of Support" --signing signing.toml`

**Your own,** for any other service:

```toml
[[signature]]
provider = "my own"
method   = "ML-DSA-65"
key      = "approvals"
function = "our_signer.py:sign"
```

```python
def sign(data: bytes, method: str, key: str) -> bytes:
    return your_service.sign(key, data)
```

Sign `data` as it is, not a hash of it. ML-DSA is the plain kind, with no context. For ECDSA-P256, use SHA-256 and return the DER form. Put the public key in the list yourself, as PEM or as the same text on one line.

**A plug-in only signs. Signals does the checking,** with the public keys in the list. A signer that is broken, or lies, can't approve anything, and an agent starts without asking any outside service.

## Which methods

`"Ed25519"`, `"ECDSA-P256"`, `"ML-DSA-44"`, `"ML-DSA-65"` and `"ML-DSA-87"`. The built-in signer makes all but ECDSA.

- NIST plans to deprecate Ed25519 and ECDSA after 2030 and disallow them after 2035 ([IR 8547](https://csrc.nist.gov/pubs/ir/8547/final)). ML-DSA is one of its replacements ([FIPS 204](https://csrc.nist.gov/pubs/fips/204/final)).
- Two kinds together means someone must break both to forge an approval.
- To move to another method, add the new public keys to the list, change `needs`, and approve the rules again. An older approval without the new method stops counting.

This is designed around those standards. It is not a certified product.

## For other tools

`signals-approve envelope rules.toml` prints the signed approval as an [in-toto](https://in-toto.io) statement in a [DSSE](https://github.com/secure-systems-lab/dsse) envelope. `keyid` is the SHA-256 of the public key.

## What this does not prove

- **That the person read the rules,** or that nobody else had their key and password.
- **With AWS or Google, that a person was there.** Any program on a computer that is signed in, including an AI tool, could ask for a signature. Give approvers a separate sign-in that asks for a second check each time. The built-in signer needs the password every time.
- **When it was signed.** The time comes from the approver's computer.
- **That these are the newest rules.** Older rules with their own signed approval still count. The ledger shows that they came back, and when they were last used ([the history](models.md#the-history)). To stop them, take the key off the list, and sign the current rules with a new one.
- **Who wrote the rules.** That is what the author says, so `author_may_approve = false` stops mistakes, not lies.
- **Anything about your code,** or about a machine someone else controls: whoever can change `SIGNALS_APPROVERS` or the program can turn this off.
- An agent without a model starts without any approval, signed or not.

AWS and Google have been tested with their real client libraries but **not yet against the live services**. Try yours before you rely on it, and tell us if something is wrong.
