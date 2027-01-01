import logging
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, HTTPException, Depends, Request, Response, Query, UploadFile, File, Form
from limiter import limiter
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Dict, Any, Optional

from database import get_db
from agents.evidence import EvidenceTooLong
from services.career import (
    MissingEvidence, describe_snapshot, market_context, metrics, profile_context,
    public_projects, role_resume, sourced_scores,
)
from services.market import get_market_keywords
from models.suggestions import SuggestionLog, CareerScoreSnapshot
from schemas.analysis import (
    SuggestionSetResponse,
    CareerScoreResponse,
    ResumeDestroyerResponse,
    ScoreSnapshotItem,
    CareerScoreHistoryResponse,
    CareerMetricsResponse,
    ParsedResumeResponse,
)

from agents.linkedin_agent import analyze as analyze_linkedin_agent
from agents.resume_agent import analyze as analyze_resume_agent
from agents.synthesis_agent import synthesize as synthesize_agent
from services.pdf_service import pdf_export_service
from services.resume_parser_service import resume_parser_service

from pydantic import BaseModel, Field

logger = logging.getLogger("career_os")
router = APIRouter()

# --- Request schemas with validation ---

class LinkedInAnalysisRequest(BaseModel):
    location: str | None = Field(None, max_length=200)
    target_role: str = Field(..., min_length=1, max_length=200, pattern=r"\S")

class ResumeAnalysisRequest(LinkedInAnalysisRequest):
    resume_text: str = Field(..., min_length=10, max_length=50_000, pattern=r"\S")

class ResumeExportPDFRequest(BaseModel):
    raw_text: str | None = Field(None, max_length=100_000, pattern=r"\S")
    name: Optional[str] = "Candidate"
    target_role: str = Field(..., min_length=1, max_length=200, pattern=r"\S")
    contact: Optional[Dict[str, Optional[str]]] = Field(default_factory=dict)
    summary: Optional[str] = ""
    experience: Optional[List[Dict[str, Any]]] = Field(default_factory=list)
    skills: Optional[List[str]] = Field(default_factory=list)
    education: Optional[List[Dict[str, Any]]] = Field(default_factory=list)
    certifications: Optional[List[str]] = Field(default_factory=list)

class SynthesisRequest(LinkedInAnalysisRequest):
    pass


async def save_suggestion_log(db: AsyncSession, suggestion_type: str, context: dict, suggestion: str):
    log = SuggestionLog(
        suggestion_type=suggestion_type,
        context=context,
        suggestion=suggestion
    )
    db.add(log)
    try:
        await db.commit()
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to save suggestion log: {e}")


@router.post("/linkedin", response_model=SuggestionSetResponse)
@limiter.limit("5/minute")
async def analyze_linkedin(request: Request, req: LinkedInAnalysisRequest, db: AsyncSession = Depends(get_db)):
    role = req.target_role.strip()
    try:
        profile = await profile_context(db)
        keywords = await get_market_keywords(db, role, location=req.location)
        projects = await public_projects(db)
        review = await analyze_linkedin_agent(profile, role, keywords, projects)
    except (MissingEvidence, EvidenceTooLong) as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, "LinkedIn review unavailable. Retry the analysis.") from exc
    await save_suggestion_log(db, "linkedin", {"target_role": role}, review.model_dump_json())
    return review


@router.post("/resume", response_model=ResumeDestroyerResponse)
@limiter.limit("5/minute")
async def analyze_resume(request: Request, req: ResumeAnalysisRequest, db: AsyncSession = Depends(get_db)):
    role = req.target_role.strip()
    try:
        sample, keywords = await market_context(db, role, req.location)
        projects = await public_projects(db)
        review = await analyze_resume_agent(req.resume_text, role, keywords, projects)
    except (MissingEvidence, EvidenceTooLong) as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, "Resume review unavailable. Retry the analysis.") from exc
    await save_suggestion_log(db, "resume", {"target_role": role, "market_sample_id": str(sample.id)},
                              review.model_dump_json())
    return review


@router.post("/resume/upload", response_model=ParsedResumeResponse)
@limiter.limit("10/minute")
async def upload_and_parse_resume(
    request: Request,
    file: UploadFile = File(...),
    target_role: Optional[str] = Form(None)
):
    """
    Ingest binary PDF/TXT resume, extract text, and parse into structured ATS resume sections.
    """
    filename = file.filename or "resume.pdf"
    if not (filename.lower().endswith(".pdf") or filename.lower().endswith(".txt")):
        raise HTTPException(status_code=400, detail="Only .pdf and .txt resume files are supported")

    content = await file.read()
    MAX_SIZE = 10 * 1024 * 1024  # 10MB
    if len(content) > MAX_SIZE:
        raise HTTPException(status_code=413, detail="File too large. Maximum size is 10MB.")

    try:
        parsed = await resume_parser_service.parse_resume(content, filename, target_role)
        return ParsedResumeResponse.model_validate(parsed)
    except Exception as e:
        logger.error(f"Failed to parse resume {filename}: {e}")
        raise HTTPException(status_code=500, detail=f"Resume parsing failed: {e}")


@router.post("/resume/export-pdf")
@limiter.limit("10/minute")
async def export_resume_pdf(request: Request, req: ResumeExportPDFRequest):
    try:
        pdf_bytes = pdf_export_service.generate_resume_pdf(req.model_dump())
    except Exception as e:
        logger.error(f"Failed to generate ATS PDF: {e}")
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {e}")

    safe_name = (req.name or "Candidate").replace(" ", "_")
    filename = f"{safe_name}_ATS_Resume.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
        }
    )


@router.post("/synthesis", response_model=CareerScoreResponse)
@limiter.limit("5/minute")
async def analyze_synthesis(request: Request, req: SynthesisRequest, db: AsyncSession = Depends(get_db)):
    role = req.target_role.strip()
    try:
        cv = await role_resume(db, role)
        profile = await profile_context(db)
        projects = await public_projects(db)
        if not projects:
            raise MissingEvidence("Sync public repositories before running the audit.")
        sample, keywords = await market_context(db, role, req.location)
        score = await synthesize_agent(profile, projects, keywords, role, cv.raw_text)
    except (MissingEvidence, EvidenceTooLong) as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(502, "Career audit unavailable. No new estimate was saved.") from exc

    context = {
        "resume_id": str(cv.id), "resume_title": cv.title, "resume_updated_at": cv.updated_at.isoformat(),
        "market_sample_id": str(sample.id), "market_location": sample.location,
        "weekly_actions": score.weekly_actions,
    }
    snapshot = CareerScoreSnapshot(
        linkedin_score=score.linkedin, github_score=score.github, resume_match_score=score.resume,
        overall_score=score.overall, target_role=role, audit_context=context,
        snapshotted_at=datetime.now(timezone.utc),
    )
    db.add(snapshot)
    db.add(SuggestionLog(suggestion_type="synthesis", context={"target_role": role, **context},
                         suggestion=score.model_dump_json()))
    # Log and snapshot must succeed together before clients display a saved audit.
    await db.commit()
    await db.refresh(snapshot)
    return describe_snapshot(snapshot)


@router.get("/latest", response_model=CareerScoreResponse | None)
async def latest_score(target_role: str, db: AsyncSession = Depends(get_db)):
    row = (await db.execute(sourced_scores(target_role).limit(1))).scalars().first()
    return describe_snapshot(row) if row else None


@router.get("/history", response_model=CareerScoreHistoryResponse)
async def get_score_history(
    target_role: Optional[str] = Query(None, description="Filter snapshots by target role"),
    days: int = Query(30, ge=1, le=365, description="Number of days of history"),
    limit: int = Query(50, ge=1, le=200, description="Max snapshots to return"),
    db: AsyncSession = Depends(get_db)
):
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    
    query = sourced_scores(target_role).where(CareerScoreSnapshot.snapshotted_at >= cutoff).limit(limit)
    result = await db.execute(query)
    snapshots = [ScoreSnapshotItem.model_validate(row) for row in reversed(result.scalars().all())]

    return CareerScoreHistoryResponse(
        target_role=target_role,
        timeframe_days=days,
        total_snapshots=len(snapshots),
        snapshots=snapshots
    )


@router.get("/metrics", response_model=CareerMetricsResponse)
async def get_career_metrics(
    target_role: Optional[str] = Query(None, description="Target career role"),
    db: AsyncSession = Depends(get_db)
):
    return await metrics(db, target_role)
