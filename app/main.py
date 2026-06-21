"""
FastAPI app — Smart Bulk Cloud Resource Provisioning from Google Sheets.

Endpoints:
  GET  /                          minimal browser test UI
  POST /sessions                  ingest a sheet, map headers, validate
  GET  /sessions/{id}             current state (status, clarifications, preview)
  POST /sessions/{id}/clarify     answer clarification questions, re-validate
  POST /sessions/{id}/confirm     accept the plan -> standardized provisioning JSON
  GET  /catalog                   supported regions / services (extensible)
"""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from . import service
from .catalog import REGIONS, SERVICES
from .models import ClarifyRequest, IngestRequest, SessionResponse

app = FastAPI(
    title="Bulk Cloud Provisioning",
    description="Provision cloud resources in bulk from a Google Sheet, with "
                "smart header mapping, validation, and human-in-the-loop clarification.",
    version="1.0.0",
)

_UI = Path(__file__).parent / "static" / "index.html"


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def ui():
    """Minimal test UI (same-origin, so no CORS needed)."""
    return _UI.read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/catalog")
def catalog():
    return {"regions": sorted(REGIONS), "services": sorted(SERVICES)}


@app.post("/sessions", response_model=SessionResponse)
def create_session(req: IngestRequest):
    try:
        s = service.create_session(req.sheet_url, req.csv_text)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return SessionResponse.from_session(s)


@app.get("/sessions/{sid}", response_model=SessionResponse)
def get_session(sid: str):
    s = service.get_session(sid)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found.")
    return SessionResponse.from_session(s)


@app.post("/sessions/{sid}/clarify", response_model=SessionResponse)
def clarify(sid: str, req: ClarifyRequest):
    s = service.get_session(sid)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found.")
    service.apply_answers(s, req.answers)
    return SessionResponse.from_session(s)


@app.post("/sessions/{sid}/confirm")
def confirm(sid: str):
    s = service.get_session(sid)
    if not s:
        raise HTTPException(status_code=404, detail="Session not found.")
    if s["status"] == service.NEEDS_CLARIFICATION:
        raise HTTPException(status_code=409,
                            detail="Resolve outstanding clarifications before confirming.")
    if s["status"] == service.FAILED:
        raise HTTPException(status_code=409, detail="Session has blocking errors.")
    plan = service.build_plan(s)
    if not plan["resources"]:
        raise HTTPException(status_code=409, detail="No valid rows to provision.")
    s["status"] = service.CONFIRMED
    return {"status": "confirmed", "plan": plan,
            "message": "Plan accepted and queued for bulk provisioning."}