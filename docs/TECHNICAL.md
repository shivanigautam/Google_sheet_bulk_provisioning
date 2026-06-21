# Technical Document — Smart Bulk Cloud Resource Provisioning

This document explains the architecture, the end-to-end flow, the key algorithms,
and the design decisions behind the service. The editable end-to-end flow diagram
lives next to this file at `docs/flow_diagram.drawio` (open at https://app.diagrams.net).

---

## 1. Problem & approach

Teams describe many cloud resources in a spreadsheet, but every team names columns
differently and data is often partial or ambiguous. The service treats
**interpretation** as the core problem: it maps arbitrary headers to a canonical
schema with a *confidence score*, auto-resolves what it is sure about, and asks the
user only when confidence is low. The output is a single standardized JSON plan that
a downstream worker can fan out for actual provisioning.

---

## 2. Architecture

Layered, single-responsibility modules. HTTP/transport at the top, a thin
orchestration layer, and pure stateless logic underneath that is independently testable.

```
                         ┌──────────────────────────────────────────┐
   Browser UI  ───────►  │  app/main.py        FastAPI routes        │
   (app/static)          │  app/models.py      Pydantic I/O schemas  │   Transport
                         └───────────────────────┬──────────────────┘
                                                 │
                         ┌───────────────────────▼──────────────────┐
                         │  app/service.py                            │  Orchestration
                         │  session state · clarification loop · plan │  (in-memory store)
                         └───┬───────────────┬───────────────┬───────┘
                             │               │               │
                ┌────────────▼──┐  ┌─────────▼────────┐  ┌───▼──────────────┐
                │ app/ingestion │  │  app/mapping     │  │ app/validation   │  Core logic
                │ Sheet → rows  │  │  headers → fields │  │ rules + resolve  │  (pure, stateless)
                └───────┬───────┘  └────────┬──────────┘  └───┬──────────────┘
                        │                   │                 │
                        │          ┌────────▼─────────┐ ┌─────▼──────────┐
                        └────────► │  app/matching     │ │  app/catalog   │  Foundations
                                   │  fuzzy + normalize │ │  schema + data │
                                   └───────────────────┘ └────────────────┘
```

**Why layered this way**
- Core logic (`mapping`, `validation`, `matching`) is pure functions — no I/O, no
  global state — so it is fast and trivial to unit-test.
- `service.py` is the *only* stateful component; it hides the session store behind
  `create / get / apply_answers / build_plan`. Swap the in-memory dict for Redis and
  nothing else changes.
- `catalog.py` is **pure data** (synonyms, regions, services). Extending coverage is
  a data edit, not a code change.

### Component responsibilities

| Layer | Module | Responsibility |
|------|--------|----------------|
| Transport | `main.py` | Routes, status codes, serves the test UI |
| Transport | `models.py` | Request/response validation (Pydantic v2) |
| Orchestration | `service.py` | Session lifecycle, re-validation loop, plan assembly |
| Core | `ingestion.py` | Google Sheet URL → CSV export → row dicts |
| Core | `mapping.py` | Header → canonical field + confidence + ambiguity |
| Core | `validation.py` | Required-field/region/AZ/count checks, value resolution |
| Foundation | `matching.py` | Normalization + `difflib` similarity |
| Foundation | `catalog.py` | Canonical schema, header synonyms, region/service catalog |

---

## 3. End-to-end data flow

![End-to-end provisioning flow](flow_diagram.png)

*Editable source: `docs/flow_diagram.drawio` (open at https://app.diagrams.net) ·
regenerate the image with `dot -Tpng -Gdpi=150 docs/flow_diagram.dot -o docs/flow_diagram.png`.*

1. **Ingest** — `POST /sessions` with `sheet_url` or `csv_text`. A public sheet URL
   is rewritten to its CSV export endpoint and fetched; rows become `{header: value}`.
2. **Map headers** — each header is scored against every canonical field's synonyms.
3. **Validate + resolve** — each row is checked; aliased values (`Oregon`, `kubernetes`)
   resolve to canonical codes (`us-west-2`, `eks`); AZ/region/count rules apply.
4. **Branch on confidence**
   - confident & complete → `status = ready` (preview returned),
   - ambiguous / low confidence → `status = needs_clarification` (questions returned),
   - required field has no usable column → `status = failed`.
5. **Clarify (loop)** — `POST /clarify` applies answers (header overrides or value
   overrides) and **re-runs validation**; repeats until `ready`.
6. **Confirm** — `POST /confirm` builds the standardized plan and sets `confirmed`.
7. **Hand-off** — the plan (idempotent `provision_request_id`) is ready for a
   downstream queue/worker (out of scope).

### Session state machine

```
                 clarify (answers)
   needs_clarification ───────────────► ready ──confirm──► confirmed
          ▲                               │
          └───────── clarify ─────────────┘
   failed  ◄── blocking error (no usable column for a required field)
```

---

## 4. Header-mapping algorithm

For each header, `ranked_matches` computes the best similarity (1.0 for an exact
synonym, else `difflib` ratio over normalized strings) **per canonical field**, sorted
high→low. Two thresholds drive the decision:

| Condition | Action |
|-----------|--------|
| best ≥ 0.85 **and** clearly beats 2nd field by ≥ 0.10 | auto-map |
| 0.60 ≤ best < 0.85 (or two fields close) | raise `header_mapping` clarification |
| best < 0.60 | treat as an unrelated/extra column |
| two confident headers claim one field | raise `pick_header` clarification |
| required field still unmapped, spare columns exist | raise `pick_header` (offer them) |
| required field unmapped, nothing left | blocking error → `failed` |

Normalization (`matching.norm`) lowercases and collapses separators so `AWS_Region`,
`aws region`, and `AWS-REGION` are equivalent — this alone resolves most real-world variation.

---

## 5. Validation & value resolution

Per row (`validation.validate_rows`):
- **service, region** — required; resolved from the catalog via the same fuzzy
  matcher. Confident (≥0.85) → auto-resolve (with a warning if not exact);
  otherwise → `value_resolution` clarification offering the top candidates.
- **availability_zone** — optional; must belong to the resolved region. A bare
  `a/b/c` is expanded (`a` + `us-east-1` → `us-east-1a`). AZ-aware services
  (ec2/rds/eks) default to `…a` when omitted (recorded as a warning).
- **count** — optional positive integer, defaults to `1`.
- Invalid rows are flagged and **skipped** from the plan; valid rows still proceed.

### Three clarification kinds (the human-in-the-loop contract)

| kind | question | options | applied as |
|------|----------|---------|-----------|
| `header_mapping` | "Which field is column X?" | field names (+`ignore`) | `header_map[field] = X` |
| `pick_header` | "Which column is `<field>`?" | column names (+`none`) | `header_map[field] = column` |
| `value_resolution` | "What did you mean by this value?" | canonical values | `overrides[(row, field)] = value` |

The client answers `{clarification_id: choice}`; `service.apply_answers` records the
choice (audit trail) and re-validates.

---

## 6. Standardized output schema

`POST /confirm` returns a provisioning-ready plan:

```jsonc
{
  "provision_request_id": "<session id>",   // stable → idempotent
  "total_resources": 12,                      // sum of per-resource count
  "resources": [
    { "name", "service", "region", "availability_zone",
      "instance_size", "count", "environment", "tags": {"source_row": N} }
  ],
  "skipped_rows": [ /* rows excluded for validation errors */ ]
}
```

---

## 7. Scalability & extensibility

- **Horizontal scale** — the pipeline is stateless; only sessions hold state, behind
  a 4-method interface. Replace the in-memory dict in `service.py` with Redis/Postgres
  for multi-instance deployment. No other module changes.
- **Add a region/service/synonym** — edit dicts in `catalog.py`; matching adapts.
- **Add another cloud provider** — add a provider-tagged catalog block; the engine is
  provider-agnostic.
- **Large sheets** — ingestion can move to async streaming; validation is O(rows) and
  parallelizable since rows are independent.
- **Bulk hand-off** — the idempotent plan is designed to drop onto a queue (SQS/Celery)
  where a worker fans out per-resource provisioning with retries.

---

## 8. Testing

`pytest -q` runs unit tests (URL parsing, CSV padding, synonym mapping, missing-field
detection) and full API-flow tests (clean→confirm, header clarification→resolve,
value clarification→resolve, confirm blocked until clarified, invalid-AZ reporting)
via FastAPI's `TestClient`. All logic is reachable offline through `csv_text`, so tests
need no network or live sheet.

---

## 9. Trying it in the browser

A minimal tester is bundled and served same-origin (no CORS):

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
# open http://localhost:8000/        ← test UI
# open http://localhost:8000/docs    ← Swagger
```

The UI is pre-filled with a deliberately messy sheet (varied headers, region aliases,
a typo'd `servr`). Click **Process sheet** to see the inferred header map, warnings,
and preview; answer any clarification dropdowns; then **Confirm** to view the
standardized plan JSON. The whole ingest → map → clarify → confirm loop is exercised
without leaving the page.
