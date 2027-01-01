import json

from agents.evidence import ask, check_numbers, verify_projects
from schemas.analysis import BulletRewrite, KeywordGap, SuggestionSetResponse


async def analyze(profile_data: dict, target_role: str, jd_keywords: list[str],
                  github_repos: list[dict] | None = None) -> SuggestionSetResponse:
    repos = github_repos or []
    data = await ask(
        "Review the LinkedIn profile for the target role. Estimate profile_score and section_scores "
        "(integers 0-100). Suggest three distinct headlines, an About draft in the candidate's own "
        "voice, edits to existing experience, relevant public projects, skills, next steps, "
        "a roadmap and post ideas. Omit sections without evidence. Never claim market trends or "
        "rankings. If job_keywords is empty, review only the profile and repositories. "
        "Use the following schema: " + json.dumps(SuggestionSetResponse.model_json_schema()),
        role=target_role, profile=profile_data, job_keywords=jd_keywords, public_repositories=repos,
    )
    review = SuggestionSetResponse.model_validate(data)
    verify_projects(review.recommended_projects_to_add, repos)
    source = json.dumps(profile_data, ensure_ascii=False)
    check_numbers([review.about_rewrite or "", *(h.headline for h in review.headline_alternatives)], source)
    for experience in review.experience_rewrites:
        check_numbers(experience.suggested_bullets + experience.impact_metrics, source)
    by_name = {repo["full_name"]: repo for repo in repos}
    for project in review.recommended_projects_to_add:
        check_numbers([project.description_snippet, project.title_for_linkedin],
                      source + "\n" + (by_name[project.repo_full_name].get("description") or ""))
    for option in review.headline_alternatives:
        option.char_count = len(option.headline)
    measured = {term.casefold() for term in jd_keywords}
    review.keyword_gaps = [
        KeywordGap(keyword=kw) for kw in review.industry_keywords if kw.casefold() in measured
    ]
    review.rewrites = []
    if review.about_rewrite:
        review.rewrites.append(BulletRewrite(suggested=review.about_rewrite, evidence_refs=["About Section"]))
    for entry in review.experience_rewrites:
        review.rewrites.extend(
            BulletRewrite(original=entry.original_snippet, suggested=bullet, evidence_refs=[entry.role_title])
            for bullet in entry.suggested_bullets
        )
    return review
