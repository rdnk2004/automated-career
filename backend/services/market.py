"""Measurements are per search. Never use unverified legacy keyword aggregates."""

from datetime import datetime, timedelta, timezone
from uuid import uuid5

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models.jobs import JobListing, JobMarketSample
from schemas.jobs import JDKeywordResponse, JobSearchResult, JobTrendsResponse, TrendKeywordItem
from services.ats_service import BoardSearch
from services.indeed_service import indeed_service


def _keyword_rows(sample: JobMarketSample, is_technical: bool | None, limit: int) -> list[JDKeywordResponse]:
    selected = [item for item in sample.keywords if is_technical is None or item["is_technical"] == is_technical]
    return [
        JDKeywordResponse(
            id=uuid5(sample.id, item["keyword"]), target_role=sample.target_role,
            last_seen_at=sample.checked_at, **item,
        )
        for item in selected[:limit]
    ]


async def save_search(db: AsyncSession, title: str, location: str | None, result: BoardSearch) -> JobSearchResult:
    """Persist the current batch atomically, including an empty or incomplete observation."""
    checked_at = datetime.now(timezone.utc)
    rows = [{**job, "target_role": title, "fetched_at": checked_at} for job in result.jobs]
    stored = {}
    if rows:
        # Stable lock order for overlapping interactive and scheduled refreshes.
        stmt = insert(JobListing).values(sorted(rows, key=lambda row: row["indeed_id"]))
        upsert = stmt.on_conflict_do_update(
            index_elements=[JobListing.indeed_id],
            set_={key: stmt.excluded[key] for key in rows[0] if key != "indeed_id"},
        ).returning(JobListing).execution_options(populate_existing=True)
        stored = {job.indeed_id: job for job in (await db.execute(upsert)).scalars()}

    descriptions = [row["description"] for row in rows]
    sample = JobMarketSample(
        target_role=title.casefold(), location=(location or "").casefold(), checked_at=checked_at,
        boards=sorted(result.board_ids),
        complete=not result.failed_boards and not result.truncated and all(descriptions),
        posting_ids=[row["indeed_id"] for row in rows],
        keywords=indeed_service.extract_keywords(descriptions),
    )
    db.add(sample)
    await db.commit()
    return JobSearchResult(
        jobs=[stored[key] for key in sample.posting_ids], checked_at=checked_at,
        keywords=_keyword_rows(sample, None, 50),
        checked_boards=result.checked_boards, failed_boards=result.failed_boards, truncated=result.truncated,
    )


async def latest_sample(db: AsyncSession, title: str, location: str | None) -> JobMarketSample | None:
    query = select(JobMarketSample).where(JobMarketSample.target_role == title.strip().casefold())
    if location is not None:
        query = query.where(JobMarketSample.location == location.strip().casefold())
    result = await db.execute(query.order_by(JobMarketSample.checked_at.desc()).limit(1))
    return result.scalars().first()


async def measured_keywords(
    db: AsyncSession, title: str, location: str | None, is_technical: bool | None, limit: int,
) -> list[JDKeywordResponse]:
    sample = await latest_sample(db, title, location)
    return _keyword_rows(sample, is_technical, limit) if sample else []


async def get_market_keywords(
    db: AsyncSession, title: str, limit: int = 30, location: str | None = None,
) -> list[str]:
    """AI input comes only from the latest measured sample for the requested role."""
    keywords = await measured_keywords(db, title, location, None, limit)
    return [kw.keyword for kw in keywords]


async def measured_trends(
    db: AsyncSession, title: str, location: str | None, days: int,
) -> JobTrendsResponse:
    """Compare posting counts on two observed days with the same search and complete coverage."""
    report = JobTrendsResponse(target_role=title, days=days, total_analyzed=0, rising=[], stable=[], falling=[])
    latest = await latest_sample(db, title, location)
    if not latest or not latest.complete:
        return report

    report.current_at = latest.checked_at
    # Compare the prior UTC calendar day to tolerate scheduling jitter.
    start = (latest.checked_at - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    result = await db.execute(
        select(JobMarketSample).where(
            JobMarketSample.target_role == latest.target_role,
            JobMarketSample.location == latest.location,
            JobMarketSample.complete.is_(True),
            JobMarketSample.checked_at >= start,
            JobMarketSample.checked_at < start + timedelta(days=1),
        ).order_by(JobMarketSample.checked_at.desc())
    )
    prior = next((row for row in result.scalars() if row.boards == latest.boards), None)
    if not prior:
        return report

    report.previous_at = prior.checked_at
    before = {kw["keyword"]: kw for kw in prior.keywords}
    now = {kw["keyword"]: kw for kw in latest.keywords}
    terms = before.keys() | now.keys()
    report.total_analyzed = len(terms)
    for term in sorted(terms):
        old = before.get(term, {}).get("frequency", 0)
        new = now.get(term, {}).get("frequency", 0)
        status = "rising" if new > old else "falling" if new < old else "stable"
        getattr(report, status).append(TrendKeywordItem(
            keyword=term, current_frequency=new, previous_frequency=old, status=status,
            velocity_percent=round((new - old) / old * 100, 1) if old else None,
            is_technical=(now.get(term) or before[term])["is_technical"],
        ))
    return report
