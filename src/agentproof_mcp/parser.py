"""Deterministic offline parsing of MCP JSON-RPC transcripts into AgentProof evidence."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Final, Literal

from agentproof_core import (
    ActorKind,
    ActorRef,
    EventOutcome,
    SideEffect,
    ToolCall,
    ToolRef,
    WorkflowTrace,
    sha256_hexdigest,
)

_MCP_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_IDENTIFIER_RE: Final[re.Pattern[str]] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ALLOWED_ENVELOPE_KEYS: Final[frozenset[str]] = frozenset(
    {"transcript_version", "transcript_id", "server_id", "actor", "records"}
)


class McpTranscriptError(ValueError):
    """Raised when an untrusted transcript cannot produce sound provenance evidence."""


@dataclass(frozen=True)
class TranscriptDiagnostic:
    """A non-fatal, deterministic interpretation fact about a recorded transcript."""

    code: str
    record_sequence: int
    message: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize a diagnostic without source payload content."""

        return {
            "code": self.code,
            "record_sequence": self.record_sequence,
            "message": self.message,
        }


@dataclass(frozen=True)
class ToolDefinitionProvenance:
    """Privacy-minimized, hash-bound identity of one discovered MCP tool definition."""

    server_id: str
    tool_name: str
    definition_fingerprint: str
    input_schema_fingerprint: str
    output_schema_fingerprint: str | None
    discovery_record_sequence: int
    has_external_refs: bool
    x_mcp_header_properties: tuple[str, ...]

    @property
    def tool_id(self) -> str:
        """Return a server-qualified stable tool reference."""

        return f"{self.server_id}:{self.tool_name}"

    def to_dict(self) -> dict[str, Any]:
        """Serialize declaration facts without descriptions or raw schemas."""

        return {
            "tool_id": self.tool_id,
            "server_id": self.server_id,
            "tool_name": self.tool_name,
            "definition_fingerprint": self.definition_fingerprint,
            "input_schema_fingerprint": self.input_schema_fingerprint,
            "output_schema_fingerprint": self.output_schema_fingerprint,
            "discovery_record_sequence": self.discovery_record_sequence,
            "has_external_refs": self.has_external_refs,
            "x_mcp_header_properties": list(self.x_mcp_header_properties),
        }


@dataclass(frozen=True)
class CapabilityInventory:
    """Deterministic tool-interface snapshot omitting raw schemas and descriptions."""

    server_id: str
    complete: bool
    tools: tuple[ToolDefinitionProvenance, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize an ordered inventory suitable for local or CI evidence."""

        return {
            "server_id": self.server_id,
            "complete": self.complete,
            "tools": [tool.to_dict() for tool in self.tools],
        }


@dataclass(frozen=True)
class ParsedTranscript:
    """Core workflow evidence plus capability inventory and call provenance."""

    trace: WorkflowTrace
    inventory: CapabilityInventory
    call_provenance: tuple[ToolDefinitionProvenance | None, ...]
    diagnostics: tuple[TranscriptDiagnostic, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize normalized evidence without retaining raw transcript content."""

        return {
            "trace": self.trace.model_dump(mode="json", exclude_none=True),
            "inventory": self.inventory.to_dict(),
            "call_provenance": [
                provenance.to_dict() if provenance is not None else None
                for provenance in self.call_provenance
            ],
            "diagnostics": [diagnostic.to_dict() for diagnostic in self.diagnostics],
        }


@dataclass
class _PendingRequest:
    kind: Literal["list", "call", "ignored"]
    call: _ObservedCall | None = None


@dataclass
class _ObservedCall:
    record_sequence: int
    timestamp: datetime
    rpc_id: str
    tool_name: str
    provenance: ToolDefinitionProvenance | None
    definition_status: Literal["verified", "unknown", "stale", "partial"]
    outcome: EventOutcome = EventOutcome.UNKNOWN


def parse_json(text: str) -> ParsedTranscript:
    """Decode one UTF-8 JSON transcript envelope without network or transport behavior."""

    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as error:
        raise McpTranscriptError(f"Transcript is not valid JSON: {error.msg}") from error
    return parse_transcript(_mapping(decoded, "transcript"))


def parse_transcript(payload: Mapping[str, Any]) -> ParsedTranscript:
    """Parse a strict AgentProof recording envelope into Core trace and MCP provenance evidence."""

    unknown_keys = set(payload) - _ALLOWED_ENVELOPE_KEYS
    if unknown_keys:
        raise McpTranscriptError(
            f"Transcript contains unsupported envelope fields: {sorted(unknown_keys)}"
        )
    if payload.get("transcript_version") != "1.0":
        raise McpTranscriptError("transcript_version must be the literal string '1.0'.")
    transcript_id = _identifier(payload.get("transcript_id"), "transcript_id", maximum=124)
    server_id = _identifier(payload.get("server_id"), "server_id")
    actor = _actor(payload.get("actor"))
    records = _list(payload.get("records"), "records")
    if not records:
        raise McpTranscriptError("records must contain at least one transcript record.")

    active_definitions: dict[str, ToolDefinitionProvenance] = {}
    inventory_complete = False
    inventory_stale = False
    pending: dict[str, _PendingRequest] = {}
    calls: list[_ObservedCall] = []
    diagnostics: list[TranscriptDiagnostic] = []

    for record_sequence, raw_record in enumerate(records, start=1):
        record = _mapping(raw_record, f"records[{record_sequence}]")
        _require_exact_keys(
            record, {"timestamp", "direction", "message"}, f"records[{record_sequence}]"
        )
        timestamp = _timestamp(record.get("timestamp"), f"records[{record_sequence}].timestamp")
        direction = record.get("direction")
        if direction not in {"client_to_server", "server_to_client"}:
            raise McpTranscriptError(
                f"records[{record_sequence}].direction must be client_to_server "
                "or server_to_client."
            )
        message = _mapping(record.get("message"), f"records[{record_sequence}].message")
        _validate_jsonrpc(message, f"records[{record_sequence}].message")

        if direction == "client_to_server":
            _handle_client_message(
                message,
                record_sequence,
                timestamp,
                active_definitions,
                inventory_stale,
                pending,
                calls,
                diagnostics,
            )
        else:
            list_complete = _handle_server_message(
                message,
                record_sequence,
                server_id,
                pending,
                active_definitions,
                diagnostics,
            )
            if list_complete is not None:
                inventory_complete = list_complete
                inventory_stale = False
            if message.get("method") == "notifications/tools/list_changed":
                inventory_stale = True
                diagnostics.append(
                    TranscriptDiagnostic(
                        code="tool_inventory_stale",
                        record_sequence=record_sequence,
                        message=(
                            "A tools/list change notification invalidated the active discovery "
                            "snapshot."
                        ),
                    )
                )

    for rpc_id, request in pending.items():
        if request.kind == "call" and request.call is not None:
            diagnostics.append(
                TranscriptDiagnostic(
                    code="call_response_missing",
                    record_sequence=request.call.record_sequence,
                    message=(
                        f"No recorded server response exists for tools/call JSON-RPC ID {rpc_id}."
                    ),
                )
            )
        elif request.kind == "list":
            diagnostics.append(
                TranscriptDiagnostic(
                    code="tool_list_response_missing",
                    record_sequence=0,
                    message=(
                        f"No recorded server response exists for tools/list JSON-RPC ID {rpc_id}."
                    ),
                )
            )

    if not calls:
        raise McpTranscriptError("Transcript contains no client_to_server tools/call request.")
    events = tuple(
        _to_event(call, actor, server_id, position) for position, call in enumerate(calls, start=1)
    )
    trace = WorkflowTrace(
        trace_id=f"mcp.{transcript_id}",
        source="agentproof.mcp",
        recorded_at=events[0].timestamp,
        events=events,
        metadata={
            "mcp": {
                "transcript_version": "1.0",
                "transcript_id": transcript_id,
                "server_id": server_id,
                "call_count": len(calls),
                "inventory_complete": inventory_complete and not inventory_stale,
            }
        },
    )
    inventory = CapabilityInventory(
        server_id=server_id,
        complete=inventory_complete and not inventory_stale,
        tools=tuple(active_definitions[name] for name in sorted(active_definitions)),
    )
    return ParsedTranscript(
        trace=trace,
        inventory=inventory,
        call_provenance=tuple(call.provenance for call in calls),
        diagnostics=tuple(diagnostics),
    )


def _handle_client_message(
    message: Mapping[str, Any],
    record_sequence: int,
    timestamp: datetime,
    active_definitions: Mapping[str, ToolDefinitionProvenance],
    inventory_stale: bool,
    pending: dict[str, _PendingRequest],
    calls: list[_ObservedCall],
    diagnostics: list[TranscriptDiagnostic],
) -> None:
    if "method" not in message:
        raise McpTranscriptError(
            f"records[{record_sequence}] client message must contain a method."
        )
    method = message["method"]
    if not isinstance(method, str) or not method:
        raise McpTranscriptError(
            f"records[{record_sequence}].message.method must be a non-empty string."
        )
    if "id" not in message:
        diagnostics.append(
            TranscriptDiagnostic(
                code="client_notification_ignored",
                record_sequence=record_sequence,
                message=(
                    "A client notification was ignored because it does not create tool provenance."
                ),
            )
        )
        return
    rpc_id = _rpc_id(message["id"], f"records[{record_sequence}].message.id")
    if rpc_id in pending:
        raise McpTranscriptError(f"Duplicate in-flight JSON-RPC request ID {rpc_id!r}.")
    if method == "tools/list":
        _optional_mapping(message.get("params"), f"records[{record_sequence}].message.params")
        pending[rpc_id] = _PendingRequest(kind="list")
        return
    if method != "tools/call":
        diagnostics.append(
            TranscriptDiagnostic(
                code="unsupported_client_request_ignored",
                record_sequence=record_sequence,
                message=f"Client request method {method!r} was ignored for tool-call evidence.",
            )
        )
        pending[rpc_id] = _PendingRequest(kind="ignored")
        return
    params = _mapping(message.get("params"), f"records[{record_sequence}].message.params")
    tool_name = _tool_name(params.get("name"), f"records[{record_sequence}].message.params.name")
    provenance = active_definitions.get(tool_name)
    if inventory_stale:
        status: Literal["verified", "unknown", "stale", "partial"] = "stale"
    elif provenance is None:
        status = "unknown"
    else:
        status = "verified"
    call = _ObservedCall(
        record_sequence=record_sequence,
        timestamp=timestamp,
        rpc_id=rpc_id,
        tool_name=tool_name,
        provenance=provenance,
        definition_status=status,
    )
    calls.append(call)
    pending[rpc_id] = _PendingRequest(kind="call", call=call)


def _handle_server_message(
    message: Mapping[str, Any],
    record_sequence: int,
    server_id: str,
    pending: dict[str, _PendingRequest],
    active_definitions: dict[str, ToolDefinitionProvenance],
    diagnostics: list[TranscriptDiagnostic],
) -> bool | None:
    if "method" in message:
        if "id" in message:
            raise McpTranscriptError(
                f"records[{record_sequence}] notification must not include an id."
            )
        return None
    if "id" not in message:
        raise McpTranscriptError(f"records[{record_sequence}] server response must include an id.")
    rpc_id = _rpc_id(message["id"], f"records[{record_sequence}].message.id")
    request = pending.pop(rpc_id, None)
    if request is None:
        raise McpTranscriptError(f"Server response ID {rpc_id!r} has no earlier unmatched request.")
    if request.kind == "call":
        if request.call is None:
            raise McpTranscriptError("Internal call-correlation invariant failed.")
        request.call.outcome = _call_outcome(message, record_sequence)
        return None
    if request.kind == "ignored":
        return None
    if "error" in message:
        diagnostics.append(
            TranscriptDiagnostic(
                code="tool_list_protocol_error",
                record_sequence=record_sequence,
                message="tools/list returned a JSON-RPC error; no discovery snapshot was accepted.",
            )
        )
        return False
    result = _mapping(message.get("result"), f"records[{record_sequence}].message.result")
    result_type = result.get("resultType", "complete")
    if result_type != "complete":
        raise McpTranscriptError("tools/list resultType must be complete when present.")
    tools = _list(result.get("tools"), f"records[{record_sequence}].message.result.tools")
    definitions = _definitions_from_tools(tools, server_id, record_sequence)
    active_definitions.clear()
    active_definitions.update(definitions)
    next_cursor = result.get("nextCursor")
    if next_cursor is not None and (not isinstance(next_cursor, str) or not next_cursor):
        raise McpTranscriptError("tools/list nextCursor must be a non-empty string when present.")
    if next_cursor is not None:
        raise McpTranscriptError(
            "Paginated tools/list responses are unsupported in AgentProof MCP v0.1."
        )
    return next_cursor is None


def _call_outcome(message: Mapping[str, Any], record_sequence: int) -> EventOutcome:
    if "error" in message:
        _mapping(message["error"], f"records[{record_sequence}].message.error")
        return EventOutcome.FAILED
    result = _mapping(message.get("result"), f"records[{record_sequence}].message.result")
    result_type = result.get("resultType", "complete")
    if result_type not in {"complete", "input_required"}:
        raise McpTranscriptError(
            "tools/call resultType must be complete or input_required when present."
        )
    if result_type == "input_required":
        return EventOutcome.UNKNOWN
    is_error = result.get("isError", False)
    if not isinstance(is_error, bool):
        raise McpTranscriptError("tools/call result.isError must be a boolean when present.")
    return EventOutcome.FAILED if is_error else EventOutcome.SUCCEEDED


def _definitions_from_tools(
    tools: list[Any], server_id: str, record_sequence: int
) -> dict[str, ToolDefinitionProvenance]:
    definitions: dict[str, ToolDefinitionProvenance] = {}
    for index, raw_tool in enumerate(tools):
        tool = _mapping(raw_tool, f"tools[{index}]")
        name = _tool_name(tool.get("name"), f"tools[{index}].name")
        if name in definitions:
            raise McpTranscriptError(f"tools/list contains duplicate tool name {name!r}.")
        input_schema = _mapping(tool.get("inputSchema"), f"tools[{index}].inputSchema")
        output_schema_value = tool.get("outputSchema")
        output_schema = (
            None
            if output_schema_value is None
            else _mapping(output_schema_value, f"tools[{index}].outputSchema")
        )
        _assert_finite_json(input_schema, f"tools[{index}].inputSchema")
        if output_schema is not None:
            _assert_finite_json(output_schema, f"tools[{index}].outputSchema")
        fingerprint_payload = {
            key: tool[key]
            for key in (
                "name",
                "title",
                "description",
                "inputSchema",
                "outputSchema",
                "annotations",
            )
            if key in tool
        }
        _assert_finite_json(fingerprint_payload, f"tools[{index}]")
        definitions[name] = ToolDefinitionProvenance(
            server_id=server_id,
            tool_name=name,
            definition_fingerprint=sha256_hexdigest(fingerprint_payload),
            input_schema_fingerprint=sha256_hexdigest(input_schema),
            output_schema_fingerprint=(
                None if output_schema is None else sha256_hexdigest(output_schema)
            ),
            discovery_record_sequence=record_sequence,
            has_external_refs=_has_external_ref(input_schema)
            or (output_schema is not None and _has_external_ref(output_schema)),
            x_mcp_header_properties=_header_properties(input_schema),
        )
    return definitions


def _to_event(call: _ObservedCall, actor: ActorRef, server_id: str, sequence: int) -> ToolCall:
    provenance: dict[str, Any] = {
        "jsonrpc_id": call.rpc_id,
        "definition_status": call.definition_status,
        "record_sequence": call.record_sequence,
    }
    if call.provenance is not None:
        provenance["definition_fingerprint"] = call.provenance.definition_fingerprint
        provenance["discovery_record_sequence"] = call.provenance.discovery_record_sequence
    return ToolCall(
        event_id=f"mcp.call.{sequence}",
        sequence=sequence,
        timestamp=call.timestamp,
        actor=actor,
        tool=ToolRef(server_id=server_id, name=call.tool_name),
        outcome=call.outcome,
        side_effect=SideEffect.NONE,
        attributes={"mcp": provenance},
    )


def _mapping(value: Any, path: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise McpTranscriptError(f"{path} must be a JSON object.")
    return value


def _optional_mapping(value: Any, path: str) -> Mapping[str, Any]:
    if value is None:
        return {}
    return _mapping(value, path)


def _list(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise McpTranscriptError(f"{path} must be a JSON array.")
    return value


def _identifier(value: Any, field_name: str, maximum: int = 128) -> str:
    if not isinstance(value, str) or len(value) > maximum or not _IDENTIFIER_RE.fullmatch(value):
        raise McpTranscriptError(f"{field_name} must be a stable non-secret identifier.")
    return value


def _tool_name(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _MCP_NAME_RE.fullmatch(value):
        raise McpTranscriptError(
            f"{path} must be an MCP tool name of 1-128 ASCII identifier characters."
        )
    return value


def _actor(value: Any) -> ActorRef:
    actor = _mapping(value, "actor")
    _require_exact_keys(actor, {"actor_id", "kind"}, "actor", optional={"display_name"})
    actor_id = _identifier(actor.get("actor_id"), "actor.actor_id")
    kind_value = actor.get("kind")
    if not isinstance(kind_value, str):
        raise McpTranscriptError("actor.kind must be a supported ActorKind string.")
    try:
        kind = ActorKind(kind_value)
    except ValueError as error:
        raise McpTranscriptError("actor.kind must be a supported ActorKind string.") from error
    display_name = actor.get("display_name")
    if display_name is not None and not isinstance(display_name, str):
        raise McpTranscriptError("actor.display_name must be a string when present.")
    return ActorRef(actor_id=actor_id, kind=kind, display_name=display_name)


def _timestamp(value: Any, path: str) -> datetime:
    if not isinstance(value, str):
        raise McpTranscriptError(f"{path} must be an ISO-8601 timestamp string.")
    try:
        if value.endswith("Z"):
            try:
                parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(
                    tzinfo=timezone.utc
                )
            except ValueError:
                parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        else:
            parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise McpTranscriptError(f"{path} must be an ISO-8601 timestamp string.") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise McpTranscriptError(f"{path} must include an explicit UTC offset.")
    return parsed.astimezone(timezone.utc)


def _validate_jsonrpc(message: Mapping[str, Any], path: str) -> None:
    if message.get("jsonrpc") != "2.0":
        raise McpTranscriptError(f"{path}.jsonrpc must be the literal string '2.0'.")
    message_kind_count = sum(key in message for key in ("method", "result", "error"))
    if message_kind_count != 1:
        raise McpTranscriptError(f"{path} must contain exactly one of method, result, or error.")


def _rpc_id(value: Any, path: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise McpTranscriptError(f"{path} must be a non-null JSON-RPC string or integer ID.")
    if isinstance(value, str):
        return f"string:{value}"
    return f"integer:{value}"


def _require_exact_keys(
    value: Mapping[str, Any], required: set[str], path: str, optional: set[str] | None = None
) -> None:
    allowed = required | (optional or set())
    missing = required - set(value)
    unknown = set(value) - allowed
    if missing or unknown:
        raise McpTranscriptError(
            f"{path} must contain required keys {sorted(required)} and no unsupported keys; "
            f"missing={sorted(missing)}, unsupported={sorted(unknown)}."
        )


def _assert_finite_json(value: Any, path: str) -> None:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise McpTranscriptError(f"{path} must contain finite JSON-compatible values.") from error


def _has_external_ref(value: Any) -> bool:
    if isinstance(value, Mapping):
        reference = value.get("$ref")
        if isinstance(reference, str) and not reference.startswith("#"):
            return True
        return any(_has_external_ref(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_external_ref(item) for item in value)
    return False


def _header_properties(input_schema: Mapping[str, Any]) -> tuple[str, ...]:
    properties = input_schema.get("properties", {})
    if not isinstance(properties, Mapping):
        return ()
    headers = [
        name
        for name, property_schema in properties.items()
        if isinstance(name, str)
        and isinstance(property_schema, Mapping)
        and "x-mcp-header" in property_schema
    ]
    return tuple(sorted(headers))
