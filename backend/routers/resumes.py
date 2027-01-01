import logging
from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, HTTPException, Depends, Request, Query, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, update

from database import get_db
from models.resume import TargetedResume
from models.github import GithubRepo, RepoScan
from services.career import market_context, MissingEvidence
from agents.evidence import EvidenceTooLong
from models.suggestions import SuggestionLog
from schemas.analysis import (
    TargetedResumeCreate,
    TargetedResumeUpdate,
    TargetedResumeResponse,
    ResumeDestroyerResponse,
)
from agents.resume_agent import analyze as analyze_resume_agent
from services.resume_parser_service import resume_parser_service
from limiter import limiter

logger = logging.getLogger("career_os")
router = APIRouter()


@router.get("", response_model=List[TargetedResumeResponse])
async def list_resumes(
    target_role: Optional[str] = Query(None, description="Filter by target job role"),
    db: AsyncSession = Depends(get_db),
):
    """
    List all stored targeted resumes, optionally filtered by target role.
    """
    query = select(TargetedResume).order_by(
        TargetedResume.is_primary.desc(),
        TargetedResume.updated_at.desc()
    )
    if target_role:
        query = query.where(TargetedResume.target_role.ilike(f"%{target_role.strip()}%"))

    result = await db.execute(query)
    resumes = result.scalars().all()
    return resumes


@router.post("", response_model=TargetedResumeResponse, status_code=201)
async def create_resume(
    req: TargetedResumeCreate,
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new targeted resume for a specific job role.
    """
    if req.is_primary:
        # Unset other primary resumes for this target role
        await db.execute(
            update(TargetedResume)
            .where(func.lower(func.trim(TargetedResume.target_role)) == req.target_role.strip().lower())
            .values(is_primary=False)
        )

    resume = TargetedResume(
        title=req.title.strip(),
        target_role=req.target_role.strip(),
        raw_text=req.raw_text.strip(),
        parsed_data=req.parsed_data,
        is_primary=bool(req.is_primary),
    )
    db.add(resume)
    await db.commit()
    await db.refresh(resume)
    return resume


@router.post("/upload", response_model=TargetedResumeResponse, status_code=201)
@limiter.limit("10/minute")
async def upload_resume(
    request: Request,
    file: UploadFile = File(...),
    target_role: Optional[str] = Form(None),
    title: Optional[str] = Form(None),
    is_primary: Optional[bool] = Form(False),
    db: AsyncSession = Depends(get_db),
):
    """
    Ingest binary PDF, extract layout-aware text, parse via Gemini, and store as a targeted resume.
    """
    filename = file.filename or "resume.pdf"
    if not (filename.lower().endswith(".pdf") or filename.lower().endswith(".txt") or filename.lower().endswith(".md")):
        raise HTTPException(status_code=400, detail="Only .pdf, .txt, and .md resume files are supported")

    content = await file.read()
    MAX_SIZE = 10 * 1024 * 1024  # 10MB
    if len(content) > MAX_SIZE:
        raise HTTPException(status_code=413, detail="File too large. Maximum size is 10MB.")

    try:
        parsed = await resume_parser_service.parse_resume(content, filename, target_role)
    except Exception as e:
        logger.error(f"Failed to parse resume {filename}: {e}")
        raise HTTPException(status_code=500, detail=f"Resume parsing failed: {e}")

    final_role = target_role.strip() if target_role and target_role.strip() else parsed.get("detected_role", "AI Engineer")
    clean_title = title.strip() if title and title.strip() else f"{final_role} - {filename.replace('.pdf', '').replace('.txt', '').replace('.md', '')}"

    if is_primary:
        await db.execute(
            update(TargetedResume)
            .where(func.lower(func.trim(TargetedResume.target_role)) == final_role.strip().lower())
            .values(is_primary=False)
        )

    resume = TargetedResume(
        title=clean_title,
        target_role=final_role,
        raw_text=parsed.get("raw_text", "").strip(),
        parsed_data=parsed,
        is_primary=bool(is_primary),
    )
    db.add(resume)
    await db.commit()
    await db.refresh(resume)
    return resume


@router.get("/{resume_id}", response_model=TargetedResumeResponse)
async def get_resume(
    resume_id: UUID,
    db: AsyncSession = Depends(get_db),
):
    """
    Fetch a single targeted resume by UUID.
    """
    result = await db.execute(select(TargetedResume).where(TargetedResume.id == resume_id))
    resume = result.scalars().first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    return resume


@router.put("/{resume_id}", response_model=TargetedResumeResponse)
async def update_resume(
    resume_id: UUID,
    req: TargetedResumeUpdate,
    db: AsyncSession = Depends(get_db),
):
    """
    Update content, target role, or title of an existing resume.
    """
    result = await db.execute(select(TargetedResume).where(TargetedResume.id == resume_id))
    resume = result.scalars().first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")

    if ((req.raw_text is not None and req.raw_text.strip() != resume.raw_text) or
            (req.target_role is not None and req.target_role.strip() != resume.target_role)):
        resume.last_analysis = resume.match_score = resume.bs_factor = None
        resume.parsed_data = None

    if req.title is not None:
        resume.title = req.title.strip()
    if req.target_role is not None:
        resume.target_role = req.target_role.strip()
    if req.raw_text is not None:
        resume.raw_text = req.raw_text.strip()
    if req.parsed_data is not None:
        resume.parsed_data = req.parsed_data
    if req.is_primary is not None or (req.target_role is not None and resume.is_primary):
        if req.is_primary is not False:
            await db.execute(
                update(TargetedResume)
                .where(func.lower(func.trim(TargetedResume.target_role)) == resume.target_role.strip().lower())
                .where(TargetedResume.id != resume.id)
                .values(is_primary=False)
            )
        resume.is_primary = req.is_primary is not False

    await db.commit()
    await db.refresh(resume)
    return resume


@router.delete("/{resume_id}")
async def delete_resume(
    resume_id: UUID,
    db: AsyncSession = Depends(get_db),
):
    """
    Delete a stored targeted resume.
    """
    result = await db.execute(select(TargetedResume).where(TargetedResume.id == resume_id))
    resume = result.scalars().first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")

    await db.delete(resume)
    await db.commit()
    return {"deleted": True, "id": str(resume_id)}


@router.post("/{resume_id}/set-primary", response_model=TargetedResumeResponse)
async def set_primary_resume(
    resume_id: UUID,
    db: AsyncSession = Depends(get_db),
):
    """
    Mark this resume as primary default for its target role.
    """
    result = await db.execute(select(TargetedResume).where(TargetedResume.id == resume_id))
    resume = result.scalars().first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")

    await db.execute(
        update(TargetedResume)
        .where(func.lower(func.trim(TargetedResume.target_role)) == resume.target_role.strip().lower())
        .where(TargetedResume.id != resume.id)
        .values(is_primary=False)
    )
    resume.is_primary = True
    await db.commit()
    await db.refresh(resume)
    return resume


@router.post("/{resume_id}/destroyer", response_model=ResumeDestroyerResponse)
@limiter.limit("5/minute")
async def review_resume_with_destroyer(
    request: Request,
    resume_id: UUID,
    location: str | None = Query(None, max_length=200),
    db: AsyncSession = Depends(get_db),
):
    """
    Execute 'The Resume Destroyer' review on this stored targeted resume.
    Saves analysis score, BS factor, and project recommendations to resume history.
    """
    result = await db.execute(select(TargetedResume).where(TargetedResume.id == resume_id))
    resume = result.scalars().first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")

    if not resume.raw_text.strip():
        raise HTTPException(422, "Add resume content before requesting a review.")
    try:
        sample, jd_keywords = await market_context(db, resume.target_role, location)
    except MissingEvidence as exc:
        raise HTTPException(422, str(exc)) from exc

    # Fetch public & collaborated repositories with scan evaluations
    res_repos = await db.execute(
        select(GithubRepo)
        .where(GithubRepo.is_private == False)
        .order_by(GithubRepo.stars.desc(), GithubRepo.last_pushed_at.desc().nullslast())
        .limit(15)
    )
    db_repos = res_repos.scalars().all()
    repo_ids = [r.id for r in db_repos]

    scans_map = {}
    if repo_ids:
        scans_res = await db.execute(
            select(RepoScan).where(RepoScan.repo_id.in_(repo_ids)).order_by(RepoScan.scanned_at.desc())
        )
        for s in scans_res.scalars().all():
            if s.repo_id not in scans_map:
                scans_map[s.repo_id] = s

    repos_context = []
    for r in db_repos:
        scan = scans_map.get(r.id)
        repos_context.append({
            "name": r.name,
            "full_name": r.full_name,
            "description": r.description,
            "language": r.language,
            "stars": r.stars,
            "key_technologies": scan.key_technologies if scan else [],
            "architecture_summary": scan.architecture_summary if scan else "",
        })

    try:
        audit = await analyze_resume_agent(
            resume_text=resume.raw_text,
            target_role=resume.target_role,
            jd_keywords=jd_keywords,
            github_repos=repos_context
        )
    except EvidenceTooLong as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, "Resume review unavailable. No new score was saved.") from exc

    # Reject a late answer if the user saved a new version while the model was working.
    saved = await db.execute(
        update(TargetedResume)
        .where(TargetedResume.id == resume_id, TargetedResume.raw_text == resume.raw_text,
               TargetedResume.target_role == resume.target_role)
        .values(match_score=audit.match_score, bs_factor=audit.overall_bs_factor,
                last_analysis={**audit.model_dump(), "market_sample_id": str(sample.id),
                               "market_location": sample.location, "checked_at": sample.checked_at.isoformat()})
    )
    if not saved.rowcount:
        await db.rollback()
        raise HTTPException(409, "Resume changed during analysis. Retry with the saved text.")
    db.add(SuggestionLog(
        suggestion_type="resume_destroyer",
        context={"resume_id": str(resume_id), "target_role": resume.target_role,
                 "market_sample_id": str(sample.id)},
        suggestion=audit.model_dump_json(),
    ))
    await db.commit()
    return audit
