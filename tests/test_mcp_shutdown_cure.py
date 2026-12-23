"""Ensure source and wheel agree on the public MCP troubleshooting guide."""

from pathlib import Path

from cyberhuatuo.cure import find_cures
from cyberhuatuo.indexer import parse_case_file

ROOT = Path(__file__).resolve().parents[1]
CASE = Path("cases/mcp/agent-behavior/cancel-scope-task-002.md")


def test_public_mcp_shutdown_guide_is_a_reviewed_candidate():
    assert (ROOT / CASE).read_bytes() == (ROOT / "cyberhuatuo" / CASE).read_bytes()
    case = parse_case_file(ROOT / CASE)
    assert case is not None
    query = "Attempted to exit cancel scope in a different task than it was entered in"
    results = find_cures(query, framework="mcp", cases=[case])
    assert len(results) == 1
    assert results[0].case_id == "mcp-cancel-scope-task-002"
    assert results[0].quality_status == "reviewed"
    assert results[0].source_url.startswith("https://anyio.readthedocs.io/")
    assert not find_cures(query, gold_only=True, cases=[case])
    for other in ("MCP handshake timeout", "This cancel scope is not active", "Task exception was never retrieved"):
        assert not find_cures(other, framework="mcp", cases=[case])
