# Mapping and Privacy Policy

## Retained evidence

| Source field | Retained form |
|---|---|
| Envelope transcript/server/actor identity | Core trace context and server-qualified tool identity. |
| `tools/list` definition fields | SHA-256 fingerprint and structural capability facts only. |
| Tool schema `$ref` | Boolean external-reference indicator; no URI is fetched or emitted. |
| Tool schema `x-mcp-header` properties | Sorted property names only; no header value, schema text, or argument is retained. |
| `tools/call` JSON-RPC ID and source position | Core event provenance. |
| Call result/error form | `succeeded`, `failed`, `unknown`, or a diagnostic. |

## Explicit exclusions

The normalized output excludes raw tool descriptions, annotations, input/output schemas, icons,
arguments, result content, structured content, errors, `_meta`, trace context, client/server-info,
transport headers, authorization values, and resource bytes. `$ref` values are never dereferenced.

Tool annotations are fingerprinted but are not translated into permissions, consent, data labels,
approval state, or side-effect severity. MCP itself requires clients to treat annotations as
untrusted unless they come from a trusted server.
