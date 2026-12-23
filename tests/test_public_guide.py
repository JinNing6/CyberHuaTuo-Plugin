"""Check the public reply boundary independently of local case and query contents."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from cyberhuatuo.cure import cure_result_json, find_cures, format_cure
from cyberhuatuo.indexer import parse_case_file

CASES = Path(__file__).resolve().parents[1] / "cases" / "mcp"
SENTINEL = "private-host.example/internal-task-735"


@pytest.mark.parametrize(
    ("path", "error", "slug", "tip"),
    [
        (
            "tool-calling/tool-timeout-001.md",
            "McpError: Timed out while waiting for response to ClientRequest. Waited 30.0 seconds.",
            "mcp-timeout",
            "暂停重试",
        ),
        (
            "agent-behavior/cancel-scope-task-002.md",
            "Attempted to exit cancel scope in a different task than it was entered in",
            "mcp-shutdown",
            "关闭",
        ),
    ],
)
def test_public_tip_is_independent_of_traceback_and_local_content(path, error, slug, tip):
    case = parse_case_file(CASES / path)
    assert case is not None
    query = f"{SENTINEL} {error}"
    [match] = find_cures(query, cases=[case])
    assert not find_cures(query, cases=[case], gold_only=True)
    edited = replace(match, title=SENTINEL, prescription=SENTINEL, source_url=SENTINEL)
    [result] = json.loads(cure_result_json([edited]))["matches"]
    guide = result["public_guide"]
    assert guide == match.as_dict()["public_guide"]
    assert tip in guide["summary"]
    assert guide["url"] == f"https://jinning6.github.io/CyberHuaTuo/clinic/{slug}/?from=cure#diagnosis"
    text = format_cure(edited)
    assert "REVIEWED CANDIDATE" in text
    assert text.endswith(guide["summary"] + "\n" + guide["url"])
    assert SENTINEL not in json.dumps(guide)

    for other in (
        replace(match, quality_status="draft"),
        replace(match, framework="unrelated"),
        replace(match, case_id="unlisted-case"),
    ):
        assert "public_guide" not in other.as_dict()
        assert guide["url"] not in format_cure(other)
