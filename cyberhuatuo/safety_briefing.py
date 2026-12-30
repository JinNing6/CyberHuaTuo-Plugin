"""Read one public Safety Daily edition without sending client context."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx

from .briefing_signals import optional_sections

BASE = "https://jinning6.github.io/CyberHuaTuo/safety/"
SOURCE = "https://github.com/advisories"
MAX_BYTES = 512 * 1024
KINDS = ("new", "updated", "older")


def _timestamp(value: str) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing timezone")
    return stamp.astimezone(timezone.utc)


def _unavailable(reason: str) -> dict:
    return {"status": reason, "url": BASE, "source": SOURCE, "counts": None, "advisories": None}


def _validated_notice(item: dict, packages: set[str], end: datetime) -> dict:
    code = item["id"]
    if not re.fullmatch(r"GHSA-(?:[a-z0-9]{4}-){2}[a-z0-9]{4}", code):
        raise ValueError("Invalid ID")
    published, updated = _timestamp(item["published_at"]), _timestamp(item["updated_at"])
    since = end - timedelta(days=1)
    kind = "new" if published > since else "updated" if updated > since else "older"
    if not (published <= updated <= end and updated >= end - timedelta(days=30) and item["kind"] == kind):
        raise ValueError("Invalid interval")
    severity = item["severity"]
    if severity not in ("critical", "high", "medium", "low", "unknown"):
        raise ValueError("Invalid severity")
    fixes = []
    for fix in item["fixes"]:
        name, values = fix["package"], fix["first_patched"]
        if name not in packages or not isinstance(values, list) or not values:
            raise ValueError("Invalid package")
        for value in values:
            if value is not None and not re.fullmatch(r"[0-9][a-zA-Z0-9.+-]{0,39}", value):
                raise ValueError("Invalid version")
        fixes.append({"package": name, "first_patched": values})
    if not fixes:
        raise ValueError("Missing packages")
    return {
        "id": code, "url": f"{SOURCE}/{code}", "kind": kind, "severity": severity,
        "published_at": published.isoformat(), "updated_at": updated.isoformat(), "fixes": fixes,
    }


def parse_briefing(data: dict, now: datetime, include_older: bool = False) -> dict:
    """Return a bounded summary, with unknown counts for unavailable or stale editions."""
    if data["schema_version"] != 1 or data["source"] != SOURCE:
        raise ValueError("Unsupported edition")
    stamp = _timestamp(data["generated_at"])
    day = stamp.date().isoformat()
    url = BASE + day + "/"
    if data["day"] != day or data["url"] != url or now < stamp:
        raise ValueError("Invalid citation")
    result = {**_unavailable("unavailable"), "url": url, "day": day, "generated_at": stamp.isoformat()}
    if now - stamp > timedelta(hours=36):
        return {**result, "status": "stale"}
    if data["status"] == "unavailable":
        previous = data.get("previous_complete_url")
        if previous and re.fullmatch(re.escape(BASE) + r"\d{4}-\d\d-\d\d/", previous) and previous < url:
            result["previous_complete_url"] = previous
        return result
    if data["status"] != "ok" or data["lookback_days"] != 30 or stamp - _timestamp(data["window_start"]) != timedelta(days=1):
        raise ValueError("Invalid coverage")
    names = data["packages"]
    if not isinstance(names, list) or not names or len(names) != len(set(names)) or len(names) > 100:
        raise ValueError("Invalid scope")
    if not all(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", name) for name in names):
        raise ValueError("Invalid package")
    packages = set(names)
    entries = data["advisories"]
    if not isinstance(entries, list):
        raise ValueError("Missing coverage")
    notices = [_validated_notice(item, packages, stamp) for item in entries]
    totals = Counter(item["kind"] for item in notices)
    counts = {key: totals[key] for key in KINDS}
    if len({item["id"] for item in notices}) != len(entries) or counts != data["counts"]:
        raise ValueError("Inconsistent counts")
    practice = {key: data["practice"][key] for key in ("title", "step", "verify", "source", "href")}
    if not all(isinstance(v, str) and 0 < len(v) <= 600 for v in practice.values()):
        raise ValueError("Malformed practice")
    ref = urlparse(practice["href"])
    if ref.scheme != "https" or ref.netloc not in {
        "cheatsheetseries.owasp.org", "pip.pypa.io", "modelcontextprotocol.io", "platform.openai.com",
    }:
        raise ValueError("Unexpected practice source")
    selected = notices if include_older else [n for n in notices if n["kind"] != "older"]
    return {
        **result, "status": "ok", "counts": counts, "packages": names,
        "advisories": selected, "includes_older": include_older, "practice": practice,
        "window_start": _timestamp(data["window_start"]).isoformat(), "lookback_days": 30,
        **optional_sections(data, stamp, packages, include_older),
    }


async def _read(client: httpx.AsyncClient) -> bytes:
    async with client.stream("GET", BASE + "latest.json", follow_redirects=False) as response:
        response.raise_for_status()
        raw = bytearray()
        async for chunk in response.aiter_bytes():
            if len(raw) + len(chunk) > MAX_BYTES:
                raise ValueError("Response too large")
            raw.extend(chunk)
        return bytes(raw)


async def fetch_briefing(include_older: bool = False) -> dict:
    try:
        async with httpx.AsyncClient(timeout=8, headers={"Accept": "application/json"}) as client:
            raw = await asyncio.wait_for(_read(client), timeout=12)
        return parse_briefing(json.loads(raw), datetime.now(timezone.utc), include_older)
    except (httpx.HTTPError, asyncio.TimeoutError):
        return _unavailable("unreachable")
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        return _unavailable("invalid")
