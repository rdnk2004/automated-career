import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch
from main import app
from agents.github_agent import _heuristic_evaluate_project, evaluate_portfolio_project, generate_readme
from services.github_service import github_service

client = TestClient(app)

def test_heuristic_project_evaluation():
    repo_data = {
        "name": "career-compass",
        "full_name": "rdnk2004/career-compass",
        "description": "AI Career OS",
        "language": "Python",
        "stars": 12,
        "has_readme": True,
    }
    file_tree = "main.py\nDockerfile\nrequirements.txt\ntests/test_app.py\n.github/workflows/ci.yml"
    result = _heuristic_evaluate_project(repo_data, file_tree)

    assert "resume_score" in result
    assert result["resume_score"] >= 85
    assert result["portfolio_tier"] == "Tier 1: Flagship Showcase"
    assert len(result["resume_bullets"]) == 3
    details = " ".join(result["resume_bullets"]).lower()
    assert "docker" in details and "test" in details and "github actions" in details
    assert "Docker" in result["key_technologies"]
    assert result["production_readiness"]["has_docker"] is True
    assert result["production_readiness"]["has_tests"] is True

def test_public_repo_fallback_headers():
    anon_headers = github_service.anon_headers
    assert "User-Agent" in anon_headers
    assert "Authorization" not in anon_headers


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", [RuntimeError("provider unavailable"), "   ", "```markdown\n```"])
async def test_readme_failure_never_publishes_a_fabricated_license_or_features(outcome):
    with patch("services.gemini_service.gemini_service.generate_async", side_effect=[outcome]):
        with pytest.raises((ValueError, RuntimeError)):
            await generate_readme({"name": "example"}, "main.py", "")


@pytest.mark.asyncio
async def test_generated_readme_preserves_closing_source_code_fence():
    markdown = "# Example\n\n```python\nprint('hello')\n```"
    with patch("services.gemini_service.gemini_service.generate_async", return_value=markdown):
        assert await generate_readme({"name": "example"}, "main.py", "") == markdown


@pytest.mark.asyncio
@pytest.mark.parametrize("response", ["{}", '{"resume_score": 75}', "invalid"])
async def test_incomplete_evaluation_does_not_invent_achievements(response):
    with patch("services.gemini_service.gemini_service.generate_async", return_value=response):
        result = await evaluate_portfolio_project({}, "latest.txt\npackage.json\n.github/ISSUE_TEMPLATE.md", "")
    assert result["resume_bullets"] == []
    assert result["resume_score"] == 0
    assert result["key_technologies"] == []
    assert result["production_readiness"]["has_tests"] is False
    assert result["production_readiness"]["has_ci_cd"] is False
    assert result["production_readiness"]["code_quality_rating"] == "Not assessed"
    assert "heuristic" in result["recommendation_reason"].lower()


@pytest.mark.asyncio
async def test_evaluation_preserves_an_explicit_zero_and_no_default_bullets():
    response = """{
        "resume_score": 0,
        "portfolio_tier": "Tier 3: Utility",
        "key_technologies": [],
        "architecture_summary": "No code found.",
        "resume_bullets": [],
        "recommendation_reason": "Include sources.",
        "production_readiness": {}
    }"""
    with patch("services.gemini_service.gemini_service.generate_async", return_value=response):
        result = await evaluate_portfolio_project({}, "README.md", "")
    assert result["resume_score"] == 0
    assert result["resume_bullets"] == []

@pytest.mark.asyncio
async def test_evaluate_portfolio_agent_mock():
    with patch("services.gemini_service.gemini_service.generate_async", new_callable=AsyncMock) as mock_gemini:
        mock_gemini.return_value = """
        {
          "resume_score": 92,
          "portfolio_tier": "Tier 1: Flagship Showcase",
          "key_technologies": ["Python", "FastAPI", "React"],
          "architecture_summary": "Full-stack career engine with async pipelines.",
          "resume_bullets": ["Built async backend.", "Optimized queries.", "Designed UI."],
          "recommendation_reason": "High architectural impact.",
          "production_readiness": {"has_tests": true, "has_docker": true}
        }
        """
        res = await evaluate_portfolio_project(
            repo_data={"name": "test-repo", "language": "Python"},
            file_tree="main.py\nrequirements.txt",
            sample_code="import fastapi"
        )
        assert res["resume_score"] == 92
        assert res["portfolio_tier"] == "Tier 1: Flagship Showcase"
        assert len(res["resume_bullets"]) == 3
