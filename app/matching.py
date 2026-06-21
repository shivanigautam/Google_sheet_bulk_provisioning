"""Normalization + fuzzy matching helpers (stdlib only, no heavy deps)."""
from difflib import SequenceMatcher


def norm(s: str) -> str:
    """Lowercase, trim, and collapse separators so 'AWS_Region' == 'aws region'."""
    s = (s or "").strip().lower()
    for ch in ("_", "-", ".", "/"):
        s = s.replace(ch, " ")
    return " ".join(s.split())


def ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, norm(a), norm(b)).ratio()


def best_match(value: str, candidates: dict[str, list[str]]) -> tuple[str | None, float]:
    """
    Match `value` against a {canonical: [aliases]} catalog.
    Returns (canonical_key, confidence 0..1). Exact alias hit -> 1.0.
    """
    nv = norm(value)
    best_key, best_score = None, 0.0
    for key, aliases in candidates.items():
        for alias in aliases:
            score = 1.0 if norm(alias) == nv else ratio(nv, alias)
            if score > best_score:
                best_key, best_score = key, score
    return best_key, round(best_score, 3)


def ranked_matches(value: str, candidates: dict[str, list[str]]) -> list[tuple[str, float]]:
    """Best score per canonical key, sorted high->low. Used for ambiguity checks."""
    scores: dict[str, float] = {}
    nv = norm(value)
    for key, aliases in candidates.items():
        s = max((1.0 if norm(a) == nv else ratio(nv, a)) for a in aliases)
        scores[key] = round(s, 3)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
