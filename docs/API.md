# API Documentation

Base URL: `http://localhost:8000`
Interactive docs (Swagger UI): `GET /docs` · OpenAPI JSON: `GET /openapi.json`

All request/response bodies are JSON. Every endpoint accepting a sheet supports
either `sheet_url` (a public Google Sheet) **or** `csv_text` (raw CSV, for offline use).

---

## Endpoints

| Method & Path | Purpose |
|---|---|
| `GET /health` | Liveness check |
| `GET /catalog` | Supported regions & services (the extensible catalog) |
| `POST /sessions` | Ingest a sheet → map headers → validate. Returns a session |
| `GET /sessions/{id}` | Fetch current session state |
| `POST /sessions/{id}/clarify` | Answer clarification questions → re-validate |
| `POST /sessions/{id}/confirm` | Accept the plan → standardized provisioning JSON |

### Session `status` values
`needs_clarification` → questions outstanding · `ready` → validated, confirmable ·
`confirmed` → plan accepted · `failed` → blocking errors no clarification can fix.

---

## `POST /sessions`

**Request**
```json
{ "sheet_url": "https://docs.google.com/spreadsheets/d/<ID>/edit#gid=0" }
```
or
```json
{ "csv_text": "Service,Region\ndata,us-east-1\ns3,Ireland\n" }
```

**Response (needs_clarification)** — note `data` is ambiguous for `service`:
```json
{
  "session_id": "d7a5a1fc8244",
  "status": "needs_clarification",
  "header_map": { "service": "Service", "region": "Region" },
  "clarifications": [
    {
      "kind": "value_resolution",
      "question": "Row 0: 'data' is unclear for 'service'. Which did you mean?",
      "context": { "row": 0, "field": "service", "value": "data" },
      "options": ["rds"],
      "id": "clr_0"
    }
  ],
  "errors": [],
  "warnings": [],
  "preview": [
    { "region": "us-east-1", "count": 1, "valid": true },
    { "service": "s3", "region": "eu-west-1", "count": 1, "valid": true }
  ]
}
```

**Clarification kinds**
- `header_mapping` — *"Which field does column X represent?"* (`options` are field names; `ignore` allowed)
- `pick_header` — *"Which column is `<field>`?"* (`options` are column names; `none` allowed)
- `value_resolution` — *"Which did you mean for this value?"* (`options` are canonical values)

---

## `POST /sessions/{id}/clarify`

**Request** — map each clarification id to a chosen option:
```json
{ "answers": { "clr_0": "rds" } }
```

**Response (now ready)**
```json
{
  "status": "ready",
  "clarifications": [],
  "preview": [
    { "service": "rds", "region": "us-east-1", "availability_zone": "us-east-1a", "count": 1, "valid": true },
    { "service": "s3",  "region": "eu-west-1", "count": 1, "valid": true }
  ]
}
```
(Full `SessionResponse` shape is returned; trimmed here for brevity.)

---

## `POST /sessions/{id}/confirm`

No body. Valid only when `status` is `ready`.

**Response**
```json
{
  "status": "confirmed",
  "plan": {
    "provision_request_id": "d7a5a1fc8244",
    "total_resources": 2,
    "resources": [
      {
        "name": "rds-us-east-1-0",
        "service": "rds",
        "region": "us-east-1",
        "availability_zone": "us-east-1a",
        "instance_size": null,
        "count": 1,
        "environment": "default",
        "tags": { "source_row": 0 }
      },
      {
        "name": "s3-eu-west-1-1",
        "service": "s3",
        "region": "eu-west-1",
        "availability_zone": null,
        "instance_size": null,
        "count": 1,
        "environment": "default",
        "tags": { "source_row": 1 }
      }
    ],
    "skipped_rows": []
  },
  "message": "Plan accepted and queued for bulk provisioning."
}
```

The `plan` is the **standardized representation** handed to downstream bulk
provisioning. `provision_request_id` is stable (the session id) so the operation
is idempotent; `skipped_rows` lists rows excluded for validation errors.

---

## `GET /catalog`

```json
{
  "regions": ["ap-south-1","ap-southeast-1","eu-central-1","eu-west-1","us-east-1","us-west-2"],
  "services": ["ec2","eks","lambda","rds","s3"]
}
```

---

## Error responses

| Status | When |
|---|---|
| `400` | Bad/empty sheet, not a Google Sheets URL, sheet not publicly readable, neither `sheet_url` nor `csv_text` given |
| `404` | Unknown `session_id` |
| `409` | `confirm` while clarifications outstanding, session failed, or no valid rows |

Error body: `{ "detail": "<human-readable message>" }`.

Row-level validation problems are **not** HTTP errors — they appear in the
session's `errors`/`warnings` and the affected rows are skipped from the plan.
