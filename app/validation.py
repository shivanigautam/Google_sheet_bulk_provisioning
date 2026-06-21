"""
Per-row validation + value resolution.

Takes the canonical header_map and each raw row, then for every row:
  - resolves fuzzy/aliased values (region, service) to canonical codes,
  - validates required fields, counts, and AZ-belongs-to-region,
  - emits a standardized record, warnings, errors, and value clarifications.
"""
from .catalog import (AZ_AWARE_SERVICES, FIELDS, REGIONS, SERVICES, azs_for)
from .matching import best_match, norm, ranked_matches

HIGH = 0.85
LOW = 0.60


def _resolve(value, catalog, field, row_idx):
    """Resolve one aliased value -> (canonical, warning, clarification)."""
    key, score = best_match(value, catalog)
    if score >= HIGH:
        warn = None if score == 1.0 else {
            "row": row_idx, "field": field,
            "message": f"Interpreted '{value}' as '{key}' (confidence {score}).",
        }
        return key, warn, None
    # not confident -> offer top options as a clarification
    options = [k for k, s in ranked_matches(value, catalog) if s >= LOW][:3] \
        or list(catalog.keys())
    clar = {
        "kind": "value_resolution",
        "question": f"Row {row_idx}: '{value}' is unclear for '{field}'. Which did you mean?",
        "context": {"row": row_idx, "field": field, "value": value},
        "options": options,
    }
    return None, None, clar


def validate_rows(header_map, rows, overrides):
    """
    overrides: {(row_idx, field): chosen_value} from clarification answers.
    Returns (records, clarifications, errors, warnings).
    """
    records, clarifications, errors, warnings = [], [], [], []

    for i, row in enumerate(rows):
        rec, row_errors, row_warnings = {}, [], []

        def get(field):
            if (i, field) in overrides:
                return overrides[(i, field)]
            col = header_map.get(field)
            return row.get(col, "").strip() if col else ""

        # --- service (required) ---
        raw_service = get("service")
        if not raw_service:
            row_errors.append({"row": i, "field": "service", "message": "service is required."})
        else:
            svc, warn, clar = _resolve(raw_service, SERVICES, "service", i)
            if clar: clarifications.append(clar)
            if warn: row_warnings.append(warn)
            if svc: rec["service"] = svc

        # --- region (required) ---
        raw_region = get("region")
        if not raw_region:
            row_errors.append({"row": i, "field": "region", "message": "region is required."})
        else:
            reg, warn, clar = _resolve(raw_region, REGIONS, "region", i)
            if clar: clarifications.append(clar)
            if warn: row_warnings.append(warn)
            if reg: rec["region"] = reg

        # --- availability zone (optional, must belong to region) ---
        raw_az = get("availability_zone")
        if raw_az and rec.get("region"):
            valid = azs_for(rec["region"])
            az_norm = norm(raw_az)
            # accept full "us-east-1a" or a bare suffix "a"/"az-a"
            match = next((z for z in valid if norm(z) == az_norm), None) \
                or next((z for z in valid if az_norm and z.endswith(az_norm[-1])
                         and az_norm[-1] in "abc" and len(az_norm) <= 4), None)
            if match:
                rec["availability_zone"] = match
            else:
                row_errors.append({
                    "row": i, "field": "availability_zone",
                    "message": f"AZ '{raw_az}' is not valid for region {rec['region']} "
                               f"(expected one of {valid}).",
                })
        elif rec.get("service") in AZ_AWARE_SERVICES and rec.get("region") and not raw_az:
            rec["availability_zone"] = azs_for(rec["region"])[0]
            row_warnings.append({
                "row": i, "field": "availability_zone",
                "message": f"No AZ given; defaulted to {rec['availability_zone']}.",
            })

        # --- count (optional, positive int) ---
        raw_count = get("count")
        if raw_count:
            try:
                c = int(float(raw_count))
                if c < 1:
                    raise ValueError
                rec["count"] = c
            except ValueError:
                row_errors.append({"row": i, "field": "count",
                                   "message": f"count '{raw_count}' must be a positive integer."})
        else:
            rec["count"] = 1

        # --- passthrough optional fields ---
        for f in ("name", "instance_size", "environment"):
            val = get(f)
            if val:
                rec[f] = val

        rec["_row"] = i
        rec["_valid"] = not row_errors
        records.append(rec)
        errors.extend(row_errors)
        warnings.extend(row_warnings)

    return records, clarifications, errors, warnings
