import json
import httpx
import logging
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete

from database import get_db
from models.settings import AppSettings
from models.suggestions import CareerScoreSnapshot, SuggestionLog
from schemas.settings import (
    SettingsUpdate,
    SettingsResponse,
    N8nStatusResponse,
    SystemResetRequest,
    SystemResetResponse,
)
from config import settings as env_settings
from services.ats_service import ats_service
from services.task_manager import task_manager

logger = logging.getLogger("career_os")
router = APIRouter()

# Bundled import templates. Activation is managed by n8n and is unknown here.
WORKFLOW_TEMPLATES = {
    "nightly_github_sync": {"name": "GitHub nightly sync", "cron": "0 2 * * *", "enabled": None},
    "weekly_market_scrape": {"name": "Weekly job search", "cron": "0 7 * * 1", "enabled": None},
    "linkedin_export_hook": {"name": "LinkedIn analysis", "trigger": "On ZIP upload", "enabled": None},
}


def _job_board_names() -> list[str] | None:
    """An empty registry and an unreadable registry require different fixes."""
    try:
        companies = ats_service._load_companies()
        if not all(isinstance(c.get("name"), str) and c["name"].strip() for c in companies):
            return None
        return [c["name"].strip() for c in companies]
    except (OSError, KeyError, ValueError, TypeError):
        return None


@router.get("/", response_model=SettingsResponse)
async def get_settings(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(AppSettings).where(AppSettings.key == "target_roles"))
    row = res.scalars().first()
    target_roles = []
    if row and row.value:
        try:
            target_roles = json.loads(row.value)
        except Exception:
            target_roles = []

    if not target_roles:
        target_roles = ["Senior AI Engineer", "Staff Backend Engineer", "Full Stack AI Engineer"]

    n8n_status = N8nStatusResponse(webhook_url=env_settings.n8n_webhook_url or "http://localhost:5678")
    return SettingsResponse(
        github_pat_set=bool(env_settings.github_pat.strip()) and not env_settings.github_pat.startswith("ghp_your"),
        indeed_api_key_set=bool(env_settings.indeed_api_key.strip()),
        gemini_key_set=bool(env_settings.gemini_api_key.strip()),
        job_board_names=_job_board_names(),
        target_roles=target_roles,
        sync_schedule=WORKFLOW_TEMPLATES,
        n8n_status=n8n_status,
    )


@router.put("/")
async def update_settings(req: SettingsUpdate, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(AppSettings).where(AppSettings.key == "target_roles"))
    row = res.scalars().first()
    if row:
        row.value = json.dumps(req.target_roles)
    else:
        new_row = AppSettings(key="target_roles", value=json.dumps(req.target_roles))
        db.add(new_row)
    await db.commit()
    return {"updated": True}


@router.get("/n8n-status", response_model=N8nStatusResponse)
async def get_n8n_status():
    """A health check cannot establish whether any workflow is active."""
    webhook_url = env_settings.n8n_webhook_url or "http://localhost:5678"
    is_connected = False
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.get(f"{webhook_url.rstrip('/')}/healthz")
            if resp.status_code == 200:
                body = resp.json()
                is_connected = isinstance(body, dict) and body.get("status") == "ok"
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        logger.info("n8n health check failed")

    return N8nStatusResponse(connected=is_connected, webhook_url=webhook_url)


@router.post("/reset", response_model=SystemResetResponse)
async def reset_system_data(req: SystemResetRequest, db: AsyncSession = Depends(get_db)):
    """
    Safely reset cached score snapshots, AI suggestion audit logs, and in-memory background tasks.
    """
    cleared = {}
    target = req.target

    try:
        if target in ("scores", "all"):
            res_del_scores = await db.execute(delete(CareerScoreSnapshot))
            cleared["career_score_snapshots"] = res_del_scores.rowcount or 0

        if target in ("suggestions", "all"):
            res_del_sug = await db.execute(delete(SuggestionLog))
            cleared["suggestions_log"] = res_del_sug.rowcount or 0

        if target in ("cache", "all"):
            task_count = len(task_manager._tasks)
            task_manager._tasks.clear()
            cleared["background_tasks"] = task_count

        await db.commit()
        return SystemResetResponse(
            reset_target=target,
            cleared_records=cleared,
            message=f"System reset successfully executed for target '{target}'.",
        )
    except Exception as e:
        await db.rollback()
        logger.error(f"System reset failed: {e}")
        raise HTTPException(status_code=500, detail=f"Reset failed: {e}")
