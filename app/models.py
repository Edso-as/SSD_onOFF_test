from datetime import datetime
from pydantic import BaseModel, Field


class TestConfig(BaseModel):
    mode: str = Field(default="remote", pattern="^(local|remote)$")
    cycle_count: int = Field(default=5, ge=1, le=500)
    on_duration_s: int = Field(default=180, ge=1, le=86400)
    off_duration_s: int = Field(default=20, ge=1, le=3600)
    tapo_ip: str
    tapo_email: str | None = None
    tapo_password: str | None = None
    credentials_file: str = "config/tapo_credentials.txt"
    verify_state: bool = True
    command_retries: int = Field(default=3, ge=1, le=10)
    command_timeout_s: int = Field(default=10, ge=1, le=60)
    local_shutdown_cmd: str | None = None
    local_auto_startup: bool = True
    local_auto_resume: bool = True
    precheck_enabled: bool = True
    precheck_probe_count: int = Field(default=3, ge=1, le=10)
    summary_csv: bool = True


class AppState(BaseModel):
    running: bool = False
    run_id: str | None = None
    mode: str = "remote"
    phase: str = "idle"
    current_cycle: int = 0
    cycle_count: int = 0
    off_count: int = 0
    countdown_total_s: int = 0
    countdown_remaining_s: int = 0
    phase_progress_pct: float = 0.0
    started_at: datetime | None = None
    ended_at: datetime | None = None
    last_error: str | None = None


class EventLog(BaseModel):
    ts: datetime
    run_id: str
    cycle: int
    phase: str
    event: str
    off_count: int
    result: str = "ok"
    detail: str | None = None
