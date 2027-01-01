from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from typing import List
from datetime import datetime, timezone
import httpx
import logging

from database import get_db
from models.profile import UserProfile, ProfileSection
from models.suggestions import SuggestionLog
from schemas.profile import (
    UserProfileResponse,
    ProfileSectionUpdate,
    ProfileSectionResponse,
    LinkedInImportResponse,
    ApplySuggestionRequest,
    ApplySuggestionResponse,
    SectionScoreBreakdown,
)
from config import settings
from services.linkedin_parser import parse_zip, to_profile_sections

logger = logging.getLogger("career_os")
router = APIRouter()


def _sync_section(profile: UserProfile, section: ProfileSection) -> None:
    """Keep all views of editable profile fields consistent after a change."""
    section.ai_score = None
    section.scored_at = None
    content = section.content
    fields = {}
    if section.section_type == "headline":
        fields = {key: content[key] for key in ("headline", "location", "linkedin_url") if key in content}
    elif section.section_type in ("about", "summary"):
        summary = content.get("summary", content.get("text", ""))
        section.content = {**content, "summary": summary, "text": summary}
        fields = {"summary": summary}

    if fields:
        profile.raw_data = {**profile.raw_data, **fields}
        for key, value in fields.items():
            setattr(profile, key, value)


@router.get("/", response_model=UserProfileResponse)
async def get_profile(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(UserProfile).options(selectinload(UserProfile.sections)))
    profile = result.scalars().first()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


@router.put("/", response_model=ProfileSectionResponse)
async def update_profile(section: ProfileSectionUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(UserProfile).with_for_update())
    profile = result.scalars().first()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")

    db_section = next((s for s in profile.sections if s.section_type == section.section_type), None)
    if db_section:
        if section.title is not None:
            db_section.title = section.title
        db_section.content = {**db_section.content, **section.content}
    else:
        db_section = ProfileSection(
            profile_id=profile.id,
            section_type=section.section_type,
            title=section.title,
            content=section.content,
        )
        db.add(db_section)

    _sync_section(profile, db_section)
    await db.commit()
    await db.refresh(db_section)
    return db_section


@router.post("/apply-suggestion", response_model=ApplySuggestionResponse)
async def apply_suggestion(req: ApplySuggestionRequest, db: AsyncSession = Depends(get_db)):
    """
    Atomically apply an AI suggestion to the candidate's profile section,
    sync top-level profile attributes, and mark suggestion_log as applied.
    """
    profile_res = await db.execute(select(UserProfile).with_for_update())
    profile = profile_res.scalars().first()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found. Import your LinkedIn data first.")

    res_sec = await db.execute(
        select(ProfileSection).where(
            (ProfileSection.profile_id == profile.id) & (ProfileSection.section_type == req.section_type)
        )
    )
    section = res_sec.scalars().first()

    # If section doesn't exist, create it
    if not section:
        section = ProfileSection(
            profile_id=profile.id,
            section_type=req.section_type,
            title=req.title or req.section_type.capitalize(),
            content={},
        )
        db.add(section)

    current_content = dict(section.content or {})
    suggested = req.suggested_content

    # Intelligently merge based on section type
    if req.section_type == "headline":
        headline_text = suggested if isinstance(suggested, str) else str(suggested.get("headline", suggested))
        current_content["headline"] = headline_text
    elif req.section_type in ["about", "summary"]:
        summary_text = suggested if isinstance(suggested, str) else str(suggested.get("summary", suggested))
        current_content["summary"] = summary_text
    elif req.section_type == "skills":
        # Imports use {"name": ...}, while the editor may supply plain strings.
        skills = list(current_content.get("skills", []))
        names = {
            str(item.get("name", "") if isinstance(item, dict) else item).strip().casefold()
            for item in skills
        }
        for item in suggested if isinstance(suggested, list) else [suggested]:
            name = item.get("name") if isinstance(item, dict) else item
            if not isinstance(name, str) or not name.strip():
                raise HTTPException(status_code=422, detail="Each skill needs a name.")
            key = name.strip().casefold()
            if key not in names:
                skills.append(item)
                names.add(key)
        current_content["skills"] = skills
    elif req.section_type == "experience":
        # Experience rewrites or bullet appends
        if isinstance(suggested, list):
            current_content["positions"] = suggested
        elif isinstance(suggested, dict):
            positions = list(current_content.get("positions", []))
            positions.insert(0, suggested)
            current_content["positions"] = positions
        else:
            # Bullet point suggestion
            current_content["latest_suggestion"] = str(suggested)
    else:
        if isinstance(suggested, dict):
            current_content.update(suggested)
        else:
            current_content["value"] = suggested

    section.content = current_content
    _sync_section(profile, section)
    if req.title:
        section.title = req.title

    # Mark suggestion as applied in audit log if ID provided
    if req.suggestion_id:
        res_log = await db.execute(select(SuggestionLog).where(SuggestionLog.id == req.suggestion_id))
        sug_log = res_log.scalars().first()
        if sug_log:
            sug_log.was_applied = True
            sug_log.applied_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(section)

    return ApplySuggestionResponse(
        applied=True,
        section_type=req.section_type,
        updated_section=ProfileSectionResponse.model_validate(section),
        message=f"Successfully applied AI suggestion to {req.section_type} section",
    )


@router.get("/scores", response_model=List[SectionScoreBreakdown])
async def get_profile_scores(db: AsyncSession = Depends(get_db)):
    """Return stored scores only. There are no measured sub-scores yet."""
    result = await db.execute(select(UserProfile).options(selectinload(UserProfile.sections)))
    profile = result.scalars().first()
    if not profile:
        return []
    return [
        SectionScoreBreakdown(section_type=sec.section_type, title=sec.title, overall_score=sec.ai_score)
        for sec in profile.sections if sec.ai_score is not None
    ]


async def trigger_n8n_webhook():
    webhook_url = f"{settings.n8n_webhook_url}/webhook/linkedin-imported"
    try:
        async with httpx.AsyncClient() as client:
            await client.post(webhook_url, json={"event": "profile_imported", "source": "career_os"})
            logger.info(f"Successfully triggered n8n webhook at {webhook_url}")
    except Exception as e:
        logger.error(f"Failed to trigger n8n webhook: {e}")


@router.post("/import", response_model=LinkedInImportResponse)
async def import_profile(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    max_upload_size = 10 * 1024 * 1024
    content = await file.read(max_upload_size + 1)
    if len(content) > max_upload_size:
        raise HTTPException(status_code=413, detail="File too large. Maximum size is 10MB.")

    try:
        sections_data = to_profile_sections(parse_zip(content))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid LinkedIn export. Check the ZIP and CSV files.") from exc
    if not sections_data:
        raise HTTPException(status_code=400, detail="The archive contains no supported LinkedIn profile data.")

    # A LinkedIn export can be a subset. Only replace supplied, validated sections.
    result = await db.execute(select(UserProfile).with_for_update())
    profile = result.scalars().first()
    if not profile:
        profile = UserProfile(raw_data={}, sections=[])
        db.add(profile)
    existing = {section.section_type: section for section in profile.sections}
    for data in sections_data:
        section = existing.get(data["section_type"])
        if section is None:
            section = ProfileSection(**data)
            profile.sections.append(section)
        else:
            section.content = {**section.content, **data["content"]}
        _sync_section(profile, section)

    await db.commit()

    # Trigger linkedin_trigger webhook in the background
    background_tasks.add_task(trigger_n8n_webhook)

    return LinkedInImportResponse(imported=True, sections_count=len(sections_data))
