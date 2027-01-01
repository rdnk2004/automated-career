from agents.evidence import ask
from schemas.analysis import CareerScoreResponse


async def synthesize(profile: dict, repos: list[dict], jd_keywords: list[str],
                     target_role: str, resume_text: str) -> CareerScoreResponse:
    data = await ask(
        "Estimate LinkedIn fit, public portfolio relevance, and the supplied resume's "
        "alignment with this role and measured job keywords. Give an overall estimate. "
        "Use integers from 0 to 100. Return linkedin, github, resume, overall and "
        "weekly_actions (three actionable strings). Do not claim to know interview odds.",
        role=target_role, profile=profile, public_repositories=repos,
        resume=resume_text, job_keywords=jd_keywords,
    )
    return CareerScoreResponse.model_validate({
        key: data.get(key) for key in ("linkedin", "github", "resume", "overall", "weekly_actions")
    })
