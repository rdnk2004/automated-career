"""Select and describe the inputs to a career audit without guessing missing facts."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.github import GithubRepo
from models.profile import UserProfile
from models.resume import TargetedResume
from models.suggestions import CareerScoreSnapshot
from schemas.analysis import CareerScoreResponse, CareerMetricsResponse
from services.market import latest_sample


class MissingEvidence(ValueError):
    pass


async def role_resume(db: AsyncSession, role: str) -> TargetedResume:
    result = await db.execute(
        select(TargetedResume)
        .where(func.lower(func.trim(TargetedResume.target_role)) == role.lower())
        .order_by(TargetedResume.is_primary.desc(), TargetedResume.updated_at.desc())
        .limit(2)
    )
    choices = result.scalars().all()
    if not choices:
        raise MissingEvidence(f"Save a resume for {role}.")
    if len(choices) > 1 and (not choices[0].is_primary or choices[1].is_primary):
        raise MissingEvidence(f"Choose one primary resume for {role} in the vault.")
    if not choices[0].raw_text.strip():
        raise MissingEvidence(f"Add content to the selected resume for {role}.")
    return choices[0]


async def profile_context(db: AsyncSession) -> dict:
    row = (await db.execute(select(UserProfile))).scalars().first()
    if not row or not (row.sections or row.headline or row.summary):
        raise MissingEvidence("Import a LinkedIn profile before running the audit.")
    return {
        "headline": row.headline, "summary": row.summary, "location": row.location,
        "sections": [{"type": s.section_type, "content": s.content} for s in row.sections],
    }


async def public_projects(db: AsyncSession) -> list[dict]:
    result = await db.execute(
        select(GithubRepo).where(GithubRepo.is_private.is_(False))
        .order_by(GithubRepo.last_pushed_at.desc().nullslast(), GithubRepo.stars.desc()).limit(15)
    )
    return [
        {"name": r.name, "full_name": r.full_name, "language": r.language, "topics": r.topics,
         "description": r.description, "stars": r.stars} for r in result.scalars()
    ]


async def market_context(db: AsyncSession, role: str, location: str | None):
    sample = await latest_sample(db, role, location)
    if not sample or not sample.posting_ids or not sample.keywords:
        area = f" in {location}" if location else ""
        raise MissingEvidence(f"Search for {role}{area} and get matching job descriptions first.")
    return sample, [row["keyword"] for row in sample.keywords[:30]]


def sourced_scores(role: str | None):
    query = select(CareerScoreSnapshot).where(CareerScoreSnapshot.audit_context.is_not(None))
    if role:
        query = query.where(CareerScoreSnapshot.target_role == role.strip())
    return query.order_by(CareerScoreSnapshot.snapshotted_at.desc(), CareerScoreSnapshot.id.desc())


def describe_snapshot(row: CareerScoreSnapshot) -> CareerScoreResponse:
    context = row.audit_context
    return CareerScoreResponse(
        linkedin=row.linkedin_score, github=row.github_score, overall=row.overall_score,
        resume=row.resume_match_score, weekly_actions=context["weekly_actions"],
        snapshotted_at=row.snapshotted_at, resume_title=context["resume_title"],
        market_location=context["market_location"],
    )


async def metrics(db: AsyncSession, role: str | None) -> CareerMetricsResponse:
    latest = (await db.execute(sourced_scores(role).limit(1))).scalars().first()
    if not latest:
        return CareerMetricsResponse(
            target_role=role, current_overall=None, previous_overall=None, delta_7d=None,
            current_linkedin=None, current_github=None, current_resume=None, best_dimension="None",
        )
    # Compare the same role and market on the UTC date seven days before this snapshot.
    day = latest.snapshotted_at
    if day.tzinfo:
        day = day.astimezone(timezone.utc)
    start = (day - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
    candidates = await db.execute(sourced_scores(latest.target_role).where(
        CareerScoreSnapshot.snapshotted_at >= start,
        CareerScoreSnapshot.snapshotted_at < start + timedelta(days=1),
    ))
    previous = next((row.overall_score for row in candidates.scalars() if
                     row.audit_context["market_location"] == latest.audit_context["market_location"]), None)
    dims = {"LinkedIn": latest.linkedin_score, "GitHub Portfolio": latest.github_score,
            "Resume Match": latest.resume_match_score}
    return CareerMetricsResponse(
        current_overall=latest.overall_score, previous_overall=previous,
        delta_7d=latest.overall_score - previous if previous is not None else None,
        current_linkedin=latest.linkedin_score, current_github=latest.github_score,
        current_resume=latest.resume_match_score, best_dimension=max(dims, key=dims.get),
        target_role=latest.target_role, snapshotted_at=latest.snapshotted_at,
    )
