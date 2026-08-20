# AgentProof MCP Architecture

## Purpose

`agentproof-mcp` is the offline evidence boundary for captured Model Context Protocol (MCP)
tool-discovery and tool-call transcripts. It correlates JSON-RPC `tools/list` discovery responses
with later `tools/call` requests, produces a deterministic tool-definition inventory, and normalizes
the call sequence to `agentproof-core` workflow events.

MCP uses JSON-RPC 2.0 messages; tool discovery is performed through `tools/list`, and invocation
through `tools/call`.[1] This package consumes recordings of those messages. It does not start an
MCP server, connect a client, open a transport, fetch schemas, invoke a tool, or make an
authorization decision.

## Supported transcript envelope

Version `0.1` accepts one decoded JSON object with this **AgentProof recording envelope**. The
envelope is intentionally separate from MCP wire messages so a caller, recorder, or later SDK can
provide stable capture context without inventing protocol fields.

```json
{
  "transcript_version": "1.0",
  "transcript_id": "support-session-001",
  "server_id": "support-mcp",
  "actor": {"actor_id": "agent.support", "kind": "agent"},
  "records": [
    {
      "timestamp": "2026-08-20T12:00:00Z",
      "direction": "client_to_server",
      "message": {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    }
  ]
}
```

Every record is ordered by its array position and timestamp is normalized to UTC. `direction` is
required because the JSON-RPC message shape alone cannot establish which party emitted a request or
result. The parser accepts only `client_to_server` and `server_to_client`, rejects duplicate
in-flight request IDs, and correlates a response only to an earlier unmatched request ID.

## Discovery, provenance, and inventory

`tools/list` result messages create a discovery snapshot. Every accepted tool definition has a
unique protocol-preserving `name`, an object `inputSchema`, an optional object `outputSchema`, and
an immutable `definition_fingerprint`. The fingerprint is the SHA-256 digest of canonical JSON over
only the wire-definition fields that affect a tool’s declared interface:

| Included in fingerprint | Explicitly excluded |
|---|---|
| `name`, `title`, `description`, `inputSchema`, `outputSchema`, `annotations` | icons, `_meta`, result content, request arguments, raw record timestamps, transport headers |

Tool descriptions and annotations are **untrusted** metadata. The package fingerprints them for
provenance but does not derive side effects, permissions, data labels, user approval, or a safety
score from them. The MCP specification likewise requires clients to treat tool annotations as
untrusted unless sourced from a trusted server.[2]

`CapabilityInventory` is a deterministic snapshot ordered by exact MCP tool name. It retains only
auditable, non-executing declaration facts: qualified tool ID, fingerprint, input/output schema
presence, input-schema digest, output-schema digest, external `$ref` locations as strings, and the
names of statically declared `x-mcp-header` properties. It never dereferences a `$ref`, fetches an
icon, transmits a token, or captures descriptions / schemas verbatim in output. Network `$ref`
resolution is explicitly disabled because MCP clients must not automatically dereference network
references by default.[3]

## Call normalization

For each client-to-server `tools/call` request, the parser creates one Core `ToolCall` in transcript
order. Calls are grouped into one `WorkflowTrace` per transcript. A Core tool has the recorder’s
stable `server_id` and the exact MCP tool name. The event carries compact provenance only:

| Source | Core representation | Rule |
|---|---|---|
| Envelope `transcript_id` | `WorkflowTrace.trace_id` | `mcp.<transcript_id>`; never a credential. |
| Envelope actor | `ToolCall.actor` | Required recorder-supplied stable identity; never inferred from `clientInfo`. |
| Call JSON-RPC ID | event provenance | Preserved as a string-safe canonical ID; arguments are excluded. |
| Tool definition snapshot | event provenance | Fingerprint, discovery record sequence, and verification state. |
| JSON-RPC result / error | `ToolCall.outcome` | `isError: false` → succeeded; protocol error or `isError: true` → failed; no response → unknown. |
| `notifications/tools/list_changed` | diagnostic | Marks the prior discovery inventory stale; no call is silently treated as freshly verified. |

Calls absent from the latest known discovery snapshot remain in the trace but receive
`definition_status: "unknown"`; later policy can detect that condition. Calls after a list-changed
notification receive `definition_status: "stale"` until a later successful discovery snapshot.

## Security and privacy rules

> A transcript is observation evidence, not proof of authorization, consent, identity, or actual
> side-effect execution.

The package does not copy tool arguments, tool result content, `structuredContent`, `_meta` values,
trace context, errors, descriptions, annotations, icons, schemas, server/client metadata, tokens,
or transport headers into Core traces. It records only hashes and curated structural facts. This
aligns with MCP’s requirement to obtain consent for tools and treat tool metadata with caution; an
offline transcript cannot verify whether that consent occurred.[4]

The parser fails closed for malformed JSON-RPC, invalid IDs, missing transcript context, duplicate
tool names in a discovery result, malformed schemas, invalid tool names, invalid timestamps, and
response IDs that cannot be correlated. It emits non-fatal diagnostics only where an evidence fact
is safely representable: missing call response, unrecognized notification, stale inventory, and an
unknown discovered tool at call time.

## Public API

| Symbol | Responsibility |
|---|---|
| `parse_transcript` | Converts one sealed transcript envelope into Core trace events, definition provenance, and inventory. |
| `parse_json` | Parses a UTF-8 JSON document before invoking `parse_transcript`. |
| `ParsedTranscript` | Immutable result containing the Core trace, `CapabilityInventory`, provenance records, and diagnostics. |
| `ToolDefinitionProvenance` | Hash-bound declaration identity and discovery location for a called or inventoried tool. |
| `CapabilityInventory` | Deterministic, privacy-minimized static interface snapshot. |
| `McpTranscriptError` | Fail-closed format, correlation, and provenance exception. |

The local CLI provides `agentproof-mcp parse <path>` and writes a canonical JSON envelope to
standard output. It is designed for sealed fixtures and CI evidence, never transport operation.

## Compatibility policy

The first minor line supports `agentproof-core >=0.1.0,<0.2.0` and MCP protocol version
`2026-07-28` fields needed for `tools/list`, `tools/call`, JSON-RPC result/error correlation, and
`notifications/tools/list_changed`. Older compatible tool result forms that omit `resultType` are
treated as `complete`, per the MCP specification.[3]

Changing a definition-fingerprint field, verifier state, capability inventory field, record-order
rule, or Core-event identifier is a major release. Supporting an additional MCP message variant or
adding a non-semantic diagnostic is a minor release. No future adapter may add automatic network
fetch, schema dereferencing, or live tool execution to the default path.

## Release acceptance criteria

1. A sealed discovery/call transcript yields a deterministic Core-valid workflow trace, inventory,
   definition fingerprint, and provenance association.
2. A changed discovery snapshot produces a new fingerprint; a call’s provenance binds to the
   snapshot available at the call record rather than a later snapshot.
3. Tool arguments, tool results, descriptions, annotations, schemas, headers, and `_meta` values
   do not appear in the normalized Core trace or capability inventory as raw content.
4. Stale, unknown, failed, and unanswered calls are explicitly represented without fabricating
   approval, capability, data-label, or side-effect semantics.
5. Invalid envelope fields, request/response correlation errors, duplicate names, malformed schema
   objects, invalid tool names, and non-finite canonical values fail closed.
6. Strict linting, formatting, typing, deterministic offline tests, at least 95% branch coverage,
   source/wheel construction, metadata validation, and immutable-pinned CI pass without credentials,
   network I/O, an MCP client/server, or live tool execution.

## References

[1]: https://modelcontextprotocol.io/specification/2026-07-28/basic "MCP base protocol"
[2]: https://modelcontextprotocol.io/specification/2026-07-28/server/tools "MCP tools specification"
[3]: https://modelcontextprotocol.io/specification/2026-07-28/basic "MCP JSON Schema usage and result compatibility"
[4]: https://modelcontextprotocol.io/specification/2026-07-28 "MCP security and trust & safety"
