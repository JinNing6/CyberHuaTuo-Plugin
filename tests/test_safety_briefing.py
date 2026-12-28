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
