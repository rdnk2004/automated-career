import asyncio
import html
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx

_REGISTRY_PATH = Path(__file__).resolve().parent.parent / "config" / "ats_companies.json"
_BOARDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{token}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{token}",
}


@dataclass
class BoardSearch:
    jobs: list[dict] = field(default_factory=list)
    checked_boards: list[str] = field(default_factory=list)
    failed_boards: list[str] = field(default_factory=list)
    board_ids: list[str] = field(default_factory=list)
    truncated: bool = False


def _normalize_post(provider: str, company: str, job: dict) -> dict:
    if provider == "greenhouse":
        title = job["title"]
        location = (job.get("location") or {}).get("name")
        description = job.get("content")
        source = job.get("absolute_url")
        kind = None
        prefix = "gh"
    elif provider == "lever":
        title = job["text"]
        categories = job.get("categories") or {}
        location = categories.get("location")
        description = job.get("descriptionPlain") or job.get("description")
        source = job.get("hostedUrl")
        kind = categories.get("commitment")
        prefix = "lv"
    else:
        title = job["title"]
        location = job.get("location")
        description = job.get("descriptionPlain") or job.get("descriptionHtml")
        source = job.get("jobUrl")
        kind = job.get("employmentType")
        prefix = "ab"

    if source:
        parsed = urlsplit(source)
        if parsed.scheme != "https" or not parsed.hostname:
            source = None
    # Some Ashby postings only carry the URL. It is stable across refreshes.
    identity = job.get("id") or source
    if not identity or not isinstance(title, str) or not title.strip():
        raise ValueError("Posting has no usable ID or title")
    if not all(value is None or isinstance(value, str) for value in (source, location, kind, description)):
        raise ValueError("Unexpected posting fields")

    plain = re.sub(r"<[^>]+>", " ", html.unescape(description or ""))
    return {
        "indeed_id": f"{prefix}-{identity}",
        "title": title,
        "company": company,
        "location": location,
        "description": " ".join(plain.split()),
        "salary_range": None,
        "job_type": kind,
        "source_url": source,
    }


def _matches(phrase: str, value: str | None) -> bool:
    # "AI" must not match "retail", nor "York" match "Yorkshire".
    return bool(re.search(r"(?<!\w)" + re.escape(phrase.strip()) + r"(?!\w)", value or "", re.I))


class ATSService:
    def __init__(self, registry_path: Path | None = None):
        self.registry_path = registry_path or _REGISTRY_PATH

    def _load_companies(self) -> list[dict[str, str]]:
        with open(self.registry_path, encoding="utf-8") as registry:
            companies = json.load(registry)["companies"]
        if not isinstance(companies, list) or any(not isinstance(entry, dict) for entry in companies):
            raise ValueError("Invalid board registry")
        return companies

    async def _fetch(self, client: httpx.AsyncClient, company: dict) -> list[dict]:
        provider = company["ats"]
        token = company["board_token"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", token) or not company["name"].strip():
            raise ValueError("Invalid board configuration")
        response = await client.get(_BOARDS[provider].format(token=token))
        response.raise_for_status()
        payload = response.json()
        jobs = payload if provider == "lever" else payload["jobs"]
        if not isinstance(jobs, list):
            raise ValueError("Invalid board response")
        return [_normalize_post(provider, company["name"], job) for job in jobs]

    async def search_jobs(self, title: str, location: str | None = None, limit: int = 30) -> BoardSearch:
        companies = self._load_companies()
        result = BoardSearch()
        async with httpx.AsyncClient(
            headers={"User-Agent": "career-os/1.0"}, timeout=15,
            limits=httpx.Limits(max_connections=5),
        ) as client:
            pages = await asyncio.gather(
                *(self._fetch(client, company) for company in companies), return_exceptions=True
            )

        seen = set()
        urls = set()
        for company, page in zip(companies, pages):
            if isinstance(page, (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError)):
                result.failed_boards.append(str(company.get("name") or "Unnamed board"))
                continue
            if isinstance(page, BaseException):
                raise page
            result.checked_boards.append(company["name"])
            result.board_ids.append(f"{company['ats']}/{company['board_token']}")
            for job in page:
                if job["indeed_id"] in seen or not _matches(title, job["title"]):
                    continue
                if location and not _matches(location, job["location"]):
                    continue
                if job["source_url"]:
                    if job["source_url"] in urls:
                        continue
                    urls.add(job["source_url"])
                seen.add(job["indeed_id"])
                if len(result.jobs) == limit:
                    result.truncated = True
                    continue
                result.jobs.append(job)
        return result


ats_service = ATSService()
