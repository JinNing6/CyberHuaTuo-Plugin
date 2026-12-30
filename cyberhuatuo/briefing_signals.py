"""Validate optional Safety Daily data separately from the reviewed advisories."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from packaging.specifiers import SpecifierSet
from packaging.version import Version

ARCHIVE = "https://github.com/JinNing6/CyberHuaTuo/blob/main/reports/epidemic/"
REPOS = {
    "langchain-ai/langchain", "crewAIInc/crewAI", "microsoft/autogen", "run-llama/llama_index",
    "openai/openai-python", "stanfordnlp/dspy", "deepset-ai/haystack", "modelcontextprotocol/python-sdk",
    "pydantic/pydantic-ai", "langchain-ai/langgraph",
}
CLINIC = "https://jinning6.github.io/CyberHuaTuo/clinic/"
GUIDES = {
    "timeout": CLINIC + "mcp-timeout/",
    "shutdown": CLINIC + "mcp-shutdown/",
    "validation": CLINIC + "tool-results/",
    "rate_limit": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Status/429",
    "dependencies": "https://pip.pypa.io/en/stable/cli/pip_check/",
}


def _count(n, maximum=100_000_000) -> int:
    if type(n) is not int or n < 0 or n > maximum:
        raise ValueError("Invalid count")
    return n


def _sample(data: dict | None, coverage: int) -> dict | None:
    if data is None:
        return None
    covered = _count(data["covered"], coverage)
    size = _count(data["size"], covered * 50)
    if not covered or data["per_repo_limit"] != 50 or not isinstance(data["topics"], list):
        raise ValueError("Unexpected sampling scope")
    topics, seen = [], set()
    for raw in data["topics"]:
        key = raw["key"]
        count = _count(raw["count"], size)
        repos = _count(raw["repositories"], min(count, covered))
        if key not in GUIDES or key in seen or not repos or count > 50 * repos:
            raise ValueError("Invalid topic")
        seen.add(key)
        examples = []
        for item in raw["examples"]:
            repo, number = item["repo"], _count(item["number"])
            if repo not in REPOS or not number:
                raise ValueError("Invalid issue reference")
            examples.append(f"https://github.com/{repo}/issues/{number}")
        if not 1 <= len(examples) <= min(3, repos) or len(set(examples)) != len(examples):
            raise ValueError("Invalid sample links")
        topics.append({"key": key, "count": count, "repositories": repos, "examples": examples, "guide": GUIDES[key]})
    return {"size": size, "covered": covered, "per_repo_limit": 50, "topics": topics}


def _ecosystem(data: dict, stamp: datetime) -> dict:
    covered = _count(data["covered"], len(REPOS))
    if data["tracked"] != len(REPOS) or not 1 <= len(data["projects"]) <= covered or len(data["snapshots"]) != 8:
        raise ValueError("Invalid project coverage")
    points = []
    for index, raw in enumerate(data["snapshots"]):
        day = (stamp.date() - timedelta(days=7 - index)).isoformat()
        opened, closed = raw["opened"], raw["closed"]
        if raw["day"] != day or (opened is None) != (closed is None):
            raise ValueError("Invalid week")
        if opened is not None:
            _count(opened)
            _count(closed)
        ratio = round(100 * closed / opened, 1) if opened else None
        if raw["closed_per_100"] != ratio:
            raise ValueError("Inconsistent ratio")
        points.append({"day": day, "opened": opened, "closed": closed, "closed_per_100": ratio,
                       "url": ARCHIVE + day + ".json" if opened is not None else None})
    projects, seen = [], set()
    for raw in data["projects"]:
        repo, previous = raw["repo"], raw["previous_opened"]
        if repo not in REPOS or repo in seen or (previous is None) != (points[0]["opened"] is None):
            raise ValueError("Invalid project")
        seen.add(repo)
        opened, closed = _count(raw["opened"]), _count(raw["closed"])
        delta = opened - _count(previous) if previous is not None else None
        if delta != raw["change"]:
            raise ValueError("Invalid change")
        projects.append({"repo": repo, "opened": opened, "closed": closed, "previous_opened": previous, "change": delta})
    for key in ("opened", "closed"):
        if sum(p[key] for p in projects) != points[-1][key]:
            raise ValueError("Inconsistent snapshot")
    if points[0]["opened"] is not None and sum(p["previous_opened"] for p in projects) != points[0]["opened"]:
        raise ValueError("Inconsistent baseline")
    return {"status": "ok", "tracked": len(REPOS), "covered": covered, "snapshots": points, "projects": projects,
            "sample": _sample(data.get("sample"), covered)}


def _version(value: str) -> Version:
    if not re.fullmatch(r"[0-9][a-zA-Z0-9.+-]{0,39}", value):
        raise ValueError("Unexpected version")
    version = Version(value)
    if version.is_prerelease:
        raise ValueError("Unexpected preview")
    return version


def _requirement(value: str | None) -> str | None:
    if value is not None and (not re.fullmatch(r"[0-9<>=!~.,*]{1,64}", value) or not SpecifierSet(value)):
        raise ValueError("Invalid Requires-Python")
    return value


def _releases(data: dict, stamp: datetime, packages: set[str], older: bool) -> dict:
    checked, missing = data["checked"], data["missing"]
    if not isinstance(checked, list) or not isinstance(missing, list):
        raise ValueError("Invalid release coverage")
    if set(checked + missing) != packages or len(checked + missing) != len(packages):
        raise ValueError("Inconsistent release coverage")
    if not checked:
        if any(data[key] is not None for key in ("new_24h", "total_7d", "versions")):
            raise ValueError("Unknown release counts")
        return {"status": "unavailable", "checked": [], "missing": missing, "new_24h": None, "total_7d": None, "versions": None}
    total = _count(data["total_7d"])
    recent = _count(data["new_24h"], total)
    if not isinstance(data["versions"], list) or len(data["versions"]) != min(total, 40):
        raise ValueError("Inconsistent release count")
    selected, seen = [], set()
    last = stamp
    for index, raw in enumerate(data["versions"]):
        name, version, prev = raw["package"], raw["version"], raw["previous_version"]
        date = datetime.fromisoformat(raw["published_at"].replace("Z", "+00:00"))
        if date.tzinfo is None or not stamp - timedelta(days=7) < date <= last:
            raise ValueError("Invalid publication date")
        if (date > stamp - timedelta(days=1)) != (index < recent):
            raise ValueError("Inconsistent release window")
        last = date
        if name not in checked or (name, version) in seen:
            raise ValueError("Invalid package or duplicate")
        seen.add((name, version))
        current = _version(version)
        if prev is not None:
            earlier = _version(prev)
            if earlier >= current or earlier.major != current.major or (current.micro and earlier.minor != current.minor):
                raise ValueError("Invalid comparison")
        python = _requirement(raw["requires_python"])
        before = _requirement(raw["previous_requires_python"])
        changed = python != before if python and before else None
        if (before and not prev) or raw["requirement_changed"] is not changed:
            raise ValueError("Invalid compatibility change")
        if older or index < recent:
            selected.append({
                "package": name, "version": version, "published_at": date.astimezone(timezone.utc).isoformat(),
                "url": f"https://pypi.org/project/{name}/{version}/", "requires_python": python,
                "previous_version": prev, "previous_requires_python": before, "requirement_changed": changed,
            })
    return {"status": "partial" if missing else "ok", "checked": checked, "missing": missing,
            "new_24h": recent, "total_7d": total, "versions": selected}


def optional_sections(data: dict, stamp: datetime, packages: set[str], older: bool) -> dict:
    """Keep older editions compatible. A bad supplement never changes advisory counts."""
    sections = {}
    for key in ("ecosystem", "releases"):
        if key not in data:
            continue
        try:
            if key == "ecosystem":
                sections[key] = _ecosystem(data[key], stamp)
            else:
                sections[key] = _releases(data[key], stamp, packages, older)
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
            sections[key] = {"status": "invalid"}
    return sections
