# Contributing to AgentProof MCP

Contributions must preserve the offline evidence boundary: no MCP transport, client, server,
credential, live tool call, automatic schema fetch, raw prompt/result capture, or security decision
based on untrusted tool descriptions or annotations.

Any mapping or fingerprint change requires a sealed fixture, deterministic test, documentation
update, and compatibility classification. Run every local validation command from the README before
opening a pull request.
