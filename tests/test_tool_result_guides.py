"""Cover message-order errors that overlap heavily with unrelated tool failures."""

from pathlib import Path

import pytest

from cyberhuatuo.cure import find_cures, format_cure
from cyberhuatuo.indexer import scan_cases

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def cases():
    return scan_cases(ROOT / "cases")


@pytest.mark.parametrize(
    ("symptom", "case_id", "stage"),
    [
        (
            "An assistant message with 'tool_calls' must be followed by tool messages responding to each 'tool_call_id'.",
            "openai-sdk-chat-tool-results-004",
            "chat",
        ),
        (
            "400 No tool output found for function call call_local_735",
            "openai-sdk-responses-call-output-005",
            "responses",
        ),
        (
            "messages.2: `tool_use` ids were found without `tool_result` blocks immediately after: toolu_local_735",
            "general-ai-claude-tool-results-006",
            "claude",
        ),
    ],
)
def test_missing_tool_result_selects_the_correct_api(cases, symptom, case_id, stage):
    [match] = find_cures(symptom, cases=cases)
    assert match.case_id == case_id
    assert match.quality_status == "reviewed"
    assert not find_cures(symptom, cases=cases, gold_only=True)
    assert not find_cures(symptom, cases=cases, framework="mcp")
    guide = match.as_dict()["public_guide"]
    assert guide["url"] == f"https://jinning6.github.io/CyberHuaTuo/clinic/tool-results/?from=cure#{stage}"
    assert "local_735" not in str(guide)
    assert guide["url"] in format_cure(match)
    path = next(c["filepath"] for c in cases if c["id"] == case_id)
    assert (ROOT / path).read_bytes() == (ROOT / "cyberhuatuo" / path).read_bytes()


@pytest.mark.parametrize(
    "error",
    [
        "No function call found for function call output with call_id call_x",
        "No tool found for function call",
        "function call tool output is invalid",
        "No tool output found",
        "The tool call returned no output",
        "Missing tool_call_id",
        "unexpected tool_use_id found in tool_result blocks",
        "tool_use and tool_result blocks",
        "No tool call found for function",
        "tool_calls not supported by this model",
    ],
)
def test_incomplete_and_reversed_errors_do_not_recommend_missing_results(cases, error):
    assert all("tool-results/" not in str(m.public_guide()) for m in find_cures(error, cases=cases))


@pytest.mark.parametrize(
    "error",
    [
        "No tool output found for function call.",
        "400 Bad Request: NO TOOL OUTPUT FOUND\nfor function call: call_x",
        "Responses API: No tool output found for function call call_B",
    ],
)
def test_punctuation_and_case_do_not_hide_an_exact_api_error(cases, error):
    [match] = find_cures(error, cases=cases, framework="openai-sdk")
    assert match.case_id == "openai-sdk-responses-call-output-005"


def test_synced_cases_still_work_with_the_previous_token_matcher(cases):
    # Old clients fetch new Markdown but have no required_phrases support.
    case = next(c for c in cases if c["id"] == "openai-sdk-responses-call-output-005")
    metadata = dict(case["metadata"])
    metadata.pop("required_phrases")
    synced = [{**case, "metadata": metadata}]
    assert find_cures("No tool output found for function call call_abc", cases=synced)
    assert not find_cures("No function call found for function call output with call_id call_abc", cases=synced)
    assert not find_cures("No tool found for function call", cases=synced)


def test_public_guide_requires_review_and_expected_framework(cases):
    from dataclasses import replace

    [match] = find_cures("No tool output found for function call call_X", cases=cases)
    assert replace(match, framework="mcp").public_guide() is None
    assert replace(match, quality_status="draft").public_guide() is None
    assert replace(match, case_id="local-only").public_guide() is None
