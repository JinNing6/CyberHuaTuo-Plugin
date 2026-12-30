"""Test the read-only Safety Daily client with deterministic public records."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from cyberhuatuo import safety_briefing as reader

NOW = datetime(2026, 12, 28, 10, tzinfo=timezone.utc)


def example():
    def notice(code, hours, kind):
        return {
            "id": "GHSA-aaaa-bbbb-" + code,
            "kind": kind,
            "severity": "medium",
            "published_at": (NOW - timedelta(hours=hours + 8)).isoformat(),
            "updated_at": (NOW - timedelta(hours=hours)).isoformat(),
            "fixes": [{"package": "mcp", "first_patched": ["1.2.3", None]}],
            "raw": "omitted",
        }

    return {
        "schema_version": 1, "day": "2026-12-28", "status": "ok", "generated_at": NOW.isoformat(),
        "window_start": (NOW - timedelta(days=1)).isoformat(), "lookback_days": 30,
        "url": reader.BASE + "2026-12-28/", "source": reader.SOURCE, "packages": ["mcp"],
        "counts": {"new": 1, "updated": 1, "older": 1},
        "advisories": [notice("1111", 1, "new"), notice("2222", 20, "updated"), notice("3333", 25, "older")],
        "practice": {"title": "Check", "step": "Review scope", "verify": "Retest", "source": "pip",
                     "href": "https://pip.pypa.io/en/stable/topics/secure-installs/"},
    }


def test_default_scope_retains_citations_and_counts():
    issue = example()
    result = reader.parse_briefing(issue, NOW)
    assert [v["kind"] for v in result["advisories"]] == ["new", "updated"]
    assert result["counts"] == issue["counts"] and result["url"] == issue["url"]
    assert result["advisories"][0]["url"] == "https://github.com/advisories/GHSA-aaaa-bbbb-1111"
    assert "omitted" not in str(result)
    assert len(reader.parse_briefing(issue, NOW, True)["advisories"]) == 3


def test_stale_or_unavailable_is_never_empty_success():
    data = example()
    stale = reader.parse_briefing(data, NOW + timedelta(hours=37))
    assert stale["status"] == "stale" and stale["counts"] is None
    last = reader.BASE + "2026-12-27/"
    data.update(status="unavailable", counts=None, advisories=None, previous_complete_url=last)
    failed = reader.parse_briefing(data, NOW)
    assert failed["previous_complete_url"] == last
    assert failed["status"] == "unavailable" and failed["advisories"] is None


@pytest.mark.parametrize("field,bad", [("url", "https://example.org/"), ("counts", {}), ("schema_version", 2),
                                      ("window_start", NOW.isoformat()), ("advisories", [])])
def test_invalid_editions_are_rejected(field, bad):
    with pytest.raises(ValueError):
        reader.parse_briefing({**example(), field: bad}, NOW)


@pytest.mark.asyncio
@pytest.mark.parametrize("response,expected", [
    (httpx.Response(302, headers={"Location": "https://example.org/"}), "unreachable"),
    (httpx.Response(200, json={"schema_version": 0}), "invalid"),
    (httpx.Response(200, content=b"{" * (reader.MAX_BYTES + 1)), "invalid"),
])
async def test_tool_limits_fetch_and_never_follows_redirect(monkeypatch, response, expected):
    from cyberhuatuo.mcp_server import safety_daily

    seen = []

    def handle(request):
        seen.append(str(request.url))
        assert "authorization" not in request.headers and not request.content
        return response

    cls = httpx.AsyncClient
    monkeypatch.setattr(reader.httpx, "AsyncClient", lambda **kwargs: cls(transport=httpx.MockTransport(handle), **kwargs))
    result = await safety_daily()
    assert seen == [reader.BASE + "latest.json"]
    assert result["status"] == expected and result["counts"] is None


def extended():
    data = example()
    data["releases"] = {
        "checked": ["mcp"], "missing": [], "new_24h": 1, "total_7d": 2,
        "versions": [
            {"package": "mcp", "version": version, "published_at": (NOW - timedelta(hours=age)).isoformat(),
             "requires_python": ">=3.11", "previous_version": previous, "previous_requires_python": ">=3.10",
             "requirement_changed": True, "url": "https://example.org/ignored"}
            for version, previous, age in [("1.9.1", "1.9.0", 4), ("1.8.0", "1.7.0", 24)]
        ],
    }
    repo = "langchain-ai/langchain"
    data["ecosystem"] = {
        "tracked": 10, "covered": 1,
        "projects": [{"repo": repo, "opened": 2, "closed": 3, "previous_opened": 2, "change": 0}],
        "snapshots": [
            {"day": (NOW.date() - timedelta(days=d)).isoformat(), "opened": 2, "closed": 3,
             "closed_per_100": 150.0, "url": "https://example.org/ignored"} for d in range(7, -1, -1)
        ],
        "sample": {"size": 2, "per_repo_limit": 50, "covered": 1,
                   "topics": [{"key": "timeout", "count": 1, "repositories": 1, "check": "ignored text",
                               "guide": "https://example.org/ignored", "examples": [{"repo": repo, "number": 5}]}]},
    }
    return data


def test_release_and_support_data_have_separate_windows_and_canonical_links():
    data = extended()
    current = reader.parse_briefing(data, NOW)
    assert current["counts"] == data["counts"] and current["ecosystem"]["status"] == "ok"
    assert current["releases"]["status"] == "ok" and len(current["releases"]["versions"]) == 1
    assert current["releases"]["versions"][0]["url"] == "https://pypi.org/project/mcp/1.9.1/"
    assert len(reader.parse_briefing(data, NOW, True)["releases"]["versions"]) == 2
    topic = current["ecosystem"]["sample"]["topics"][0]
    assert topic["examples"] == ["https://github.com/langchain-ai/langchain/issues/5"]
    assert topic["guide"].endswith("/clinic/mcp-timeout/") and "ignored" not in str(current)
    assert "ecosystem" not in reader.parse_briefing(data, NOW + timedelta(hours=37))
    assert "releases" not in reader.parse_briefing(example(), NOW)


def test_partial_and_missing_coverage_are_distinct_from_zero():
    data = extended()
    data["packages"].append("openai")
    data["releases"]["missing"] = ["openai"]
    assert reader.parse_briefing(data, NOW)["releases"]["status"] == "partial"
    data["releases"].update(checked=[], missing=data["packages"], versions=None, new_24h=None, total_7d=None)
    result = reader.parse_briefing(data, NOW)
    assert result["releases"]["status"] == "unavailable" and result["releases"]["new_24h"] is None
    assert result["status"] == "ok"
    data["ecosystem"]["snapshots"][0].update(opened=None, closed=None, closed_per_100=None)
    data["ecosystem"]["projects"][0].update(previous_opened=None, change=None)
    assert reader.parse_briefing(data, NOW)["ecosystem"]["snapshots"][0]["opened"] is None


@pytest.mark.parametrize("bad", [
    {"version": "1.9.1rc1"}, {"package": "other"}, {"requires_python": "link to site"},
    {"previous_version": "1.8.9"}, {"requirement_changed": False}, {"published_at": NOW.date().isoformat()},
])
def test_invalid_releases_do_not_suppress_valid_sections(bad):
    data = extended()
    data["releases"]["versions"][0].update(bad)
    result = reader.parse_briefing(data, NOW)
    assert result["releases"] == {"status": "invalid"}
    assert result["ecosystem"]["status"] == "ok" and result["counts"] == data["counts"]


@pytest.mark.parametrize("field", ["inconsistent_total", "invalid_repo", "mismatched_day", "inflated_sample", "bad_topic"])
def test_invalid_support_data_is_never_a_security_notice(field):
    data = extended()
    week = data["ecosystem"]
    if field == "inconsistent_total":
        week["projects"][0]["opened"] = 3
    if field == "invalid_repo":
        week["projects"][0]["repo"] = "example/out-of-scope"
    if field == "mismatched_day":
        week["snapshots"][2]["day"] = "2026-12-01"
    if field == "inflated_sample":
        week["sample"]["topics"][0]["count"] = 3
    if field == "bad_topic":
        week["sample"]["topics"][0]["key"] = "unknown"
    result = reader.parse_briefing(data, NOW)
    assert result["ecosystem"] == {"status": "invalid"}
    assert result["releases"]["status"] == "ok" and result["counts"] == data["counts"]
