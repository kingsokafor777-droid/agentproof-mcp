# AgentProof MCP

> **Offline MCP transcript parsing, tool-definition provenance, and capability inventory for AgentProof.**

AgentProof MCP turns sealed Model Context Protocol JSON-RPC recordings into deterministic
`agentproof-core` workflow traces and privacy-minimized tool-definition evidence. It correlates
`tools/list` discovery with `tools/call` requests, records definition fingerprints, and produces a
static capability inventory without starting a server, attaching a client, opening a transport,
fetching schemas, or invoking a tool.

## What it accepts

The parser consumes an AgentProof recording envelope around MCP’s JSON-RPC 2.0 messages. Its v0.1
scope supports non-paginated `tools/list`, `tools/call`, JSON-RPC result/error responses, and
`notifications/tools/list_changed`. The complete envelope and mapping contract appear in
[the architecture specification](docs/architecture.md).

| Evidence source | Normalized result | Privacy behavior |
|---|---|---|
| `tools/list` response | Hash-bound capability inventory | Tool descriptions and schemas are hashed, never copied. |
| `tools/call` request | Ordered Core `ToolCall` | Arguments are never copied. |
| Call result/error | Core outcome | Content, structured content, errors, and `_meta` values are never copied. |
| List-change notification | Stale-inventory diagnostic | No call is silently treated as freshly verified. |

## Install

For local development against the released Core v0.1 line:

```bash
python -m pip install -e "../agentproof-core"
python -m pip install -e ".[dev]"
```

## Quickstart

```bash
agentproof-mcp parse fixtures/safe-support.transcript.json > parsed.json
```

The command outputs one Core-valid trace, a deterministic capability inventory, call-to-definition
provenance, and diagnostics. It never emits the raw transcript payload.

## Security boundary

> MCP tool descriptions and annotations are untrusted declarations, not authorization facts.

AgentProof MCP fingerprints tool declarations for later comparison but never infers side effects,
consent, approval, permissions, or data classification from them. It does not resolve `$ref` values,
fetch icons, capture arguments/results, or process credentials. Review the [mapping and privacy
policy](docs/mapping.md), [compatibility policy](docs/compatibility.md), and
[threat model](docs/threat-model.md) before integrating it into a CI security workflow.

## Repository boundaries

| This repository owns | This repository does not own |
|---|---|
| Offline JSON-RPC transcript parsing | An MCP transport, client, server, or proxy |
| Tool declaration fingerprinting and capability inventory | Schema dereferencing, validation, or network retrieval |
| Call-to-discovery provenance and Core normalization | Policy evaluation, replay, tool invocation, or consent enforcement |
| A local/CI CLI and sealed fixtures | Hosted evidence storage, credentials, or live production data |

## Development

```bash
ruff check .
ruff format --check .
mypy
pytest
python -m build
twine check dist/*
```

The validation suite is deterministic, offline, and uses only synthetic fixtures.

## License

Licensed under the [Apache License 2.0](LICENSE).
