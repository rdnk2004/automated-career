from pydantic import BaseModel
from typing import List, Dict, Any, Optional, Literal

class SettingsUpdate(BaseModel):
    target_roles: List[str]

class N8nWorkflowItem(BaseModel):
    name: str
    active: bool
    cron: str
    description: str
    status: str

class N8nStatusResponse(BaseModel):
    connected: Optional[bool] = None
    webhook_url: str
    active_workflows: Optional[List[N8nWorkflowItem]] = None

class SettingsResponse(BaseModel):
    github_pat_set: bool
    indeed_api_key_set: bool
    gemini_key_set: bool
    job_board_names: Optional[List[str]]
    target_roles: List[str]
    sync_schedule: Dict[str, Any]
    n8n_status: Optional[N8nStatusResponse] = None

class SystemResetRequest(BaseModel):
    target: Literal['scores', 'suggestions', 'cache', 'all'] = 'all'

class SystemResetResponse(BaseModel):
    reset_target: str
    cleared_records: Dict[str, int]
    message: str
