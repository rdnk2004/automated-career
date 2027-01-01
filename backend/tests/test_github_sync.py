"""GitHub refreshes must not turn missing evidence into destructive updates."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import JSON, create_engine, select
from sqlalchemy.orm import Session

from config import settings
from models.github import GithubRepo, RepoScan
from routers import github
from services.task_manager import task_manager


class SyncSession:
    def __init__(self, session):
        self.session = session
        self.add = session.add

    async def execute(self, statement):
        return self.session.execute(statement)

    async def commit(self):
        self.session.commit()

    async def refresh(self, row):
        self.session.refresh(row)

    async def rollback(self):
        self.session.rollback()


@pytest.fixture
def db(monkeypatch):
    # Run actual SQL, including foreign-key cascades, on disposable local rows.
    engine = create_engine("sqlite://")
    compiler = engine.dialect.type_compiler_instance
    compiler.visit_JSONB = compiler.visit_JSON
    for column in (GithubRepo.__table__.c.topics, RepoScan.__table__.c.key_technologies):
        monkeypatch.setattr(column, "type", JSON())
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        GithubRepo.__table__.create(conn)
        RepoScan.__table__.create(conn)
        github.SuggestionLog.__table__.create(conn)
    with Session(engine) as session:
        session.add_all([
            GithubRepo(github_id=1, name="old", full_name="sample/old", has_readme=True,
                       synced_at=datetime(2020, 1, 1, tzinfo=timezone.utc), readme_content="Original"),
            GithubRepo(github_id=2, name="collab", full_name="team/collab"),
        ])
        session.flush()
        session.add(RepoScan(repo_id=repo(session, 2).id, resume_score=51))
        session.commit()

        @asynccontextmanager
        async def local_session():
            yield SyncSession(session)

        monkeypatch.setattr(github, "AsyncSessionLocal", local_session)
        monkeypatch.setattr(settings, "github_username", "sample")
        monkeypatch.setattr(settings, "github_pat", "")
        yield session
    engine.dispose()


def repo(db, github_id):
    return db.scalars(select(GithubRepo).where(GithubRepo.github_id == github_id)).one_or_none()


PUBLIC = {"id": 1, "name": "new", "full_name": "sample/new", "private": False}


async def run_sync(monkeypatch, pages, readme_status=404):
    requests = iter(pages)

    def fetch(request):
        response = readme_status if request.url.path.endswith("/readme") else next(requests)
        if isinstance(response, Exception):
            raise response
        return httpx.Response(response if isinstance(response, int) else 200, json=response)

    client = httpx.AsyncClient
    transport = httpx.MockTransport(fetch)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=transport, **kw))
    task_id = task_manager.create_task("github_sync", total_steps=10)
    await github.sync_repos_task(task_id)
    return task_manager.get_task(task_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("pat", ["", "synthetic-token"])
@pytest.mark.parametrize("failure", [httpx.ReadTimeout("timeout"), 403, {"message": "unexpected"}, [{"id": 3}], [PUBLIC]])
async def test_incomplete_pagination_preserves_local_records_and_history(db, monkeypatch, pat, failure):
    monkeypatch.setattr(settings, "github_pat", pat)
    task = await run_sync(monkeypatch, [[PUBLIC], failure, []])
    assert task["status"] == "failed"
    assert repo(db, 1).name == "old"
    assert repo(db, 2).is_private is False
    assert db.scalars(select(RepoScan)).one().resume_score == 51


@pytest.mark.asyncio
@pytest.mark.parametrize("failed_token", [True, False])
async def test_public_only_refresh_keeps_collaborators_and_reports_scope(db, monkeypatch, failed_token):
    pages = [[PUBLIC, PUBLIC], []]
    if failed_token:
        monkeypatch.setattr(settings, "github_pat", "synthetic-token")
        pages.insert(0, 401)
    task = await run_sync(monkeypatch, pages)
    assert task["status"] == "completed"
    assert repo(db, 2) is not None
    assert repo(db, 2).is_private is False
    assert db.scalars(select(RepoScan)).one().resume_score == 51
    assert repo(db, 1).name == "new"
    assert repo(db, 1).synced_at.year > 2020
    assert repo(db, 1).has_readme is False and repo(db, 1).readme_content is None
    assert task["result"]["coverage"] == "public_only"
    assert task["result"]["synced_count"] == 1


@pytest.mark.asyncio
async def test_failed_readme_check_never_erases_cached_content(db, monkeypatch):
    task = await run_sync(monkeypatch, [[PUBLIC], []], readme_status=503)
    assert task["status"] == "failed"
    assert repo(db, 1).has_readme is True
    assert repo(db, 1).readme_content == "Original"


@pytest.mark.asyncio
async def test_anonymous_sync_hides_only_missing_owned_repositories(db, monkeypatch):
    newer = {"id": 4, "name": "public", "full_name": "sample/public", "private": False}
    task = await run_sync(monkeypatch, [[newer], []], readme_status={"encoding": "base64", "content": "SGk="})
    assert task["status"] == "completed"
    assert repo(db, 1).is_private
    assert not repo(db, 2).is_private
    assert repo(db, 4).has_readme and repo(db, 4).readme_content == "Hi"


@pytest.mark.asyncio
async def test_full_refresh_retains_history_and_excludes_nonpublic_repos(db, monkeypatch):
    monkeypatch.setattr(settings, "github_pat", "synthetic-token")
    private = {"id": 3, "name": "private", "full_name": "sample/private", "private": True}
    task = await run_sync(monkeypatch, [[PUBLIC, private], []])
    assert task["status"] == "completed"
    assert db.scalars(select(RepoScan)).one().resume_score == 51
    assert repo(db, 3) is None
    assert not repo(db, 1).is_private
    assert repo(db, 2).is_private
    assert task["result"]["coverage"] == "public_and_collaborated"


@pytest.mark.asyncio
async def test_batch_only_counts_saved_scans_and_keeps_unchecked_flags_unknown(db, monkeypatch):
    async def inspect(name):
        return {"file_tree": "README.md", "sample_code": ""}

    monkeypatch.setattr(github.github_service, "inspect_repo_code", inspect)
    task_id = task_manager.create_task("batch", total_steps=2)
    await github.scan_batch_repos_task(task_id, ["sample/old", "sample/missing"])
    task = task_manager.get_task(task_id)
    assert task["result"]["scanned_count"] == 1
    saved = db.scalars(select(RepoScan).where(RepoScan.repo_id == repo(db, 1).id)).one()
    assert saved.has_env_file is None and saved.has_gitignore is None
