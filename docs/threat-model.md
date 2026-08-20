# Threat Model

## Assets and boundaries

The asset is deterministic workflow evidence tied to exactly the discovery snapshot that existed
when a recorded tool call occurred. The inbound transcript is untrusted. The parser neither proves
the truthfulness of a recording nor grants a tool any authority.

| Threat | Control |
|---|---|
| Prompt, token, argument, or result leakage | Allowlist output; raw message values are excluded from normalized evidence. |
| Tool-definition drift after discovery | Canonical SHA-256 definition fingerprints and record-sequence provenance. |
| Unknown or stale tool call presented as verified | Explicit `unknown` / `stale` definition status plus diagnostics. |
| JSON-RPC response confusion | Strict request-ID correlation and duplicate in-flight ID rejection. |
| SSRF through tool schemas or icons | No network implementation; `$ref` is never dereferenced and icons are ignored. |
| Untrusted annotations becoming policy facts | Fingerprint only; no side-effect, approval, permission, or label inference. |

## Non-goals

This package does not run an MCP server/client, obtain consent, validate authorization, evaluate
schemas, authenticate a recorder, replay a call, execute a tool, or make an incident decision.
