"""Cross-checks and completeness scoring."""
import re
from datetime import date, datetime

from .extractors import EXPECTED, NICE_TO_HAVE, _AMOUNT, _lines
from .models import FOUND, LOW_CONFIDENCE, NOT_FOUND

DEFAULT_LOW_CONF = 0.6


def apply_threshold(results, threshold=DEFAULT_LOW_CONF):
    for r in results.values():
        if r.status == FOUND and r.confidence < threshold:
            r.status = LOW_CONFIDENCE
    return results


def check_date(results, today=None):
    r = results.get("date")
    if not r or not r.value:
        return None
    try:
        d = datetime.strptime(r.value, "%Y-%m-%d").date()
    except ValueError:
        return False
    return d <= (today or date.today())


def check_item_sum(text, results, tolerance=0.05):
    """Items (lines ending in amount, excluding total/tax/etc lines) + tax ~= total.
    Returns True/False, or None when it cannot be checked."""
    total = results.get("total")
    if not total or not total.value:
        return None
    skip = re.compile(r"(total|jumlah|sst|cukai|tax|tunai|cash|change|baki|round|pembulatan|amaun|card|kad)", re.I)
    items = 0.0
    n = 0
    for line in _lines(text):
        if skip.search(line):
            continue
        m = re.search(_AMOUNT + r"\s*$", line)
        if m:
            items += float(m.group(1).replace(",", "") + "." + m.group(2))
            n += 1
    if n == 0:
        return None
    try:
        tax = float(results["tax"].value) if results.get("tax") and results["tax"].value else 0.0
        t = float(total.value)
    except ValueError:
        return None
    return abs(items + tax - t) <= tolerance or abs(items - t) <= tolerance


def completeness(results):
    """Percent of EXPECTED fields with status 'found' (low-confidence counts as not found)."""
    got = sum(1 for n in EXPECTED if results[n].status == FOUND)
    return round(100.0 * got / len(EXPECTED), 1)


def build_report(text, results, threshold=DEFAULT_LOW_CONF, today=None):
    apply_threshold(results, threshold)
    return {
        "completeness_pct": completeness(results),
        "expected_fields": list(EXPECTED),
        "nice_to_have_fields": list(NICE_TO_HAVE),
        "fields": {n: {"value": r.value, "status": r.status, "confidence": r.confidence} for n, r in results.items()},
        "checks": {"date_valid": check_date(results, today), "item_sum_matches_total": check_item_sum(text, results)},
        "note": "Confidence is a heuristic, not true accuracy. Synthetic test data is not real-world accuracy.",
    }
