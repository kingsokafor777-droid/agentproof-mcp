# Security Policy

## Reporting a vulnerability

Report potential vulnerabilities through the repository’s private security-advisory channel. Never
include real MCP transcripts, credentials, authorization values, tool arguments, tool results,
personal data, production URLs, or live destructive-action details in a public report.

## Fixture policy

Fixtures must be synthetic, sealed, reviewable, and deterministic. Tool definitions and transcript
records are untrusted input. Hashing a definition provides change detection; it does not make the
definition safe or attest the truthfulness of a recorded call.
