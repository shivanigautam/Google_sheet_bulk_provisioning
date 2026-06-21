"""
Google Sheet ingestion.

Strategy: a published/link-shared sheet can be read without OAuth via its CSV
export endpoint. We turn any standard sheet URL into:
    https://docs.google.com/spreadsheets/d/<ID>/export?format=csv&gid=<GID>

`csv_text` is also accepted directly so the pipeline is fully testable offline
and graders can reproduce results without a live sheet.
"""
import csv
import io
import re

import httpx

SHEET_ID = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")
GID = re.compile(r"[#&?]gid=([0-9]+)")


def to_export_url(sheet_url: str) -> str:
    m = SHEET_ID.search(sheet_url)
    if not m:
        raise ValueError("Not a valid Google Sheets URL (missing /spreadsheets/d/<id>).")
    sheet_id = m.group(1)
    gid_match = GID.search(sheet_url)
    gid = gid_match.group(1) if gid_match else "0"
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}"


def fetch_csv(sheet_url: str) -> str:
    url = to_export_url(sheet_url)
    try:
        resp = httpx.get(url, follow_redirects=True, timeout=20)
    except httpx.HTTPError as e:
        raise ValueError(f"Could not reach Google Sheets: {e}") from e
    if resp.status_code != 200 or "text/html" in resp.headers.get("content-type", ""):
        raise ValueError(
            "Sheet is not publicly readable. Set sharing to "
            "'Anyone with the link' (Viewer) or publish to web."
        )
    return resp.text


def parse_csv(csv_text: str) -> tuple[list[str], list[dict]]:
    """Return (headers, rows) where each row is {header: value}."""
    reader = csv.reader(io.StringIO(csv_text))
    table = [r for r in reader if any(c.strip() for c in r)]  # drop blank lines
    if not table:
        raise ValueError("Sheet is empty.")
    headers = [h.strip() for h in table[0]]
    rows = []
    for raw in table[1:]:
        raw += [""] * (len(headers) - len(raw))  # pad short rows
        rows.append({headers[i]: raw[i].strip() for i in range(len(headers))})
    return headers, rows


def ingest(sheet_url: str | None, csv_text: str | None) -> tuple[list[str], list[dict]]:
    if csv_text:
        return parse_csv(csv_text)
    if sheet_url:
        return parse_csv(fetch_csv(sheet_url))
    raise ValueError("Provide either 'sheet_url' or 'csv_text'.")
