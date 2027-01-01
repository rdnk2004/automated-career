"""Market API tests. Exercise real ingestion and SQL against an isolated database."""
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from main import app
from models.jobs import JDKeyword, JobListing
from services.ats_service import ats_service
from services.indeed_service import indeed_service


class LocalSession:
    """Run the async routes against SQLite without adding a test driver."""

    def __init__(self, session):
        self.session = session
        self.add = session.add

    async def execute(self, statement):
        return self.session.execute(statement)

    async def commit(self):
        self.session.commit()

    async def rollback(self):
        self.session.rollback()


@pytest.fixture
def market(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        for name, table in Base.metadata.tables.items():
            if name in {"jd_keywords", "job_listings", "job_market_samples"}:
                table.create(conn)

    responses = {"example": {"jobs": []}}

    async def fake_get(self, url, **kwargs):
        token = url.split("/")[-2]
        data = responses[token]
        return httpx.Response(
            503 if data is None else 200, json=data, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    monkeypatch.setattr(ats_service, "_load_companies", lambda: [
        {"ats": "greenhouse", "board_token": name, "name": name} for name in responses
    ])
    with Session(engine, expire_on_commit=False) as session:
        app.dependency_overrides[get_db] = lambda: LocalSession(session)
        try:
            yield TestClient(app), session, responses
        finally:
            app.dependency_overrides.pop(get_db)
    engine.dispose()


def post(job_id=1, location="Bengaluru", description="Python, Python and SQL"):
    return {
        "id": job_id, "title": "AI Engineer", "location": {"name": location},
        "content": description, "absolute_url": f"https://example.org/jobs/{job_id}",
    }


def search(client, **params):
    return client.get("/api/jobs/search", params={"title": "AI Engineer", **params})


def keywords(client, **params):
    r = client.get("/api/jobs/keywords", params={"title": "AI Engineer", **params})
    assert r.status_code == 200
    return {kw["keyword"]: kw["frequency"] for kw in r.json()}


def trends(client):
    r = client.get("/api/jobs/trends", params={"title": "AI Engineer", "days": 7})
    assert r.status_code == 200
    return r.json()


def test_empty_market_never_generates_or_persists_examples(market):
    client, session, _ = market
    assert keywords(client) == {}
    assert session.scalar(select(JDKeyword)) is None


def test_legacy_keywords_without_sources_do_not_feed_measurements(market):
    client, session, _ = market
    session.add(JDKeyword(target_role="AI Engineer", keyword="fake", frequency=6))
    session.commit()
    assert keywords(client) == {}
    assert session.scalar(select(JDKeyword)).frequency == 6


def test_empty_market_has_no_estimated_trends(market):
    client, _, _ = market
    data = trends(client)
    assert data["target_role"] == "AI Engineer"
    assert data["days"] == 7
    assert data["total_analyzed"] == 0
    assert data["rising"] == data["stable"] == data["falling"] == []


def test_city_filter_and_current_results_apply_even_after_cache_warmup(market):
    client, _, responses = market
    responses["example"]["jobs"] = [post()]
    assert len(search(client, location="Bengaluru").json()) == 1
    assert search(client, location="Kochi").json() == []
    assert keywords(client, location="Kochi") == {}
    assert keywords(client, location="Bengaluru") == {"python": 1, "sql": 1}
    responses["example"]["jobs"] = []
    assert search(client, location="Bengaluru").json() == []
    assert keywords(client, location="Bengaluru") == {}


def test_repeat_search_deduplicates_postings_and_counts_documents(market):
    client, session, responses = market
    responses["example"]["jobs"] = [post(), post(), post(2, description="Python")]
    for _ in range(2):
        assert len(search(client).json()) == 2
        assert keywords(client, is_technical=True) == {"python": 2, "sql": 1}
    assert len(session.scalars(select(JobListing)).all()) == 2
    assert trends(client)["total_analyzed"] == 0


def test_returned_link_is_persisted_and_refreshed(market):
    client, session, responses = market
    responses["example"]["jobs"] = [post()]
    assert search(client).json()[0].get("source_url") == "https://example.org/jobs/1"
    responses["example"]["jobs"][0].update(absolute_url="https://example.org/updated", content="Docker")
    assert search(client).status_code == 200
    assert session.scalar(select(JobListing)).source_url == "https://example.org/updated"
    assert keywords(client) == {"docker": 1}


@pytest.mark.parametrize("bad_board", [None, {"error": "invalid token"}])
def test_unavailable_board_is_not_reported_as_zero_results(market, bad_board):
    client, _, responses = market
    responses["example"] = bad_board
    assert search(client).status_code == 502


def test_partial_coverage_reports_missing_board_and_actual_listings(market):
    client, _, responses = market
    responses.update(other=None)
    responses["example"]["jobs"] = [post()]
    data = search(client, include_details=True).json()
    assert isinstance(data, dict)
    assert data["failed_boards"] == ["other"]
    assert data["checked_boards"] == ["example"]
    assert len(data["jobs"]) == 1
    assert {k["keyword"] for k in data["keywords"]} == {"sql", "python"}


def test_compare_real_snapshots_only_for_the_same_search(market):
    client, session, responses = market
    responses["example"]["jobs"] = [post(), post(2, description="SQL")]
    assert search(client).status_code == 200
    assert trends(client)["total_analyzed"] == 0
    from models.jobs import JobMarketSample
    baseline = session.scalar(select(JobMarketSample))
    baseline.checked_at -= timedelta(days=7)
    session.commit()
    responses["example"]["jobs"] = [post(), post(2, description="Python")]
    assert search(client).status_code == 200
    data = trends(client)
    assert [(k["keyword"], k["velocity_percent"]) for k in data["rising"]] == [("python", 100)]
    assert [(k["keyword"], k["velocity_percent"]) for k in data["falling"]] == [("sql", -50)]
    assert search(client, location="Bengaluru").status_code == 200
    assert trends(client)["total_analyzed"] == 0

def test_provider_links_and_counts_are_safe_across_mixed_boards(market, monkeypatch):
    client, _, responses = market
    monkeypatch.setattr(ats_service, "_load_companies", lambda: [
        {"ats": provider, "board_token": provider, "name": provider}
        for provider in ("greenhouse", "lever", "ashby")
    ])
    responses.update(
        greenhouse={"jobs": [post(1, "Kochi")]},
        lever=[{
            "id": "l1", "text": "AI Engineer", "categories": {"location": "Kochi"},
            "descriptionPlain": "SQL", "hostedUrl": "https://example.org/l1",
        }],
        ashby={"jobs": [{
            "title": "AI Engineer", "location": "Kochi", "descriptionPlain": "SQL",
            "jobUrl": "https://example.org/a1",
        }]},
    )

    async def provider_get(self, url, **kwargs):
        board = url.split("?")[0].split("/")[-1]
        token = "greenhouse" if board == "jobs" else board
        return httpx.Response(200, json=responses[token], request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx.AsyncClient, "get", provider_get)
    for _ in range(2):
        rows = search(client, location="kochi").json()
        assert [row["source_url"] for row in rows] == [
            "https://example.org/jobs/1", "https://example.org/l1", "https://example.org/a1"
        ]
        assert keywords(client) == {"sql": 3, "python": 1}


def test_missing_board_configuration_and_invalid_requests_are_visible(market):
    client, _, responses = market
    responses.clear()
    assert search(client).status_code == 503
    assert search(client, title="   ").status_code == 422


def test_role_and_location_are_not_matched_inside_unrelated_words(market):
    client, _, responses = market
    responses["example"]["jobs"] = [
        {**post(), "title": "Thai Engineer"}, post(2, "Yorkshire"), post(3, "New York")
    ]
    assert [row["location"] for row in search(client).json()] == ["Yorkshire", "New York"]
    assert [row["location"] for row in search(client, location="York").json()] == ["New York"]


def test_invalid_links_and_duplicate_urls_do_not_mislead(market):
    client, _, responses = market
    responses["example"]["jobs"] = [
        post(), {**post(2), "absolute_url": "https://example.org/jobs/1"},
        {**post(3), "absolute_url": "javascript:alert(1)"},
    ]
    listings = search(client).json()
    assert [job["source_url"] for job in listings] == ["https://example.org/jobs/1", None]
    assert keywords(client) == {"python": 2, "sql": 2}


def test_an_unavailable_board_cannot_reuse_old_market_keywords(market):
    client, _, responses = market
    responses["example"]["jobs"] = [post()]
    assert search(client).status_code == 200
    responses["example"] = None
    assert search(client).status_code == 502
    assert keywords(client) == {}


def test_new_market_trends_do_not_claim_percentage_change_from_zero(market):
    from models.jobs import JobMarketSample
    client, session, responses = market
    responses["example"]["jobs"] = [post()]
    assert search(client).status_code == 200
    baseline = session.scalar(select(JobMarketSample))
    baseline.checked_at -= timedelta(days=7)
    session.commit()
    responses["example"]["jobs"] = [post(description="Docker")]
    assert search(client).status_code == 200
    assert trends(client)["rising"][0]["velocity_percent"] is None
    responses.update(unavailable=None)
    assert search(client, include_details=True).status_code == 200
    assert trends(client)["total_analyzed"] == 0


def test_preserve_known_technical_terms_and_split_skills():
    terms = indeed_service.extract_keywords(["Python/SQL and Docker/Kubernetes, scikit-learn, CI/CD and Node.js"])
    assert {t["keyword"] for t in terms if t["is_technical"]} >= {
        "python", "sql", "docker", "kubernetes", "scikit-learn", "ci/cd", "node.js"}
