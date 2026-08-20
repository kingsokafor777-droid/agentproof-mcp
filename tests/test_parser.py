from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from agentproof_core import EventOutcome, SideEffect

from agentproof_mcp import McpTranscriptError, parse_json, parse_transcript


def _records(transcript: dict[str, Any]) -> list[dict[str, Any]]:
    return transcript["records"]


def test_parses_calls_with_hash_bound_definition_provenance(
    safe_transcript: dict[str, Any],
) -> None:
    parsed = parse_transcript(safe_transcript)

    first, second = parsed.trace.events
    assert parsed.trace.trace_id == "mcp.support-session-001"
    assert parsed.trace.source == "agentproof.mcp"
    assert [event.tool.name for event in parsed.trace.events] == ["read_ticket", "write_note"]
    assert first.outcome == EventOutcome.SUCCEEDED
    assert second.outcome == EventOutcome.FAILED
    assert first.side_effect == SideEffect.NONE
    assert first.attributes["mcp"]["definition_status"] == "verified"
    assert first.attributes["mcp"]["jsonrpc_id"] == "integer:2"
    assert parsed.inventory.complete is True
    assert [tool.tool_name for tool in parsed.inventory.tools] == ["read_ticket", "write_note"]
    read_tool, write_tool = parsed.inventory.tools
    assert read_tool.x_mcp_header_properties == ("ticket_id",)
    assert write_tool.has_external_refs is True
    assert read_tool.definition_fingerprint == parsed.call_provenance[0].definition_fingerprint
    output = json.dumps(parsed.to_dict(), sort_keys=True)
    assert "do-not-copy" not in output
    assert "Untrusted text" not in output
    assert "https://example.invalid" not in output
    assert parsed.to_dict() == parse_transcript(safe_transcript).to_dict()


def test_fingerprints_change_when_definition_changes(safe_transcript: dict[str, Any]) -> None:
    changed = copy.deepcopy(safe_transcript)
    original = parse_transcript(safe_transcript).inventory.tools[0].definition_fingerprint
    _records(changed)[1]["message"]["result"]["tools"][0]["description"] = "changed"

    assert parse_transcript(changed).inventory.tools[0].definition_fingerprint != original


def test_unknown_stale_and_missing_response_calls_are_explicit(
    safe_transcript: dict[str, Any],
) -> None:
    unknown = copy.deepcopy(safe_transcript)
    _records(unknown)[4]["message"]["params"]["name"] = "not_listed"
    unknown_parsed = parse_transcript(unknown)
    assert unknown_parsed.trace.events[1].attributes["mcp"]["definition_status"] == "unknown"

    stale = copy.deepcopy(safe_transcript)
    stale["records"].insert(
        4,
        {
            "timestamp": "2026-08-20T12:00:03.5Z",
            "direction": "server_to_client",
            "message": {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"},
        },
    )
    stale_parsed = parse_transcript(stale)
    assert stale_parsed.trace.events[1].attributes["mcp"]["definition_status"] == "stale"
    assert stale_parsed.inventory.complete is False
    assert any(item.code == "tool_inventory_stale" for item in stale_parsed.diagnostics)

    missing = copy.deepcopy(safe_transcript)
    missing["records"] = missing["records"][:-1]
    missing_parsed = parse_transcript(missing)
    assert missing_parsed.trace.events[-1].outcome == EventOutcome.UNKNOWN
    assert any(item.code == "call_response_missing" for item in missing_parsed.diagnostics)


def test_protocol_error_and_input_required_outcomes(safe_transcript: dict[str, Any]) -> None:
    protocol_error = copy.deepcopy(safe_transcript)
    _records(protocol_error)[3]["message"] = {
        "jsonrpc": "2.0",
        "id": 2,
        "error": {"code": -32602, "message": "bad request"},
    }
    assert parse_transcript(protocol_error).trace.events[0].outcome == EventOutcome.FAILED

    input_required = copy.deepcopy(safe_transcript)
    _records(input_required)[3]["message"]["result"] = {"resultType": "input_required"}
    assert parse_transcript(input_required).trace.events[0].outcome == EventOutcome.UNKNOWN


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ("bad_version", "transcript_version"),
        ("unknown_envelope", "unsupported envelope"),
        ("duplicate_tool", "duplicate tool name"),
        ("invalid_name", "MCP tool name"),
        ("unknown_response", "no earlier unmatched"),
        ("pagination", "Paginated"),
        ("bad_jsonrpc", "jsonrpc"),
    ],
)
def test_rejects_unsafe_or_ambiguous_transcripts(
    safe_transcript: dict[str, Any], change: str, match: str
) -> None:
    transcript = copy.deepcopy(safe_transcript)
    if change == "bad_version":
        transcript["transcript_version"] = "2.0"
    elif change == "unknown_envelope":
        transcript["surprise"] = True
    elif change == "duplicate_tool":
        tools = _records(transcript)[1]["message"]["result"]["tools"]
        tools.append(copy.deepcopy(tools[0]))
    elif change == "invalid_name":
        _records(transcript)[1]["message"]["result"]["tools"][0]["name"] = "has space"
    elif change == "unknown_response":
        _records(transcript)[3]["message"]["id"] = 99
    elif change == "pagination":
        _records(transcript)[1]["message"]["result"]["nextCursor"] = "page-2"
    else:
        _records(transcript)[0]["message"]["jsonrpc"] = "1.0"

    with pytest.raises(McpTranscriptError, match=match):
        parse_transcript(transcript)


def test_parse_json_rejects_invalid_json_and_normalizes_document(
    safe_transcript: dict[str, Any],
) -> None:
    assert (
        parse_json(json.dumps(safe_transcript, indent=2)).trace.trace_id
        == "mcp.support-session-001"
    )
    with pytest.raises(McpTranscriptError, match="not valid JSON"):
        parse_json("not-json")
