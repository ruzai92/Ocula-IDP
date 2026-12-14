"""Accuracy mode: compare what Ocula detected with known correct answers (a labels file).
Plain Python, no frappe. This measures real accuracy, unlike the % shown on a result, which is only an estimate.

labels.json (one entry per file name):
{
  "Sample.pdf": {"vendor": "ACME TRADING", "date": "2026-05-04", "total": "2599.00",
               "items": [{"name": "HP XY1002AB", "qty": "1", "amount": "2500.00"}]},
  "multi.pdf": {"pages": {"1": {"vendor": "...", "total": "..."}, "2": {"total": "..."}}}
}
Only the fields you list are scored. Field names are the keys used in results (vendor, reg_no, date, total, ...).
"""
import difflib

from .ai import SCAN_KEYS, _norm, values_match

_SKIP = {"page", "pages", "items"}


def labels_for(entry, page):
    """Correct answers for one page of one file (page 1 unless the entry says otherwise)."""
    if not isinstance(entry, dict):
        return {}
    if isinstance(entry.get("pages"), dict):
        return entry["pages"].get(str(page)) or {}
    return entry if int(entry.get("page", 1)) == int(page) else {}


def score_items(got, want):
    rows, correct = [], 0
    for idx, w in enumerate(want):
        g = got[idx] if idx < len(got) else None
        ok = False
        if g:
            name_ok = (not w.get("name")) or difflib.SequenceMatcher(None, _norm(g.get("name")), _norm(w["name"])).ratio() >= 0.7
            amount_ok = (not w.get("amount")) or values_match("total", g.get("amount"), w["amount"])
            qty_ok = (not w.get("qty")) or str(g.get("qty") or "") == str(w["qty"])
            ok = bool(name_ok and amount_ok and qty_ok)
        correct += ok
        rows.append({"row": idx + 1, "expected": w, "got": g, "status": "correct" if ok else ("missed" if not g else "wrong")})
    return {"expected": len(want), "found": len(got), "correct": correct, "rows": rows}


def score_page(page_result, labels):
    """Score one page: each labelled field is correct, wrong (detected but different) or missed (not detected)."""
    detected = page_result.get("detected", {})
    fields = []
    for key, want in (labels or {}).items():
        if key in _SKIP or key not in SCAN_KEYS:
            continue
        got = (detected.get(key) or {}).get("value")
        if got is None:
            status = "missed"
        else:
            status = "correct" if values_match(key, got, want) else "wrong"
        fields.append({"field": key, "expected": str(want), "got": got, "status": status})
    items = None
    if isinstance(labels.get("items"), list):
        items = score_items(page_result.get("items") or [], labels["items"])
    return {"fields": fields, "items": items}


def summarize(page_scores):
    """Totals over many pages. accuracy_pct = correct / labelled fields."""
    c = w = m = 0
    ie = ic = 0
    for s in page_scores:
        for f in s["fields"]:
            c += f["status"] == "correct"
            w += f["status"] == "wrong"
            m += f["status"] == "missed"
        if s.get("items"):
            ie += s["items"]["expected"]
            ic += s["items"]["correct"]
    total = c + w + m
    return {
        "fields_labelled": total, "correct": c, "wrong": w, "missed": m,
        "accuracy_pct": round(100.0 * c / total, 1) if total else None,
        "item_rows_expected": ie, "item_rows_correct": ic,
        "item_accuracy_pct": round(100.0 * ic / ie, 1) if ie else None,
    }
