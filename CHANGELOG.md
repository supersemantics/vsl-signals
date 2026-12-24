# Changelog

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
