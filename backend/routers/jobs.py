from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from schemas.jobs import JDKeywordResponse, JobListingResponse, JobSearchResult, JobTrendsResponse
from services.ats_service import ats_service
from services.market import measured_keywords, measured_trends, save_search

router = APIRouter()
Title = Annotated[str, Query(min_length=1, max_length=200, pattern=r"\S")]


@router.get("/search", response_model=list[JobListingResponse] | JobSearchResult)
async def search_jobs(
    title: Title,
    location: str | None = Query(None, max_length=200),
    limit: int = Query(30, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    include_details: bool = False,
):
    """Return only the current board matches. Include coverage and keywords on request."""
    title = title.strip()
    location = (location or "").strip() or None
    try:
        result = await ats_service.search_jobs(title=title, location=location, limit=limit)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(503, "The job board registry is unavailable or invalid.") from exc

    if not result.checked_boards and not result.failed_boards:
        raise HTTPException(503, "No job boards are configured.")
    try:
        report = await save_search(db, title, location, result)
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(503, "Could not save this job search.") from exc
    if not result.checked_boards:
        raise HTTPException(502, "All configured job boards failed. Retry later.")
    return report if include_details else report.jobs


@router.get("/keywords", response_model=list[JDKeywordResponse])
async def get_keywords(
    title: Title,
    is_technical: bool | None = None,
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    location: str | None = None,
):
    """Keywords from the latest search, optionally scoped to a location."""
    return await measured_keywords(db, title, location, is_technical, limit)


@router.get("/trends", response_model=JobTrendsResponse)
async def get_trends(
    title: Title,
    days: int = Query(30, ge=1, le=180),
    db: AsyncSession = Depends(get_db),
    location: str | None = None,
):
    return await measured_trends(db, title, location, days)
