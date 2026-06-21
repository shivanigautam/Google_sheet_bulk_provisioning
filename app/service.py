"""
Orchestration layer: ties ingestion -> mapping -> validation together,
manages session state and the human-in-the-loop clarification loop.

Sessions are held in an in-memory dict for simplicity. The interface is small
(create/get/save), so swapping in Redis/Postgres for horizontal scaling is a
single-file change.
"""
import uuid

from . import ingestion, mapping, validation

_STORE: dict[str, dict] = {}

# session status values
NEEDS_CLARIFICATION = "needs_clarification"
READY = "ready"          # validated, awaiting user confirmation
CONFIRMED = "confirmed"  # plan accepted, ready for bulk provisioning
FAILED = "failed"        # blocking errors that clarification can't fix


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def create_session(sheet_url=None, csv_text=None) -> dict:
    headers, rows = ingestion.ingest(sheet_url, csv_text)
    header_map, header_clar, header_err = mapping.map_headers(headers)
    session = {
        "id": _new_id(),
        "headers": headers,
        "rows": rows,
        "header_map": header_map,
        "header_clarifications": header_clar,
        "header_errors": header_err,
        "overrides": {},          # {(row, field): value}
        "answered": {},           # clarification_id -> answer (audit trail)
        "status": None,
    }
    _process(session)
    _STORE[session["id"]] = session
    return session


def get_session(sid: str) -> dict | None:
    return _STORE.get(sid)


def _process(session: dict) -> None:
    """(Re)run validation and recompute clarifications + status."""
    records, val_clar, val_err, warnings = validation.validate_rows(
        session["header_map"], session["rows"], session["overrides"]
    )
    # combine + id outstanding clarifications
    clar = session["header_clarifications"] + val_clar
    for n, c in enumerate(clar):
        c["id"] = f"clr_{n}"
    session["clarifications"] = clar
    session["errors"] = session["header_errors"] + val_err
    session["warnings"] = warnings
    session["records"] = records

    if session["header_errors"]:
        session["status"] = FAILED
    elif clar:
        session["status"] = NEEDS_CLARIFICATION
    elif val_err:
        # row-level errors remain, but plan can still preview valid rows
        session["status"] = READY
    else:
        session["status"] = READY


def apply_answers(session: dict, answers: dict[str, str]) -> None:
    """answers: {clarification_id: chosen_option}."""
    by_id = {c["id"]: c for c in session.get("clarifications", [])}
    for cid, choice in answers.items():
        clar = by_id.get(cid)
        if not clar:
            continue
        session["answered"][cid] = choice
        kind, ctx = clar["kind"], clar["context"]
        if kind == "header_mapping":
            # choice is the canonical field name; map its column there
            if choice != "ignore":
                session["header_map"][choice] = ctx["header"]
        elif kind == "pick_header":
            # choice is the column (header) to use for ctx['field']
            if choice != "none":
                session["header_map"][ctx["field"]] = choice
        elif kind == "value_resolution":
            session["overrides"][(ctx["row"], ctx["field"])] = choice
    # header-level clarifications are now resolved; don't re-ask them
    session["header_clarifications"] = []
    _process(session)


def build_plan(session: dict) -> dict:
    """Standardized, provisioning-ready representation of valid rows."""
    valid = [r for r in session["records"] if r["_valid"]]
    resources = []
    for r in valid:
        resources.append({
            "name": r.get("name") or f"{r['service']}-{r['region']}-{r['_row']}",
            "service": r["service"],
            "region": r["region"],
            "availability_zone": r.get("availability_zone"),
            "instance_size": r.get("instance_size"),
            "count": r.get("count", 1),
            "environment": r.get("environment", "default"),
            "tags": {"source_row": r["_row"]},
        })
    return {
        "provision_request_id": session["id"],
        "total_resources": sum(x["count"] for x in resources),
        "resources": resources,
        "skipped_rows": [r["_row"] for r in session["records"] if not r["_valid"]],
    }
