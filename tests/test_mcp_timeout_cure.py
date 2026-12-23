"""Keep the MCP timeout candidate specific and identical in source and distributions."""

from pathlib import Path

from cyberhuatuo.cure import find_cures
from cyberhuatuo.indexer import parse_case_file

ROOT = Path(__file__).resolve().parents[1]
CASE = Path("cases/mcp/tool-calling/tool-timeout-001.md")


def test_mcp_timeout_routes_public_errors_to_reviewed_guide():
    assert (ROOT / CASE).read_bytes() == (ROOT / "cyberhuatuo" / CASE).read_bytes()
    case = parse_case_file(ROOT / CASE)
    assert case is not None
    for query in (
        "McpError: Timed out while waiting for response to ClientRequest. Waited 60.0 seconds.",
        "Error occurred when calling MCP tool: Timed out while waiting for response to ClientRequest. Waited 30.0 seconds.",
        "Failed to connect MCP servers: {'context7': McpError('Timed out while waiting for response.')}",
    ):
        results = find_cures(query, framework="mcp", cases=[case])
        assert len(results) == 1
        assert results[0].case_id == "mcp-tool-timeout-001"
        assert results[0].quality_status == "reviewed"
        assert "initialize" in results[0].prescription
        assert "幂等" in results[0].safety
        assert not find_cures(query, gold_only=True, cases=[case])


def test_mcp_timeout_does_not_match_generic_or_unrelated_failures():
    case = parse_case_file(ROOT / CASE)
    assert case is not None
    for query in (
        "TimeoutError",
        "Timed out while waiting for response",
        "HTTP client timed out after 30 seconds.",
        "McpError: Tool not found",
        "MCP handshake timeout",
        "Failed to connect MCP servers: connection refused",
        "McpError: Failed to connect MCP servers: connection refused",
        "Request timed out with no response.",
        "Attempted to exit cancel scope in a different task than it was entered in",
    ):
        assert not find_cures(query, cases=[case])
