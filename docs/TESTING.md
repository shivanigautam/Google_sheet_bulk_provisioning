# Testing Guide

This guide shows how to verify every requirement from the assignment. There are
three ways to test, in increasing detail:

1. **Browser UI** — fastest end-to-end check (no tools needed).
2. **Automated tests** — `pytest` covers the core logic and full API flow.
3. **Manual API calls** — `curl` / Swagger, one scenario per requirement.

All scenarios use `csv_text` so they run offline with no live Google Sheet. The same
behaviour applies to a real sheet via `sheet_url` (see the last section).

---

## 0. Start the service

```bash
cd bulk-provisioning
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

- UI: http://localhost:8000/
- Swagger: http://localhost:8000/docs

> **Windows / no curl?** Use the Swagger page — every endpoint has a *Try it out*
> button. Paste the JSON bodies below into the request box.

---

## 1. Automated tests (quickest confidence check)

```bash
pytest -q
```

Expected: **9 passed**. These cover URL parsing, CSV padding, synonym mapping,
missing-field detection, and the full create -> clarify -> confirm API flow
(including the blocked-confirm and invalid-AZ cases).

---

## 2. Browser UI walkthrough (end-to-end)

1. Open http://localhost:8000/ — the textarea is pre-filled with a messy sheet.
2. Click **Process sheet**. You'll see:
   - a **Status** badge,
   - the inferred **Header mapping** (e.g. `service <- Server Type`),
   - **Warnings** (e.g. region aliases resolved, AZ defaulted),
   - a **Clarification** dropdown for the ambiguous `store` row (options `s3` / `rds`),
   - a **Preview** table of all rows.
3. Pick `s3` in the dropdown and click **Submit answers** -> status flips to **ready**.
4. Click **Confirm & generate plan** -> the standardized provisioning **plan JSON** appears.

That single pass exercises ingestion -> mapping -> validation -> clarification ->
preview -> confirm.

---

## 3. Requirement-by-requirement tests (manual)

Each block below maps to an assignment requirement. Run the `curl` (or use Swagger),
then check the **Expected** notes. Capture `session_id` from the response to use in
follow-up calls.

### R1 — Sheet ingestion
```bash
curl -s -X POST localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"csv_text":"Service,Region,Count\nec2,us-east-1,2\ns3,Ireland,1\n"}'
```
**Expected:** HTTP 200, `"status":"ready"`, two rows in `preview`. (Rows are parsed,
short rows are padded, blank lines ignored.)

### R2 — Header interpretation (different naming conventions)
```bash
curl -s -X POST localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"csv_text":"Server Type,AWS Region,AZ,Instance Size,Qty,Env,Name\nEC2,us-east-1,a,t3.medium,3,prod,web\ndatabase,Oregon,us-west-2b,db.t3.large,1,staging,db\nkubernetes,Mumbai,ap-south-1a,m5.xlarge,5,prod,k8s\n"}'
```
**Expected:** `status: ready`. `header_map` maps the varied headers to canonical
fields: `Server Type->service`, `AWS Region->region`, `AZ->availability_zone`,
`Instance Size->instance_size`, `Qty->count`, `Env->environment`, `Name->name`.

### R3 — Value resolution (aliases) + warnings
Same request as R2. **Expected** in `warnings`: `Oregon->us-west-2`,
`Ireland->eu-west-1`, `Mumbai->ap-south-1`, `database->rds`, `kubernetes->eks`,
`compute->ec2`, and a bare `a` expanded to `us-east-1a`. Confident matches resolve
silently; near matches are reported as warnings.

### R4 — Ambiguity detection + clarification workflow (value)
```bash
curl -s -X POST localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"csv_text":"Service,Region\nstore,us-east-1\n"}'
```
**Expected:** `status: needs_clarification` with one `value_resolution`
clarification, `options: ["s3","rds"]`, and an `id` like `clr_0`.
Now answer it (substitute your `SESSION_ID`):
```bash
curl -s -X POST localhost:8000/sessions/SESSION_ID/clarify \
  -H 'Content-Type: application/json' -d '{"answers":{"clr_0":"s3"}}'
```
**Expected:** `status: ready`, and `preview[0].service == "s3"`.

### R5 — Ambiguity / missing column clarification (header)
```bash
curl -s -X POST localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"csv_text":"box,Location,qty\nec2,us-east-1,1\n"}'
```
**Expected:** `status: needs_clarification`. `Location->region` and `qty->count`
map automatically; because no column confidently means `service`, a `pick_header`
clarification asks *"Which column is service?"* with `options: ["box","none"]`.
Answer `{"clr_X":"box"}` -> `status: ready`, `header_map.service == "box"`.

### R6 — Validation: invalid availability zone (error reporting, row skipped)
```bash
curl -s -X POST localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"csv_text":"Service,Region,AZ\nec2,us-east-1,eu-west-1a\n"}'
```
**Expected:** an entry in `errors` saying the AZ is not valid for `us-east-1`
(expected `us-east-1a/b/c`). The row is marked `valid:false` in `preview` and is
**excluded** from the plan.

### R7 — Validation: bad count
```bash
curl -s -X POST localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"csv_text":"Service,Region,Count\nec2,us-east-1,abc\n"}'
```
**Expected:** an `errors` entry: `count 'abc' must be a positive integer`; that row
is skipped.

### R8 — Missing required field (graceful failure)
```bash
curl -s -X POST localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"csv_text":"Region,Count\nus-east-1,2\n"}'
```
**Expected:** `status: failed` with a clear `errors` message that no column maps to
required field `service`, suggesting valid header names. (No spare column exists to
offer, so it is a blocking error rather than a clarification.)

### R9 — Preview & confirmation workflow
Use the R1 session (status `ready`), then:
```bash
curl -s -X POST localhost:8000/sessions/SESSION_ID/confirm
```
**Expected:** `status: confirmed` and a `plan` object.

### R10 — Bulk-processing readiness (standardized output)
From R9's `plan`, **expected**:
- `provision_request_id` == the session id (stable/idempotent),
- `total_resources` == sum of every row's `count` (R1 -> `2 + 1 = 3`),
- `resources[]` with normalized fields (`name`, `service`, `region`,
  `availability_zone`, `instance_size`, `count`, `environment`, `tags.source_row`),
- `skipped_rows` listing any rows excluded for validation errors.

This JSON is the artifact a downstream worker consumes to provision in bulk.

---

## 4. Error-handling checks

| Test | Request | Expected |
|------|---------|----------|
| Missing input | `POST /sessions` body `{}` | `422` (neither `sheet_url` nor `csv_text`) |
| Unknown session | `GET /sessions/nope` | `404` |
| Not a Sheets URL | `POST /sessions` `{"sheet_url":"https://example.com"}` | `400` |
| Confirm too early | `confirm` while `needs_clarification` | `409` |
| Nothing valid | `confirm` when all rows invalid | `409` (no valid rows) |

Example:
```bash
curl -s -o /dev/null -w "%{http_code}\n" -X POST localhost:8000/sessions \
  -H 'Content-Type: application/json' -d '{}'      # -> 422
```

---

## 5. Testing with a real Google Sheet

1. Create a sheet with headers like `Server Type, Region, AZ, Count, Env, Name`.
2. Share it: **Share -> General access -> Anyone with the link -> Viewer**
   (or **File -> Share -> Publish to web**).
3. Copy the URL and post it:
```bash
curl -s -X POST localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"sheet_url":"https://docs.google.com/spreadsheets/d/<ID>/edit#gid=0"}'
```
**Expected:** identical behaviour to the `csv_text` runs above.
If the sheet is private you'll get a `400` explaining it isn't publicly readable —
fix the sharing setting and retry.

---

## Quick reference: status meanings

| status | meaning | next step |
|--------|---------|-----------|
| `needs_clarification` | open questions | `POST /clarify` with answers |
| `ready` | validated, confirmable | `POST /confirm` |
| `confirmed` | plan accepted | hand plan to provisioning worker |
| `failed` | blocking error (e.g. no usable column for a required field) | fix the sheet, resubmit |
