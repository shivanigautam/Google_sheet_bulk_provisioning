"""
Header interpretation.

Maps each user header to a canonical field using synonym + fuzzy matching,
attaching a confidence score, and surfaces ambiguity as clarifications:

  * mid-confidence header           -> "what does column X mean?"
  * two headers compete for a field -> "which column is <field>?"
  * required field has no column    -> "which column is <field>?" (offer leftovers)
                                       or a blocking error if nothing is left.
"""
from .catalog import FIELDS
from .matching import ranked_matches

HIGH = 0.85   # confident auto-map
LOW = 0.60    # below this a header is considered unrelated

_FIELD_ALIASES = {f: meta["synonyms"] for f, meta in FIELDS.items()}


def map_headers(headers: list[str]) -> tuple[dict, list, list]:
    """Returns (header_map, clarifications, errors)."""
    header_map: dict[str, str] = {}
    clarifications: list[dict] = []
    confident: dict[str, list[tuple[str, float]]] = {}
    unmapped: list[str] = []

    for h in headers:
        ranked = ranked_matches(h, _FIELD_ALIASES)
        (bf, bs) = ranked[0]
        (sf, ss) = ranked[1] if len(ranked) > 1 else (None, 0.0)
        if bs >= HIGH and (bs - ss) >= 0.10:
            confident.setdefault(bf, []).append((h, bs))
        elif bs >= LOW:
            opts = [bf] + ([sf] if sf and ss >= LOW else [])
            clarifications.append({
                "kind": "header_mapping",
                "question": f"Which field does the column '{h}' represent?",
                "context": {"header": h, "confidence": bs},
                "options": opts + ["ignore"],
            })
        else:
            unmapped.append(h)

    # resolve fields claimed by multiple confident headers
    for field, cands in confident.items():
        cands.sort(key=lambda c: c[1], reverse=True)
        header_map[field] = cands[0][0]
        if len(cands) > 1:
            losers = [c[0] for c in cands[1:]]
            unmapped.extend(losers)
            clarifications.append({
                "kind": "pick_header",
                "question": f"Multiple columns look like '{field}'. Which should be used?",
                "context": {"field": field},
                "options": [cands[0][0]] + losers,
            })

    # fields the user can still assign via a header_mapping question
    deferrable = {
        opt
        for c in clarifications if c["kind"] == "header_mapping"
        for opt in c["options"]
    }

    errors: list[dict] = []
    for field, meta in FIELDS.items():
        if not meta["required"] or field in header_map:
            continue
        if field in deferrable:
            continue
        if unmapped:
            clarifications.append({
                "kind": "pick_header",
                "question": f"No column clearly maps to required field '{field}'. "
                            f"Which column is it?",
                "context": {"field": field},
                "options": unmapped + ["none"],
            })
        else:
            errors.append({
                "type": "missing_required_field",
                "field": field,
                "message": f"No column maps to required field '{field}'. "
                           f"Add a column like: {', '.join(meta['synonyms'][:3])}.",
            })

    return header_map, clarifications, errors
