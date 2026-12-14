"""Optional AI explanation. Plain Python (no frappe). Disabled unless the admin turns it on.
Only the OCR TEXT and the detected fields are sent, never the image or file."""
import difflib
import json
import re
from datetime import date

PROVIDERS = ("Anthropic", "OpenAI-compatible")
STYLES = {
    "brief": "Explain in 3-5 short sentences what this document is and what was detected.",
    "detailed": "Explain field by field: what was detected, from which line, and how far it can be trusted.",
    "check": "Check for mistakes: compare the detected fields with the OCR text and list values that look wrong or doubtful.",
}


class AiError(Exception):
    pass


def build_prompt(fields, text, style="brief", extra="", max_chars=6000, today=None):
    instr = STYLES.get(style, STYLES["brief"])
    text = (text or "")[:max_chars]
    today = today or date.today()
    return (
        "You review OCR results of Malaysian receipts/invoices. Answer in English, concisely. "
        "Do not invent information that is not in the text. "
        f"Today's date is {today.isoformat()}; a document date on or before today is NOT in the future.\n\n"
        f"Task: {instr}\n{extra or ''}\n\n"
        f"Detected fields (JSON):\n{json.dumps(fields, ensure_ascii=False)}\n\n"
        f"OCR text:\n---\n{text}\n---"
    )


def _note_usage(usage, tin, tout):
    if isinstance(usage, dict):
        usage["input_tokens"] = int(tin) if isinstance(tin, (int, float)) else 0
        usage["output_tokens"] = int(tout) if isinstance(tout, (int, float)) else 0


def estimate_cost(input_tokens, output_tokens, price_in, price_out):
    """Cost in the currency of the prices, which are per 1 million tokens. None when no price is set."""
    if not (price_in or price_out):
        return None
    return round((input_tokens or 0) * (price_in or 0) / 1e6 + (output_tokens or 0) * (price_out or 0) / 1e6, 6)


def call_ai(provider, model, api_key, prompt, base_url=None, timeout=60, post=None, images=None, max_tokens=1024, usage=None):
    """Return the model's text. `post` is injectable for tests (defaults to requests.post).
    `images` is an optional list of (mime_type, base64_text) sent together with the prompt (vision models only).
    `usage`, if a dict, is filled with input_tokens / output_tokens when the provider reports them."""
    if provider not in PROVIDERS:
        raise AiError("Invalid AI provider.")
    if not model:
        raise AiError("AI model is not set in Ocula IDP Settings.")
    if post is None:
        import requests
        post = requests.post
    try:
        if provider == "Anthropic":
            url = (base_url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            r = post(url, timeout=timeout,
                     headers={"x-api-key": api_key or "", "anthropic-version": "2023-06-01",
                              "content-type": "application/json"},
                     json={"model": model, "max_tokens": max_tokens,
                           "messages": [{"role": "user", "content": _anthropic_content(prompt, images)}]})
            data = r.json()
            if r.status_code >= 400:
                raise AiError(_err(data, r.status_code))
            _note_usage(usage, (data.get("usage") or {}).get("input_tokens"), (data.get("usage") or {}).get("output_tokens"))
            return "".join(b.get("text", "") for b in data.get("content", [])).strip()
        url = (base_url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
        headers = {"content-type": "application/json"}
        if api_key:
            headers["authorization"] = "Bearer " + api_key
        r = post(url, timeout=timeout, headers=headers,
                 json={"model": model, "max_tokens": max_tokens,
                       "messages": [{"role": "user", "content": _openai_content(prompt, images)}]})
        data = r.json()
        if r.status_code >= 400:
            raise AiError(_err(data, r.status_code))
        _note_usage(usage, (data.get("usage") or {}).get("prompt_tokens"), (data.get("usage") or {}).get("completion_tokens"))
        return (data["choices"][0]["message"]["content"] or "").strip()
    except AiError:
        raise
    except Exception as e:  # network, JSON, shape errors
        raise AiError(f"AI call failed: {type(e).__name__}") from e


def _err(data, code):
    msg = ""
    if isinstance(data, dict):
        e = data.get("error")
        msg = (e.get("message") if isinstance(e, dict) else e) or ""
    return f"AI returned error {code}: {str(msg)[:200]}"


def _anthropic_content(prompt, images):
    if not images:
        return prompt
    blocks = [{"type": "image", "source": {"type": "base64", "media_type": m, "data": b}} for m, b in images]
    return blocks + [{"type": "text", "text": prompt}]


def _openai_content(prompt, images):
    if not images:
        return prompt
    blocks = [{"type": "text", "text": prompt}]
    blocks += [{"type": "image_url", "image_url": {"url": f"data:{m};base64,{b}"}} for m, b in images]
    return blocks


# ---- "Scan with AI": the model reads the page IMAGE; Ocula compares it with the OCR result ----
SCAN_KEYS = ("vendor", "reg_no", "parent_company", "address", "phone", "receipt_no", "date", "time", "customer", "customer_phone",
             "currency", "subtotal", "discount", "service_charge", "tax", "rounding", "total",
             "payment_method", "amount_paid", "change")
SCAN_LABELS = {
    "vendor": "Shop", "reg_no": "Company no.", "parent_company": "Parent company", "address": "Address",
    "phone": "Phone", "receipt_no": "Invoice / receipt no.", "date": "Date", "time": "Time", "customer": "Customer", "customer_phone": "Customer phone",
    "currency": "Currency", "subtotal": "Subtotal", "discount": "Discount", "service_charge": "Service charge",
    "tax": "Tax (SST)", "rounding": "Rounding", "total": "Total", "payment_method": "Payment method",
    "amount_paid": "Amount paid", "change": "Change",
}
_AMOUNT_KEYS = {"subtotal", "discount", "service_charge", "tax", "rounding", "total", "amount_paid", "change"}


def build_scan_prompt(ocr_text="", extra="", max_chars=3000, today=None):
    today = today or date.today()
    keys = ", ".join(SCAN_KEYS)
    return (
        "You read the IMAGE of a Malaysian receipt or invoice page. Return ONLY one JSON object, no other text.\n"
        f"Keys (use null when a value is not visible, never guess): {keys}, items.\n"
        "Rules: date as YYYY-MM-DD (day first in Malaysia, DD/MM/YYYY). Amounts as plain numbers with 2 decimals, "
        "no currency symbol. currency as a code such as MYR. payment_method as Cash, Card, E-wallet or Online banking. "
        "items is a list of the item rows exactly as printed, each {\"no\", \"code\", \"name\", \"qty\", "
        "\"unit_price\", \"amount\"} with null for missing parts; name is the description without the code. "
        "Copy digits carefully, character by character. If OCR text is given below, trust the image over it (the OCR text may contain misreads). "
        "IMPORTANT: report ONLY what is actually printed on this page. Never calculate, sum, infer or assume a value. "
        "This may be page 1 of several: if the totals, discount, payment lines or change are not printed on this page, "
        "return null for them, even if you could add up the items. A document title such as CASHSALE or CASH SALE is a "
        "document type, NOT a payment method. Only give payment_method, amount_paid and change when a payment line is printed. "
        "Only give currency if RM, MYR or another currency sign is printed. "
        f"Today's date is {today.isoformat()}.\n{extra or ''}"
        + (f"\n\nOCR text (hint only):\n---\n{ocr_text[:max_chars]}\n---" if (ocr_text or "").strip() else "")
    )


def parse_scan_json(answer):
    """Parse the model's JSON answer. Returns a dict or raises AiError."""
    t = (answer or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise AiError("The AI answer was not valid JSON.")
    try:
        data = json.loads(t[a:b + 1])
    except ValueError as e:
        raise AiError("The AI answer was not valid JSON.") from e
    if not isinstance(data, dict):
        raise AiError("The AI answer was not valid JSON.")
    return data


def _num(v):
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(v).replace(",", "")))
    except ValueError:
        return None


def _norm(v):
    return re.sub(r"[^a-z0-9]", "", str(v).lower())


def values_match(key, a, b):
    """True when two readings of the same field agree. Amounts: equal to the cent. Text: ignore case,
    spacing and punctuation; OCR junk around a correct name still counts as a match."""
    if key in _AMOUNT_KEYS:
        x, y = _num(a), _num(b)
        return x is not None and y is not None and abs(x - y) < 0.005
    na, nb = _norm(a), _norm(b)
    if key == "currency" or na == nb:
        return na == nb
    short, long_ = sorted((na, nb), key=len)
    return len(short) >= 5 and (short in long_ or difflib.SequenceMatcher(None, na, nb).ratio() >= 0.9)


_PAYMENT_WORDS = {
    "cash": r"\b(cash|tunai)\b", "card": r"visa|master\s*card|debit|credit|\bcard\b|\bkad\b",
    "e-wallet": r"touch\s*['n]*\s*go|\btng\b|grab|boost|duitnow|\bqr\b|wallet",
    "online banking": r"fpx|online\s*banking|transfer",
}


_AMOUNT_LABELS = {
    "total": r"total|jumlah|amount\s*due|amaun|\bdue\b", "subtotal": r"sub\s*-?\s*total|jumlah\s*kecil|\btotal\b",
    "discount": r"discount|diskaun|\bdis\b|rebate|voucher|promo", "service_charge": r"service|\bcaj\b|\bsvc\b",
    "tax": r"\bsst\b|\btax\b|cukai|\bgst\b", "rounding": r"round|pembulatan",
    "amount_paid": r"\b(cash|tunai|paid|paying|payment|bayaran|tendered|visa|master|debit|credit|card)\b|total",
    "change": r"\bchange\b|\bbaki\b",
}


def in_text(key, value, text):
    """Is this AI value backed by the OCR text? An AI value that is nowhere in the text may have been
    calculated or guessed (for example a total worked out from items, or 'Cash' taken from the word CASHSALE)."""
    text = text or ""
    if not text.strip():
        return True  # nothing to check against
    if key in _AMOUNT_KEYS:
        want = _num(value)
        if want is None:
            return False
        norm = re.sub(r"(?<=\d),(\d{2})(?!\d)", r".\1", text)
        label = re.compile(_AMOUNT_LABELS[key], re.I)
        # the amount must sit on a line with its own label, so one item amount cannot "prove" a made-up total
        for line in norm.splitlines():
            if label.search(line) and any(abs(want - float(a.replace(",", "") + "." + b)) < 0.005
                                          for a, b in re.findall(r"(\d{1,3}(?:,\d{3})*|\d+)\.(\d{2})", line)):
                return True
        return False
    if key == "currency":
        return bool(re.search(r"\bRM\b|\bMYR\b|\bUSD\b|\bSGD\b|\bIDR\b|S\$|US\$|\bRp\b", text))
    if key == "payment_method":
        pat = _PAYMENT_WORDS.get(str(value).strip().lower())
        return bool(pat and re.search(pat, text, re.I))
    if key == "date":
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(value))
        if not m:
            return False
        y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
        return bool(re.search(rf"\b0?{d}\D{{1,3}}0?{mo}\D{{1,3}}(?:{y}|{y[2:]})\b", text))
    if key == "time":
        return str(value)[:5] in text.replace(".", ":")
    nv, nt = _norm(value), _norm(text)
    if not nv:
        return False
    if nv in nt:
        return True
    m = difflib.SequenceMatcher(None, nv, nt, autojunk=False).find_longest_match(0, len(nv), 0, len(nt))
    return m.size >= max(4, int(0.8 * len(nv)))


def compare_fields(ocr_detected, ai, ocr_text=""):
    """Rows comparing the OCR result with the AI image reading.
    status: same | different | AI only | AI unverified | OCR only.
    'different' and 'AI unverified' both mean: check this one. 'AI unverified' = the AI value is not found anywhere
    in the OCR text, so it may have been calculated or guessed."""
    rows = []
    for k in SCAN_KEYS:
        o = (ocr_detected.get(k) or {}).get("value")
        a = ai.get(k)
        a = None if a in (None, "", "null") else str(a)
        if a is not None and k in _AMOUNT_KEYS and _num(a) is not None:
            a = f"{_num(a):.2f}"
        if o is None and a is None:
            continue
        if o is None:
            status = "AI only" if in_text(k, a, ocr_text) else "AI unverified"
        elif a is None:
            status = "OCR only"
        else:
            status = "same" if values_match(k, o, a) else "different"
        rows.append({"field": k, "label": SCAN_LABELS[k], "ocr": o, "ai": a, "status": status})
    return rows


def clean_ai_items(items):
    out = []
    for it in (items or [])[:100] if isinstance(items, list) else []:
        if isinstance(it, dict) and it.get("name"):
            row = {k: ("" if it.get(k) is None else str(it.get(k))) for k in ("no", "code", "name", "qty", "unit_price", "amount")}
            for k in ("unit_price", "amount"):
                n = _num(row[k]) if row[k] else None
                if n is not None:
                    row[k] = f"{n:.2f}"
            out.append(row)
    return out


def scan_to_page(ai, page_no=1):
    """Turn the AI's reading of one page image into a page shaped like an OCR result (no OCR was run).
    The AI gives no confidence, so confidence_pct is None and status is "ai": the page shows "AI-read, check"."""
    detected, missing = {}, []
    for k in SCAN_KEYS:
        v = ai.get(k) if isinstance(ai, dict) else None
        v = None if v in (None, "", "null") else str(v).strip()
        if v is not None and k in _AMOUNT_KEYS and _num(v) is not None:
            v = f"{_num(v):.2f}"
        if v:
            detected[k] = {"label": SCAN_LABELS[k], "value": v, "confidence_pct": None, "status": "ai"}
        else:
            missing.append(SCAN_LABELS[k])
    items = clean_ai_items(ai.get("items") if isinstance(ai, dict) else None)
    if items:
        detected["items"] = {"label": "Items", "value": f"{len(items)} item(s)", "confidence_pct": None, "status": "ai"}
    else:
        missing.append("Items")
    kind = "receipt/invoice" if ("total" in detected or "date" in detected or "vendor" in detected) else "unknown"
    return {
        "page": page_no, "detected": detected, "items": items, "table": None, "not_detected": missing,
        "detected_count": len(detected), "total_fields": len(SCAN_KEYS) + 1, "page_kind": kind,
        "text_source": "AI image reading (no OCR was run)", "rotated_degrees": 0, "doubtful": [],
        "remarks": ["Read directly by the AI from the page image. There is no OCR result to compare with, so check every value."],
        "note": "AI reading: no confidence % is available. AI can misread digits, so check values that matter.",
    }
