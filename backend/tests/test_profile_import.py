from io import BytesIO
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi import BackgroundTasks, HTTPException, UploadFile
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from models.profile import ProfileSection, UserProfile
from routers.profile import apply_suggestion, get_profile_scores, import_profile, update_profile
from schemas.profile import ApplySuggestionRequest, ProfileSectionUpdate
from services.linkedin_parser import normalize_date
from services import linkedin_parser


def archive(**files):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as output:
        for filename, content in files.items():
            output.writestr(filename, content)
    return buffer.getvalue()


class ProfileSession:
    """Run the route's ORM statements on a disposable in-memory SQLite database."""

    def __init__(self, session):
        self.session = session
        self.add = session.add

    async def execute(self, statement):
        return self.session.execute(statement)

    async def commit(self):
        self.session.commit()

    async def refresh(self, instance):
        self.session.refresh(instance)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    compiler = engine.dialect.type_compiler_instance
    compiler.visit_JSONB = compiler.visit_JSON
    with engine.begin() as conn:
        conn.connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        UserProfile.__table__.create(conn)
        ProfileSection.__table__.create(conn)
    with Session(engine) as session:
        yield ProfileSession(session)
    engine.dispose()


async def upload(db, data, tasks):
    return await import_profile(tasks, UploadFile(BytesIO(data), filename="export.zip"), db)


def saved_profile(db):
    return db.session.scalars(select(UserProfile)).one()


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [
    b"not a zip",
    archive(**{"Other.csv": "Name\nPython"}),
    archive(**{"Skills.csv": "Name\n   "}),
    archive(**{"BadProfile.csv": "Headline\nUnrelated data"}),
    archive(**{"Positions.csv": "Wrong Columns\nvalue"}),
    archive(**{"Positions.csv": "Title,Company Name\nFirst,Employer\nIncomplete"}),
    archive(**{"Skills.csv": 'Name\nPython\n"unclosed'}),
    archive(**{"Profile.csv": "Headline\nFirst\nSecond"}),
], ids=["invalid", "unrelated", "blank", "wrong-file", "columns", "truncated", "quoted", "multiple"])
async def test_broken_or_unrelated_imports_preserve_profile_and_skip_webhook(db, data):
    db.add(UserProfile(raw_data={"summary": "Keep"}, sections=[
        ProfileSection(section_type="about", content={"summary": "Keep"}),
    ]))
    await db.commit()
    tasks = BackgroundTasks()
    with pytest.raises(HTTPException) as error:
        await upload(db, data, tasks)
    assert error.value.status_code == 400
    assert tasks.tasks == []
    assert saved_profile(db).raw_data == {"summary": "Keep"}
    assert saved_profile(db).sections[0].content == {"summary": "Keep"}


@pytest.mark.asyncio
async def test_reimports_refresh_only_supplied_sections_and_preserve_identity(db):
    tasks = BackgroundTasks()
    db.add(UserProfile(raw_data={"summary": "Previous"}, sections=[
        ProfileSection(section_type="about", content={"summary": "Previous"}, ai_score=81),
        ProfileSection(section_type="experience", content={"positions": [{"title": "Local edit"}]}),
    ]))
    await db.commit()
    original_ids = {s.section_type: s.id for s in saved_profile(db).sections}

    await upload(db, archive(**{
        "Archive/Profile.csv": "Headline,Summary,Location,Profile Link\nAnalyst,New,Kochi,https://example.org/me",
        "Skills.csv": "Name\nPython",
    }), tasks)
    result = await upload(db, archive(**{"Profile.csv": "Headline,Summary\nResearcher,"}), tasks)
    assert result.sections_count == 1
    assert len(tasks.tasks) == 2
    profile = saved_profile(db)
    assert (profile.headline, profile.summary, profile.location) == ("Researcher", "New", "Kochi")
    assert profile.linkedin_url == "https://example.org/me"
    assert profile.raw_data["summary"] == "New"
    sections = {s.section_type: s for s in profile.sections}
    assert len(profile.sections) == 4
    assert sections["about"].id == original_ids["about"]
    assert sections["about"].ai_score is None
    assert sections["experience"].id == original_ids["experience"]
    assert sections["experience"].content["positions"][0]["title"] == "Local edit"
    assert sections["skills"].content["skills"] == [{"name": "Python"}]
    assert sections["headline"].content["location"] == "Kochi"


@pytest.mark.asyncio
async def test_first_import_and_edits_use_the_same_profile_fields(db):
    await upload(db, archive(**{"Profile.csv": "Headline,Summary,Location\nDev,Original,Kochi"}), BackgroundTasks())
    profile = saved_profile(db)
    assert (profile.headline, profile.summary, profile.location) == ("Dev", "Original", "Kochi")
    await update_profile(ProfileSectionUpdate(section_type="headline", content={
        "headline": "Analyst", "location": "Remote",
    }), db)
    await apply_suggestion(ApplySuggestionRequest(section_type="about", suggested_content="Edited"), db)
    updated = saved_profile(db)
    assert updated.raw_data["summary"] == updated.summary == "Edited"
    assert updated.raw_data["location"] == updated.location == "Remote"
    about = next(s for s in updated.sections if s.section_type == "about")
    assert about.content["summary"] == about.content["text"] == "Edited"


@pytest.mark.asyncio
async def test_large_extract_is_rejected_before_replacing_profile(db, monkeypatch):
    monkeypatch.setattr(linkedin_parser, "MAX_EXTRACTED_BYTES", 20)
    data = archive(**{"Profile.csv": "Headline\nDev", "Skills.csv": "Name\nPython"})
    with pytest.raises(HTTPException) as error:
        await upload(db, data, BackgroundTasks())
    assert error.value.status_code == 400
    assert db.session.scalars(select(UserProfile)).all() == []


@pytest.mark.asyncio
async def test_edit_preserves_profile_link_and_existing_section_title(db):
    data = archive(**{"Profile.csv": "Headline,Profile Link\nDeveloper,https://example.org/me"})
    await upload(db, data, BackgroundTasks())
    await update_profile(ProfileSectionUpdate(section_type="headline", content={"headline": "Analyst"}), db)
    profile = saved_profile(db)
    assert profile.sections[0].title == "Headline"
    assert profile.sections[0].content["linkedin_url"] == profile.linkedin_url == "https://example.org/me"


@pytest.mark.asyncio
async def test_apply_preserves_imported_skills_and_rejects_duplicate_suggestions(db):
    await upload(db, archive(**{"Skills.csv": "Name\nPython"}), BackgroundTasks())
    await apply_suggestion(ApplySuggestionRequest(
        section_type="skills", suggested_content=["python", {"name": "SQL"}],
    ), db)
    assert saved_profile(db).sections[0].content["skills"] == [{"name": "Python"}, {"name": "SQL"}]


@pytest.mark.asyncio
async def test_scores_distinguish_unmeasured_from_zero_and_omit_invented_metrics(db):
    db.add(UserProfile(raw_data={}, sections=[
        ProfileSection(section_type="headline", content={}, ai_score=None),
        ProfileSection(section_type="about", content={}, ai_score=0),
    ]))
    await db.commit()
    scores = await get_profile_scores(db)
    assert [(s.section_type, s.overall_score) for s in scores] == [("about", 0)]
    assert scores[0].impact_score is scores[0].keyword_score is scores[0].clarity_score is None
    assert scores[0].deductions == []


@pytest.mark.parametrize(("source", "expected"), [
    ("2025", "2025"), ("May 2025", "2025-05"), ("01/20/2025", "2025-01-20"), ("Present", "Present"),
])
def test_dates_keep_original_precision(source, expected):
    assert normalize_date(source) == expected


def test_portfolio_is_not_a_linkedin_profile():
    data = BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr("Profile.csv", "Headline,Websites\nStudent,https://example.org")
        z.writestr("Projects.csv", "Title,URL\nMy work,https://example.org")
    parsed = linkedin_parser.parse_zip(data.getvalue())
    assert not parsed["profile"]["linkedin_url"]
    assert parsed["projects"][0]["url"] == "https://example.org"


def test_corrupt_compression_is_handled_as_bad_input():
    data = BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("Skills.csv", "Name\nPython")
    raw = bytearray(data.getvalue())
    raw[30 + len("Skills.csv")] = 0xff
    with pytest.raises(ValueError):
        linkedin_parser.parse_zip(raw)
