# Smart Bulk Cloud Resource Provisioning from Google Sheets

A FastAPI backend that ingests a Google Sheet of cloud resources, **intelligently
interprets inconsistent column names**, validates the data, **detects ambiguities
and asks the user to clarify**, and finally emits a **standardized, provisioning-ready
JSON plan** for downstream bulk workflows. Ships with a small browser UI for testing.

---

## Why this design

Infrastructure teams want to describe many resources in a spreadsheet instead of
clicking through a UI. The hard part isn't reading the sheet — it's that **every
team names things differently** (`Region` vs `AWS Region` vs `Location`) and data
is often partial or ambiguous. This service treats interpretation as a first-class
problem and keeps a human in the loop only when confidence is low.

### Pipeline

```
Google Sheet URL --> Ingestion --> Header Mapping --> Validation --> Standardized Plan
   (or CSV)          (CSV export)  (fuzzy+synonyms)  (rules +        (bulk-ready JSON)
                                                      value resolve)
                          |              |                |
                          +--------------+----------------+
                                         v
                             Clarification workflow
                       (only when confidence is low / ambiguous)
```

A full end-to-end flow diagram and architecture write-up live in `docs/`
(`docs/TECHNICAL.md`, `docs/flow_diagram.png`, editable `docs/flow_diagram.drawio`).

---

## Project structure

```
bulk-provisioning/
├── app/
│   ├── main.py          FastAPI routes + serves the test UI at "/"
│   ├── models.py        Pydantic request/response schemas
│   ├── service.py       Session orchestration + human-in-the-loop state machine
│   ├── ingestion.py     Google Sheet URL -> CSV export -> row dicts
│   ├── mapping.py       Header -> canonical field (confidence + ambiguity)
│   ├── validation.py    Per-row validation + value resolution
│   ├── matching.py      Normalization + fuzzy matching (stdlib difflib)
│   ├── catalog.py       Canonical schema, synonyms, region/service catalog (pure data)
│   └── static/
│       └── index.html   Minimal browser tester (no build step, no CORS)
├── docs/
│   ├── TECHNICAL.md     Architecture + algorithms + flow (with embedded diagram)
│   ├── flow_diagram.png Rendered end-to-end flow
│   ├── flow_diagram.drawio  Editable diagram (app.diagrams.net)
│   └── flow_diagram.dot Graphviz source for the PNG
├── sample_data/
│   └── sample_sheet.csv Deliberately messy example sheet
├── tests/
│   └── test_core.py     Unit + full API-flow tests
├── API.md               Endpoint reference with request/response samples
├── TESTING.md           Step-by-step testing guide (mapped to the assignment)
├── requirements.txt
└── README.md
```

---

## Setup

Requires Python 3.10+.

```bash
cd bulk-provisioning
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Then open:

- **http://localhost:8000/** — the browser test UI (pre-filled with a messy sheet)
- **http://localhost:8000/docs** — interactive Swagger API docs

### Run the automated tests

```bash
pytest -q
```

For a guided, requirement-by-requirement walkthrough see **`TESTING.md`**.

---

## API at a glance

| Method & path | Purpose |
|---|---|
| `GET /` | Browser test UI |
| `GET /catalog` | Supported regions & services |
| `POST /sessions` | Ingest a sheet -> map headers -> validate |
| `GET /sessions/{id}` | Current session state |
| `POST /sessions/{id}/clarify` | Answer clarification questions -> re-validate |
| `POST /sessions/{id}/confirm` | Accept the plan -> standardized provisioning JSON |

Full request/response examples are in **`API.md`**.

---

## Using a Google Sheet

The sheet must be link-shared (**Anyone with the link -> Viewer**) or published to
web — the service reads it via Google's CSV export endpoint (no OAuth needed).

For offline testing / reproducibility, every endpoint that accepts a `sheet_url`
also accepts raw `csv_text`. A ready-made messy example lives in
`sample_data/sample_sheet.csv`, and the UI textarea is pre-filled with one.

---

## How ambiguity is handled (human-in-the-loop)

Confidence drives behaviour, so the system only interrupts when it must:

* **High confidence (>= 0.85)** — auto-mapped silently.
* **Medium confidence** — a `clarification` is raised (e.g. *"Which field does
  column 'box' represent?"* or *"Row 0: 'store' is unclear for service — s3 / rds?"*).
* **Two columns compete for one field** — *"Which column is region?"*.
* **Required field missing** — offered as a clarification if spare columns exist,
  otherwise a clear blocking error.

The client answers with `{clarification_id: choice}`; the session re-validates and
moves to `ready`. Answers are recorded for auditability.

### Session states

```
needs_clarification --clarify--> ready --confirm--> confirmed
        |                          ^
        +----------clarify---------+
failed  (blocking errors no clarification can fix, e.g. no usable columns at all)
```

---

## Validation & resolution rules

- `service`, `region` are **required**; resolved from aliases (`compute`->`ec2`,
  `Oregon`->`us-west-2`).
- `availability_zone` must belong to its region; a bare `a/b/c` is expanded
  (`a` + `us-east-1` -> `us-east-1a`); AZ-aware services default to AZ `...a` if omitted.
- `count` must be a positive integer (defaults to 1).
- Unknown but close values trigger value-resolution clarifications instead of silent guesses.
- Invalid rows are reported and **skipped** from the plan; valid rows still provision.

---

## Scalability & production notes

- **Stateless pipeline, swappable store.** Sessions sit behind a tiny
  `create/get/save` interface in `service.py`; replace the in-memory dict with
  Redis/Postgres for multi-instance horizontal scaling — no other code changes.
- **Extensible catalog.** New regions/services/synonyms are pure-data edits in
  `catalog.py`; the matching engine adapts automatically. Adding a second cloud
  provider is a new catalog block, not a rewrite.
- **Bulk-ready output.** `confirm` returns an idempotent plan keyed by
  `provision_request_id` (the session id), ready to hand to a queue/worker that
  fans out the per-resource provisioning calls.
- **Bounded clarification loop** keeps the API responsive instead of failing on
  the first imperfect cell.

### Possible next steps
OAuth for private sheets, async ingestion for very large sheets, persisting plans,
and a real provisioning worker (Celery/SQS) consuming the standardized plan.