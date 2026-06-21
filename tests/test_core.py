"""End-to-end + unit tests. Run: pytest -q"""
from fastapi.testclient import TestClient

from app.main import app
from app import service
from app.mapping import map_headers
from app.ingestion import to_export_url, parse_csv

client = TestClient(app)

CLEAN = (
    "Service,Region,Count\n"
    "ec2,us-east-1,2\n"
    "s3,Ireland,1\n"
)

MESSY_HEADER = (  # 'Location' is a fuzzy synonym of region; 'box' is unclear
    "box,Location,qty\n"
    "ec2,us-east-1,1\n"
)

AMBIGUOUS_VALUE = (  # 'data' is not a confident service alias
    "Service,Region\n"
    "data,us-east-1\n"
)


# --- unit ------------------------------------------------------------------

def test_export_url():
    u = to_export_url("https://docs.google.com/spreadsheets/d/ABC123/edit#gid=42")
    assert u == "https://docs.google.com/spreadsheets/d/ABC123/export?format=csv&gid=42"


def test_parse_pads_short_rows():
    headers, rows = parse_csv("a,b,c\n1,2\n")
    assert headers == ["a", "b", "c"]
    assert rows[0] == {"a": "1", "b": "2", "c": ""}


def test_header_synonyms_map():
    hmap, clar, err = map_headers(["AWS Region", "Server Type", "Qty"])
    assert hmap["region"] == "AWS Region"
    assert hmap["service"] == "Server Type"
    assert hmap["count"] == "Qty"
    assert err == []


def test_missing_required_field_errors():
    _, _, err = map_headers(["Region", "Count"])  # no service column
    assert any(e["field"] == "service" for e in err)


# --- api flow --------------------------------------------------------------

def test_clean_sheet_is_ready_and_confirmable():
    r = client.post("/sessions", json={"csv_text": CLEAN}).json()
    assert r["status"] == "ready"
    assert r["clarifications"] == []
    sid = r["session_id"]
    plan = client.post(f"/sessions/{sid}/confirm").json()["plan"]
    assert plan["total_resources"] == 3  # 2 + 1
    regions = {res["region"] for res in plan["resources"]}
    assert regions == {"us-east-1", "eu-west-1"}  # 'Ireland' resolved


def test_header_clarification_then_resolve():
    r = client.post("/sessions", json={"csv_text": MESSY_HEADER}).json()
    assert r["status"] == "needs_clarification"
    # 'box' is an unrelated column; service has no confident column, so the
    # system asks which column to use for the required 'service' field.
    clr = next(c for c in r["clarifications"]
               if c["kind"] == "pick_header" and c["context"]["field"] == "service")
    assert "box" in clr["options"]
    sid = r["session_id"]
    r2 = client.post(f"/sessions/{sid}/clarify",
                     json={"answers": {clr["id"]: "box"}}).json()
    assert r2["status"] == "ready"
    assert r2["header_map"]["service"] == "box"


def test_value_clarification():
    r = client.post("/sessions", json={"csv_text": AMBIGUOUS_VALUE}).json()
    assert r["status"] == "needs_clarification"
    clr = next(c for c in r["clarifications"] if c["kind"] == "value_resolution")
    sid = r["session_id"]
    r2 = client.post(f"/sessions/{sid}/clarify",
                     json={"answers": {clr["id"]: "rds"}}).json()
    assert r2["status"] == "ready"
    assert r2["preview"][0]["service"] == "rds"


def test_confirm_blocked_until_clarified():
    r = client.post("/sessions", json={"csv_text": AMBIGUOUS_VALUE}).json()
    sid = r["session_id"]
    resp = client.post(f"/sessions/{sid}/confirm")
    assert resp.status_code == 409


def test_invalid_az_reports_error():
    csv = "Service,Region,AZ\nec2,us-east-1,eu-west-1a\n"
    r = client.post("/sessions", json={"csv_text": csv}).json()
    assert any(e["field"] == "availability_zone" for e in r["errors"])
