"""Small offline CLI for parsing MCP transcripts into AgentProof evidence."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

from agentproof_mcp.parser import McpTranscriptError, parse_json


def _parse(args: argparse.Namespace) -> int:
    path = Path(args.path)
    try:
        parsed = parse_json(path.read_text(encoding="utf-8"))
    except (OSError, McpTranscriptError) as error:
        print(f"INVALID: {error}", file=sys.stderr)
        return 2
    print(json.dumps(parsed.to_dict(), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create the local-only command-line parser."""

    parser = argparse.ArgumentParser(prog="agentproof-mcp")
    subparsers = parser.add_subparsers(dest="command", required=True)
    parse_parser = subparsers.add_parser(
        "parse", help="Parse a sealed MCP JSON-RPC transcript into AgentProof evidence."
    )
    parse_parser.add_argument(
        "path", help="Path to a recorded AgentProof MCP transcript JSON file."
    )
    parse_parser.set_defaults(handler=_parse)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process-style status code."""

    args = build_parser().parse_args(argv)
    handler = cast(Callable[[argparse.Namespace], int], args.handler)
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
