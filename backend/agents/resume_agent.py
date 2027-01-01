import json

from agents.evidence import ask, check_numbers, verify_projects
from schemas.analysis import ResumeDestroyerResponse


async def analyze(resume_text: str, target_role: str, jd_keywords: list[str],
                  github_repos: list[dict]) -> ResumeDestroyerResponse:
    """Review the supplied document. Keep suggestions separate from exportable text."""
    data = await ask(
        "Review this resume for the requested role. Estimate match_score (0-100) using the supplied "
        "job keywords and evaluate vague claims in each section (bs_factor and overall_bs_factor "
        "from 1 to 10, higher means less specific). Explain weaknesses, flag formatting problems, "
        "and propose concrete edits in the candidate's voice. Preserve the precision of dates "
        "and numbers. Use only verified outcomes. Suggest relevant projects if supported. "
        "Include a qualitative competitive_analysis without market rankings or invented statistics. "
        "Return a JSON object using this schema: " + json.dumps(ResumeDestroyerResponse.model_json_schema()),
        role=target_role, resume=resume_text, job_keywords=jd_keywords, public_repositories=github_repos,
    )
    gaps = data.get("gap_keywords", [])
    if not isinstance(gaps, list):
        raise ValueError("Expected a list of missing keywords")
    data["gap_keywords"] = [{"keyword": gap} if isinstance(gap, str) else gap for gap in gaps]
    audit = ResumeDestroyerResponse.model_validate(data)
    sources = {r["full_name"]: r for r in github_repos}
    verify_projects(audit.recommended_projects, github_repos)
    for project in audit.recommended_projects:
        project.html_url = f"https://github.com/{project.repo_full_name}"
        project.stars = sources[project.repo_full_name].get("stars") or 0
        check_numbers(project.suggested_bullets, resume_text + "\n" + (sources[project.repo_full_name].get("description") or ""))
    for rewrite in audit.bullet_rewrites:
        check_numbers([rewrite.suggested], resume_text)
        if any(ref not in sources for ref in rewrite.evidence_refs or []):
            raise ValueError("Unrecognized evidence reference")
    audit.evidence_refs = [project.repo_full_name for project in audit.recommended_projects]
    observed = {kw.casefold() for kw in jd_keywords}
    audit.gap_keywords = [gap for gap in audit.gap_keywords if gap.keyword.casefold() in observed]
    for gap in audit.gap_keywords:
        gap.frequency = None
    return audit
