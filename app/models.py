"""API request/response schemas (Pydantic v2)."""
from typing import Any
from pydantic import BaseModel, Field, model_validator


class IngestRequest(BaseModel):
    sheet_url: str | None = Field(None, description="Public Google Sheets URL")
    csv_text: str | None = Field(None, description="Raw CSV (offline/testing alternative)")

    @model_validator(mode="after")
    def _one_required(self):
        if not self.sheet_url and not self.csv_text:
            raise ValueError("Provide either 'sheet_url' or 'csv_text'.")
        return self


class ClarifyRequest(BaseModel):
    answers: dict[str, str] = Field(..., description="clarification_id -> chosen option")


class SessionResponse(BaseModel):
    session_id: str
    status: str
    header_map: dict[str, str]
    clarifications: list[dict[str, Any]]
    errors: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    preview: list[dict[str, Any]]

    @classmethod
    def from_session(cls, s: dict) -> "SessionResponse":
        preview = [
            {k: v for k, v in r.items() if not k.startswith("_")} | {"valid": r["_valid"]}
            for r in s.get("records", [])
        ]
        return cls(
            session_id=s["id"],
            status=s["status"],
            header_map=s["header_map"],
            clarifications=s.get("clarifications", []),
            errors=s.get("errors", []),
            warnings=s.get("warnings", []),
            preview=preview,
        )
