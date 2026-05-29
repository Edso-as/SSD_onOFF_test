from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .cycle_service import CycleService
from .models import TestConfig


BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"
LOG_DIR = BASE_DIR / "logs"

app = FastAPI(title="Tapo P110M Cycle Tester", version="1.0.0")
service = CycleService(log_dir=LOG_DIR)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/web", StaticFiles(directory=str(WEB_DIR)), name="web")


def _load_credentials(credential_file: str) -> tuple[str, str]:
    path = BASE_DIR / credential_file
    if not path.exists():
        raise RuntimeError(f"Credential file not found: {path}")

    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if "=" not in text:
            continue
        key, value = text.split("=", 1)
        values[key.strip().lower()] = value.strip()

    email = values.get("email")
    password = values.get("password")
    if not email or not password:
        raise RuntimeError(f"Credential file invalid: {path}. Required keys: email, password")
    return email, password


@app.on_event("startup")
def startup_resume() -> None:
    if os.getenv("AUTO_RESUME") == "1":
        service.resume_if_needed()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.post("/api/start")
def start_test(config: TestConfig):
    try:
        if not config.tapo_email or not config.tapo_password:
            email, password = _load_credentials(config.credentials_file)
            config = config.model_copy(update={"tapo_email": email, "tapo_password": password})
        state = service.start(config)
        return {"ok": True, "state": state.model_dump()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/stop")
def stop_test():
    state = service.stop()
    return {"ok": True, "state": state.model_dump()}


@app.get("/api/status")
def get_status():
    state = service.status()
    return {"ok": True, "state": state.model_dump()}


@app.get("/api/logs")
def get_logs(limit: int = 500):
    rows = [row.model_dump() for row in service.logs(limit=limit)]
    return {"ok": True, "logs": rows}


@app.get("/api/report/latest")
def download_latest_report() -> FileResponse:
    candidates = sorted(LOG_DIR.glob("*_summary.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise HTTPException(status_code=404, detail="No summary report found")
    report = candidates[0]
    return FileResponse(report, media_type="text/csv", filename=report.name)
