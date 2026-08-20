# Compatibility Policy

AgentProof MCP follows semantic versioning and supports `agentproof-core >=0.1.0,<0.2.0`. It
supports the bounded MCP v`2026-07-28` tool-discovery and call fields described in the architecture.
MCP tool names preserve the protocol’s case-sensitive spelling; server identifiers come from the
recording envelope because `serverInfo.name` is not a security-safe unique identifier.

| Change | Versioning treatment |
|---|---|
| Add a non-semantic diagnostic or opt-in parser option | Minor release |
| Add a documented MCP message variant with sealed tests | Minor release |
| Change definition-fingerprint fields, call identity, ordering, provenance, or inventory field | Major release |
| Security repair that preserves evidence output where possible | Patch release |

Default behavior will never automatically dereference schemas or operate a network client.
