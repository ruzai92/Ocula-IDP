"""detect(): return whatever can be detected. No mandatory fields, no pass/fail."""
from datetime import date

from . import extractors as ex
from .models import FOUND, LOW_CONFIDENCE, FieldResult
from .validators import DEFAULT_LOW_CONF, apply_threshold, check_date, check_item_sum

# Order only for display. Nothing here is mandatory.
DISPLAY = ("vendor", "reg_no", "parent_company", "address", "phone",
           "receipt_no", "date", "time", "customer", "customer_phone", "currency", "items",
           "subtotal", "discount", "service_charge", "tax", "rounding", "total",
           "payment_method", "amount_paid", "change")
LABELS = {
    "vendor": "Shop", "reg_no": "Company no.", "date": "Date", "total": "Total",
    "parent_company": "Parent company", "tax": "Tax (SST)", "phone": "Phone", "address": "Address",
    "receipt_no": "Invoice / receipt no.", "time": "Time", "customer": "Customer", "customer_phone": "Customer phone", "currency": "Currency",
    "items": "Items", "subtotal": "Subtotal", "discount": "Discount", "service_charge": "Service charge",
    "rounding": "Rounding", "payment_method": "Payment method", "amount_paid": "Amount paid", "change": "Change",
}
NOTE = ("% is a rule-based confidence estimate, not real accuracy. "
        "Real accuracy needs a comparison against known correct answers.")


def _num(r):
    try:
        return float(r.value) if r is not None and r.value else None
    except ValueError:
        return None


def _cross_check(results):
    """Compare the amounts with each other. Fixes a total only when two independent amounts agree against it.
    Returns the reasons why a result is doubtful (used to offer / run the AI image scan)."""
    why = []
    tot, sub, tax, rnd = (_num(results.get(k)) for k in ("total", "subtotal", "tax", "rounding"))
    paid, chg = _num(results.get("amount_paid")), _num(results.get("change"))
    cash_c = round(paid - chg, 2) if paid is not None and chg is not None and paid - chg > 0 else None
    sub_c = [round(sub + (tax or 0.0) + (rnd or 0.0), 2), round(sub + (tax or 0.0), 2)] if sub is not None else []
    cands = ([cash_c] if cash_c is not None else []) + sub_c
    if tot is None:
        why.append("no total found")
    else:
        if cands and not any(abs(c - tot) <= 0.06 for c in cands):
            # two INDEPENDENT sources (cash - change, subtotal + tax) that agree beat a lone total
            best = next((c for c in sub_c if cash_c is not None and abs(c - cash_c) <= 0.06), None)
            if best is not None:
                r = results["total"]
                r.value, r.confidence, r.source = f"{best:.2f}", 0.65, "amounts agree (cash - change, subtotal + tax)"
            else:
                why.append("total does not match the other amounts")
                results["total"].confidence = min(results["total"].confidence, 0.5)
        elif cands:
            results["total"].confidence = min(0.95, results["total"].confidence + 0.1)
    v = results.get("vendor")
    if v is None or not v.value:
        why.append("no shop name found")
    return why


def detect(text, low_conf=DEFAULT_LOW_CONF, today=None, custom=None):
    """`custom` is an optional list of parsed Level 2 definitions (see core.custom.parse_defs)."""
    results = ex.extract_all(text)
    table = ex.extract_table(text)
    if table:
        # A list of purchases (title + table): the rows are the content. A single document date, receipt no. or
        # "items" would be misleading here, so leave them out and report the table's own total instead.
        for k in ("items", "date", "receipt_no", "time", "vendor", "address"):
            results[k] = FieldResult.missing(k)
        if results["total"].status != FOUND and table["total"] is not None:
            results["total"] = FieldResult("total", table["total"], 0.6, FOUND, "table total")
    doubtful = [] if table else _cross_check(results)
    results = apply_threshold(results, low_conf)
    detected, not_detected, remarks = {}, [], []
    for name in DISPLAY:
        r = results[name]
        if r.status in (FOUND, LOW_CONFIDENCE):
            detected[name] = {
                "label": LABELS[name], "value": r.value,
                "confidence_pct": round(r.confidence * 100),
                "status": r.status,
                "source": (r.source or "")[:200],  # the line the value was read from
            }
            if r.status == LOW_CONFIDENCE:
                remarks.append(f"{LABELS[name]}: low confidence, please check.")
        else:
            not_detected.append(name)
    custom_count, custom_missing = 0, []
    if custom:
        from .custom import extract_custom
        custom_count = len(custom)
        for d in custom:
            r = extract_custom(text, [d])[d["key"]]
            if r.status == FOUND:
                low = r.confidence < low_conf
                detected[d["key"]] = {"label": d["label"], "value": r.value, "confidence_pct": round(r.confidence * 100),
                                      "status": LOW_CONFIDENCE if low else FOUND, "custom": True,
                                      "source": (r.source or "")[:200]}
                if low:
                    remarks.append(f"{d['label']}: low confidence, please check.")
            else:
                custom_missing.append(d["label"])
    d_ok = check_date(results, today)
    if d_ok is False:
        remarks.append("Date is invalid or in the future.")
    s_ok = None if table else check_item_sum(text, results)
    if s_ok is False:
        remarks.append("Item amounts do not add up to the total.")
    if table:
        if table["sum_matches_total"] is False:
            remarks.append(f"The rows add up to {table['sum_of_rows']} but the table total is {table['total']}. "
                           "A row may be missing or misread.")
        elif table["total"] is None:
            remarks.append("No table total was found, so the rows could not be checked against one.")
        for g in table.get("groups") or []:
            if g["sum_matches_subtotal"] is False:
                remarks.append(f"Group '{g['name']}': the rows add up to {g['sum_of_rows']} but its total line says "
                               f"{g['subtotal']}. A row may be missing or misread.")
    if not detected and not table:
        remarks.append("Nothing detected. This may not be a receipt/invoice, or the OCR text is empty.")
    return {
        "detected": detected,
        "items": ex.extract_item_lines(text) if "items" in detected else [],
        "table": table,
        "not_detected": [LABELS[n] for n in not_detected] + custom_missing,
        "detected_count": len(detected),
        "total_fields": len(DISPLAY) + custom_count,
        "checks": {"date_valid": d_ok, "item_sum_matches_total": s_ok},
        "doubtful": doubtful,
        "remarks": remarks,
        "note": NOTE,
    }
