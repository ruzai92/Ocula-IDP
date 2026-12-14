"""Level 2 fields: the user names a label and a type, Ocula looks for it. Plain rules, no AI, no frappe.

One definition per line (Ocula IDP Settings > Custom fields):

    PO No.                      -> text after the label (type defaults to text)
    Delivery date | date
    Claim amount | amount
    Contact | phone
    Batch | number
    Ref | regex | Ref[:\\s]+([A-Z0-9-]+)

Types: text, amount, date, phone, number, regex (the first group, or the whole match, is the value).
"""
import re

from .extractors import _DATE_ANY, _iso
from .models import FOUND, FieldResult

KINDS = ("text", "amount", "date", "phone", "number", "regex")
MAX_DEFS = 30
MAX_TEXT = 20000
_AMT = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}\b")
_PHONE = re.compile(r"(?<!\d)\+?\d{2,4}[\s-]?\d{3,4}[\s-]?\d{3,5}(?!\d)")
_NUM = re.compile(r"[A-Za-z]*\d[\w-]*")


def slug(label):
    return "custom_" + (re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "field")


def parse_defs(raw):
    """Turn the settings text into definitions. Bad lines are skipped, not fatal. Returns (defs, problems)."""
    defs, problems, seen = [], [], set()
    for n, line in enumerate((raw or "").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|", 2)]
        label = parts[0][:60]
        kind = (parts[1].lower() if len(parts) > 1 and parts[1] else "text")
        pattern = parts[2] if len(parts) > 2 else ""
        if not label:
            problems.append(f"Line {n}: no label.")
            continue
        if kind not in KINDS:
            problems.append(f"Line {n}: unknown type '{kind}' (use {', '.join(KINDS)}).")
            continue
        rx = None
        if kind == "regex":
            if not pattern or len(pattern) > 120:
                problems.append(f"Line {n}: a regex type needs a pattern of at most 120 characters.")
                continue
            if re.search(r"\([^)]*[+*{|][^)]*\)\s*[+*{]", pattern):
                problems.append(f"Line {n}: the pattern repeats a repeated group, which can hang. Simplify it.")
                continue
            if len(re.findall(r"[+*]|\{\d+,\}", pattern)) > 2:
                problems.append(f"Line {n}: the pattern has too many open-ended repeats (+ or *), which can hang. Use at most 2.")
                continue
            try:
                rx = re.compile(pattern, re.I)
            except re.error as e:
                problems.append(f"Line {n}: the pattern is not valid ({e}).")
                continue
        key = slug(label)
        if key in seen:
            problems.append(f"Line {n}: '{label}' is already defined.")
            continue
        seen.add(key)
        defs.append({"key": key, "label": label, "kind": kind, "regex": rx})
        if len(defs) >= MAX_DEFS:
            problems.append(f"Only the first {MAX_DEFS} custom fields are used.")
            break
    return defs, problems


def _label_re(label):
    words = [re.escape(w) for w in label.split()]
    return re.compile(r"(?<![A-Za-z0-9])" + r"\s*".join(words) + r"(?![A-Za-z0-9])", re.I)


def _take(kind, s):
    """Value of the given kind at the start of the string s (after the label), or None."""
    s = s.strip()
    if kind == "amount":
        m = _AMT.search(s)
        return m.group(0).replace(",", "") if m else None
    if kind == "date":
        m = _DATE_ANY.search(s)
        return _iso(m) if m else None
    if kind == "phone":
        m = _PHONE.search(s)
        return re.sub(r"\s+", "", m.group(0)) if m else None
    if kind == "number":
        m = _NUM.search(s)
        return m.group(0) if m else None
    s = re.split(r"\s{2,}|\t|\|", s)[0].strip(" :.-#")
    return s[:80] or None


def _find(d, lines):
    if d["kind"] == "regex":
        for line in lines:
            m = d["regex"].search(line[:300])
            if m:
                v = (m.group(1) if m.re.groups and m.group(1) else m.group(0)).strip()
                if v:
                    return FieldResult(d["key"], v[:120], 0.75, FOUND, line)
        return None
    lre = _label_re(d["label"])
    for i, line in enumerate(lines):
        m = lre.search(line)
        if not m:
            continue
        v = _take(d["kind"], line[m.end():].lstrip(" :.-#\t"))
        if v:
            return FieldResult(d["key"], v, 0.85, FOUND, line)
        if i + 1 < len(lines):  # value printed on the next line
            v = _take(d["kind"], lines[i + 1])
            if v:
                return FieldResult(d["key"], v, 0.6, FOUND, lines[i + 1])
    return None


def extract_custom(text, defs):
    """{key: FieldResult} for every definition (missing ones are returned as not found)."""
    lines = [ln[:500] for ln in (text or "")[:MAX_TEXT].splitlines() if ln.strip()]  # a long line must not slow the rules
    out = {}
    for d in defs or []:
        out[d["key"]] = _find(d, lines) or FieldResult.missing(d["key"])
    return out
