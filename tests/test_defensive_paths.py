from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any

import pytest
from agentproof_core import ActorKind, ActorRef, EventOutcome

import agentproof_mcp.parser as parser
from agentproof_mcp import McpTranscriptError, TranscriptDiagnostic, parse_transcript


def _records(transcript: dict[str, Any]) -> list[dict[str, Any]]:
    return transcript["records"]


def _append_call(
    transcript: dict[str, Any], rpc_id: str | int, tool_name: str = "read_ticket"
) -> None:
    transcript["records"].append(
        {
            "timestamp": "2026-08-20T12:01:00Z",
            "direction": "client_to_server",
            "message": {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "method": "tools/call",
                "params": {"name": tool_name},
            },
        }
    )


def test_diagnostic_and_inventory_serialization(safe_transcript: dict[str, Any]) -> None:
    diagnostic = TranscriptDiagnostic(code="example", record_sequence=3, message="message")
    parsed = parse_transcript(safe_transcript)

    assert diagnostic.to_dict() == {"code": "example", "record_sequence": 3, "message": "message"}
    assert parsed.inventory.to_dict()["tools"][0]["tool_id"] == "support-mcp:read_ticket"
    assert parsed.call_provenance[0] is not None


@pytest.mark.parametrize(
    ("value", "expected"),
    [(1, "integer:1"), ("1", "string:1")],
)
def test_json_rpc_ids_preserve_type(value: str | int, expected: str) -> None:
    assert parser._rpc_id(value, "id") == expected


def test_numeric_and_string_request_ids_do_not_collide(safe_transcript: dict[str, Any]) -> None:
    transcript = copy.deepcopy(safe_transcript)
    _append_call(transcript, "2")
    transcript["records"].append(
        {
            "timestamp": "2026-08-20T12:01:01Z",
            "direction": "server_to_client",
            "message": {"jsonrpc": "2.0", "id": "2", "result": {"isError": False}},
        }
    )

    parsed = parse_transcript(transcript)
    assert parsed.trace.events[-1].attributes["mcp"]["jsonrpc_id"] == "string:2"


def test_ignored_client_requests_and_notifications_are_correlated(
    safe_transcript: dict[str, Any],
) -> None:
    transcript = copy.deepcopy(safe_transcript)
    transcript["records"].insert(
        2,
        {
            "timestamp": "2026-08-20T12:00:01.5Z",
            "direction": "client_to_server",
            "message": {"jsonrpc": "2.0", "id": 77, "method": "resources/list", "params": {}},
        },
    )
    transcript["records"].insert(
        3,
        {
            "timestamp": "2026-08-20T12:00:01.6Z",
            "direction": "server_to_client",
            "message": {"jsonrpc": "2.0", "id": 77, "result": {}},
        },
    )
    transcript["records"].insert(
        4,
        {
            "timestamp": "2026-08-20T12:00:01.7Z",
            "direction": "client_to_server",
            "message": {"jsonrpc": "2.0", "method": "notifications/progress"},
        },
    )

    parsed = parse_transcript(transcript)
    codes = {item.code for item in parsed.diagnostics}
    assert {"unsupported_client_request_ignored", "client_notification_ignored"} <= codes


def test_tool_list_protocol_error_and_missing_response_are_explicit(
    safe_transcript: dict[str, Any],
) -> None:
    transcript = copy.deepcopy(safe_transcript)
    _records(transcript)[1]["message"] = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": -32603, "message": "failure"},
    }
    parsed = parse_transcript(transcript)
    assert parsed.trace.events[0].attributes["mcp"]["definition_status"] == "unknown"
    assert any(item.code == "tool_list_protocol_error" for item in parsed.diagnostics)

    missing = copy.deepcopy(safe_transcript)
    missing["records"].pop(1)
    parsed = parse_transcript(missing)
    assert any(item.code == "tool_list_response_missing" for item in parsed.diagnostics)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ("empty_records", "at least one"),
        ("bad_actor", "actor.kind"),
        ("bad_timestamp", "ISO-8601"),
        ("naive_timestamp", "explicit UTC offset"),
        ("bad_direction", "direction"),
        ("record_unknown", "unsupported keys"),
        ("client_no_method", "contain a method"),
        ("client_empty_method", "non-empty string"),
        ("duplicate_inflight", "Duplicate in-flight"),
        ("notification_with_id", "must not include an id"),
        ("response_missing_id", "must include an id"),
        ("bad_list_result_type", "resultType"),
        ("bad_call_result_type", "resultType"),
        ("bad_is_error", "isError"),
        ("bad_rpc_id", "JSON-RPC string or integer"),
    ],
)
def test_rejects_malformed_transcript_correlation_cases(
    safe_transcript: dict[str, Any], change: str, match: str
) -> None:
    transcript = copy.deepcopy(safe_transcript)
    records = _records(transcript)
    if change == "empty_records":
        transcript["records"] = []
    elif change == "bad_actor":
        transcript["actor"]["kind"] = "other"
    elif change == "bad_timestamp":
        records[0]["timestamp"] = 1
    elif change == "naive_timestamp":
        records[0]["timestamp"] = "2026-08-20T12:00:00"
    elif change == "bad_direction":
        records[0]["direction"] = "inbound"
    elif change == "record_unknown":
        records[0]["extra"] = True
    elif change == "client_no_method":
        records[0]["message"] = {"jsonrpc": "2.0", "id": 1, "result": {}}
    elif change == "client_empty_method":
        records[0]["message"]["method"] = ""
    elif change == "duplicate_inflight":
        records.insert(1, copy.deepcopy(records[0]))
    elif change == "notification_with_id":
        records[1]["message"] = {"jsonrpc": "2.0", "id": 9, "method": "notice"}
    elif change == "response_missing_id":
        records[1]["message"].pop("id")
    elif change == "bad_list_result_type":
        records[1]["message"]["result"]["resultType"] = "input_required"
    elif change == "bad_call_result_type":
        records[3]["message"]["result"]["resultType"] = "surprise"
    elif change == "bad_is_error":
        records[3]["message"]["result"]["isError"] = "false"
    else:
        records[0]["message"]["id"] = None

    with pytest.raises(McpTranscriptError, match=match):
        parse_transcript(transcript)


def test_private_helpers_cover_schema_and_timestamp_boundaries() -> None:
    assert parser._optional_mapping(None, "optional") == {}
    assert parser._has_external_ref({"$ref": "#/$defs/local"}) is False
    assert parser._has_external_ref([{"$ref": "https://example.invalid/schema"}]) is True
    assert parser._header_properties({"properties": []}) == ()
    assert parser._header_properties({"properties": {"a": {"type": "string"}}}) == ()
    assert parser._timestamp("2026-08-20T12:00:00Z", "timestamp") == datetime(
        2026, 8, 20, 12, 0, tzinfo=timezone.utc
    )


@pytest.mark.parametrize(
    ("function", "value", "match"),
    [
        (parser._mapping, [], "JSON object"),
        (parser._optional_mapping, [], "JSON object"),
        (parser._list, {}, "JSON array"),
        (parser._identifier, "bad space", "stable non-secret"),
        (parser._identifier, "x" * 129, "stable non-secret"),
        (parser._tool_name, "bad space", "MCP tool name"),
        (parser._timestamp, "not-a-date", "ISO-8601"),
        (parser._rpc_id, True, "JSON-RPC string or integer"),
    ],
)
def test_private_helpers_fail_closed(function: Any, value: Any, match: str) -> None:
    with pytest.raises(McpTranscriptError, match=match):
        function(value, "field")


def test_definition_helpers_reject_nonfinite_and_invalid_output_schema() -> None:
    with pytest.raises(McpTranscriptError, match="finite JSON"):
        parser._definitions_from_tools(
            [{"name": "tool", "inputSchema": {"multipleOf": float("nan")}}], "server", 1
        )
    with pytest.raises(McpTranscriptError, match="outputSchema"):
        parser._definitions_from_tools(
            [{"name": "tool", "inputSchema": {}, "outputSchema": []}], "server", 1
        )


def test_to_event_exposes_no_definition_fields_when_unknown() -> None:
    call = parser._ObservedCall(
        record_sequence=1,
        timestamp=datetime(2026, 8, 20, tzinfo=timezone.utc),
        rpc_id="integer:1",
        tool_name="unknown",
        provenance=None,
        definition_status="unknown",
        outcome=EventOutcome.UNKNOWN,
    )
    event = parser._to_event(
        call,
        ActorRef(actor_id="agent.test", kind=ActorKind.AGENT),
        "test-server",
        1,
    )
    assert "definition_fingerprint" not in event.attributes["mcp"]
