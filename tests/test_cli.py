from __future__ import annotations

import json
from pathlib import Path

from agentproof_mcp.cli import main


def test_parse_command_emits_privacy_minimized_evidence(capsys, tmp_path: Path) -> None:
    source = Path(__file__).parents[1] / "fixtures" / "safe-support.transcript.json"
    path = tmp_path / "transcript.json"
    path.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

    assert main(["parse", str(path)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["trace"]["source"] == "agentproof.mcp"
    assert len(output["inventory"]["tools"]) == 2


def test_parse_command_reports_invalid_input(capsys, tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("not-json", encoding="utf-8")

    assert main(["parse", str(path)]) == 2
    assert "INVALID:" in capsys.readouterr().err
