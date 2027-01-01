"""Exercise the real API, prompts and persisted results on synthetic observations."""
import json
from datetime import datetime, timedelta, timezone
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import JSON, create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from main import app
from models.github import GithubRepo, RepoScan
from models.jobs import JDKeyword, JobMarketSample
from models.profile import ProfileSection, UserProfile
from models.resume import TargetedResume
from models.suggestions import CareerScoreSnapshot, SuggestionLog
from services.gemini_service import gemini_service


ROLE = "Data Analyst"
SCORE = dict(linkedin=50, github=60, resume=0, overall=40, weekly_actions=["a", "b", "c"])
AUDIT = dict(match_score=0, overall_bs_factor=2,
             competitive_analysis={"realistic_level": "Student", "market_benchmark_summary": "Limited sample"})


class LocalDB:
    def __init__(self, session):
        self.add = session.add
        self.session = session

    async def execute(self, stmt):
        return self.session.execute(stmt)

    async def commit(self):
        self.session.commit()

    async def refresh(self, row):
        self.session.refresh(row)

    async def rollback(self):
        self.session.rollback()


def sample(city, keyword, hours=0):
    return JobMarketSample(
        target_role=ROLE.lower(), location=city, checked_at=datetime.now(timezone.utc) - timedelta(hours=hours),
        boards=["test"], complete=True, posting_ids=["123"],
        keywords=[dict(keyword=keyword, frequency=1, is_technical=True)],
    )


@pytest.fixture
def case(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    engine.dialect.type_compiler_instance.visit_JSONB = engine.dialect.type_compiler_instance.visit_JSON
    for column in (GithubRepo.__table__.c.topics, RepoScan.__table__.c.key_technologies):
        monkeypatch.setattr(column, "type", JSON())
    with engine.begin() as conn:
        conn.connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        Base.metadata.create_all(conn)
    with Session(engine, expire_on_commit=False) as db:
        cv = TargetedResume(title="Analytics CV", target_role=ROLE, is_primary=True, raw_text="My SQL portfolio")
        db.add_all([
            cv, UserProfile(raw_data={}, summary="My studies", sections=[
                ProfileSection(section_type="about", content={"summary": "My studies"})]),
            GithubRepo(github_id=1, name="stats", full_name="me/stats", is_private=False),
            GithubRepo(github_id=2, name="hidden", full_name="me/hidden", is_private=True),
            JDKeyword(target_role=ROLE, keyword="legacyseed", frequency=999),
            sample("kochi", "tableau", 2), sample("bengaluru", "powerbi", 1),
        ])
        db.commit()
        app.dependency_overrides[get_db] = lambda: LocalDB(db)
        app.state.limiter.reset()
        try:
            yield TestClient(app), db, cv
        finally:
            app.dependency_overrides.pop(get_db)
    engine.dispose()


def reply(monkeypatch, value):
    prompts = []

    async def answer(prompt):
        prompts.append(prompt)
        return json.dumps(value)

    monkeypatch.setattr(gemini_service, "generate_async", answer)
    return prompts


def test_synthesis_uses_matching_resume_and_measured_market_then_reloads(case, monkeypatch):
    client, db, cv = case
    db.add(TargetedResume(title="Other", target_role="Sales", raw_text="Other document", is_primary=True))
    db.commit()
    prompts = reply(monkeypatch, SCORE)
    r = client.post("/api/analysis/synthesis", json={"target_role": ROLE, "location": "Kochi"})
    assert r.status_code == 200, r.text
    assert "My SQL portfolio" in prompts[0] and "tableau" in prompts[0]
    assert not any(v in prompts[0] for v in ("Other document", "hidden", "legacyseed", "powerbi"))
    assert r.json()["resume_title"] == cv.title
    assert r.json()["market_location"] == "kochi"
    assert r.json()["resume"] == 0
    assert client.get("/api/analysis/latest", params={"target_role": ROLE}).json() == r.json()
    assert len(prompts) == 1


@pytest.mark.parametrize("missing", ["cv", "market", "public", "profile", "ambiguous"])
def test_incomplete_evidence_never_scores(case, monkeypatch, missing):
    client, db, cv = case
    if missing == "ambiguous":
        cv.is_primary = False
        db.add(TargetedResume(title="Second", target_role=ROLE, raw_text="Also SQL", is_primary=False))
    else:
        db.query({"cv": TargetedResume, "market": JobMarketSample, "public": GithubRepo,
                  "profile": UserProfile}[missing]).delete()
    db.commit()
    prompts = reply(monkeypatch, SCORE)
    response = client.post("/api/analysis/synthesis", json={"target_role": ROLE})
    assert response.status_code == 422
    assert not prompts and not db.scalars(select(CareerScoreSnapshot)).all()


@pytest.mark.parametrize("output", [None, {}, [], {"profile_score": 130, "match_score": -1, **SCORE, "overall": 130}])
def test_invalid_analysis_cannot_be_saved(case, monkeypatch, output):
    client, db, cv = case
    if output is not None:
        reply(monkeypatch, output)
    for path in ("analysis/linkedin", "analysis/resume", "analysis/synthesis", f"resumes/{cv.id}/destroyer"):
        response = client.post("/api/" + path, json={"target_role": ROLE, "resume_text": cv.raw_text})
        assert response.status_code == 502, (path, response.text)
    db.refresh(cv)
    assert cv.match_score is None and cv.last_analysis is None
    assert not db.scalars(select(SuggestionLog)).all()
    assert not db.scalars(select(CareerScoreSnapshot)).all()


def test_vault_requires_observations_and_clears_stale_audit_after_edit(case, monkeypatch):
    client, db, cv = case
    prompts = reply(monkeypatch, AUDIT)
    path = f"/api/resumes/{cv.id}"
    assert client.post(path + "/destroyer?location=Kochi").status_code == 200
    assert "tableau" in prompts[0] and "powerbi" not in prompts[0] and "legacyseed" not in prompts[0]
    assert client.get(path).json()["match_score"] == 0
    assert client.post(path + "/destroyer?location=Mumbai").status_code == 422
    assert len(prompts) == 1
    result = client.put(path, json={"raw_text": "Different material"})
    assert result.json()["match_score"] is None and result.json()["last_analysis"] is None


def test_unrecognized_projects_cannot_become_evidence(case, monkeypatch):
    client, _, cv = case
    reply(monkeypatch, dict(AUDIT, recommended_projects=[
        dict(repo_full_name="other/notmine", name="notmine", match_rationale="guess")]))
    result = client.post(f"/api/resumes/{cv.id}/destroyer")
    assert result.status_code == 502 or result.json()["recommended_projects"] == []


def test_pdf_uses_only_editor_text(case):
    client, _, _ = case
    response = client.post("/api/analysis/resume/export-pdf", json={
        "target_role": ROLE, "raw_text": "Example Student\nSkills: SQL & R\nUsed <data>.",
        "skills": ["Redis"], "experience": [{"title": "Fabricated"}],
    })
    assert response.status_code == 200
    text = PdfReader(BytesIO(response.content)).pages[0].extract_text()
    assert "SQL & R" in text and "<data>" in text
    assert "Redis" not in text and "Fabricated" not in text and "Candidate" not in text


def test_legacy_scores_are_excluded_and_changes_require_a_week(case, monkeypatch):
    client, db, _ = case
    db.add(CareerScoreSnapshot(target_role=ROLE, overall_score=99))
    db.commit()
    assert client.get("/api/analysis/history").json()["snapshots"] == []
    reply(monkeypatch, SCORE)
    for _ in range(2):
        assert client.post("/api/analysis/synthesis", json={"target_role": ROLE}).status_code == 200
    assert client.get("/api/analysis/metrics").json()["delta_7d"] is None
    first = db.scalars(select(CareerScoreSnapshot).where(CareerScoreSnapshot.overall_score == 40)).first()
    first.snapshotted_at = datetime.now(timezone.utc) - timedelta(days=7)
    first.overall_score = 0
    db.commit()
    assert client.get("/api/analysis/metrics").json()["delta_7d"] == 40


def test_primary_selection_can_resolve_mixed_case_roles(case):
    client, db, cv = case
    response = client.post("/api/resumes", json={
        "title": "Another version", "raw_text": "SQL projects", "target_role": "  DATA Analyst ", "is_primary": True,
    })
    assert response.status_code == 201
    assert sum(item["is_primary"] for item in client.get("/api/resumes").json()) == 1
    assert client.post(f"/api/resumes/{cv.id}/set-primary").json()["is_primary"]
    assert [item["title"] for item in client.get("/api/resumes").json() if item["is_primary"]] == ["Analytics CV"]


@pytest.mark.parametrize("bad", [
    {"overall_bs_factor": True},
    {"bullet_rewrites": [{"suggested": "Saved 90% time daily", "evidence_refs": ["me/stats"]}]},
    {"recommended_projects": [dict(name="stats", repo_full_name="me/stats", match_rationale="SQL",
                                   suggested_bullets=["Processed 300,000 events daily"])]},
])
def test_unsupported_review_data_does_not_enter_the_vault(case, monkeypatch, bad):
    client, db, cv = case
    reply(monkeypatch, {**AUDIT, **bad})
    assert client.post(f"/api/resumes/{cv.id}/destroyer").status_code == 502
    db.refresh(cv)
    assert cv.last_analysis is None


def test_rewrite_does_not_claim_model_estimated_frequency(case, monkeypatch):
    client, _, cv = case
    reply(monkeypatch, dict(AUDIT, gap_keywords=[{"keyword": "tableau", "frequency": 500000}]))
    result = client.post(f"/api/resumes/{cv.id}/destroyer?location=Kochi")
    assert result.status_code == 200
    assert result.json()["gap_keywords"][0]["frequency"] in (1, None)


def test_blank_resume_cannot_be_scored(case, monkeypatch):
    client, _, _ = case
    prompts = reply(monkeypatch, AUDIT)
    result = client.post("/api/analysis/resume", json={"resume_text": " " * 20, "target_role": ROLE})
    assert result.status_code == 422 and not prompts
