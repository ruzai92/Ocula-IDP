"""Field extractors: text in -> FieldResult out. No OCR, no frappe."""
import re
from datetime import date

from .models import FOUND, FieldResult

MONTHS = {
    "jan": 1, "januari": 1, "january": 1,
    "feb": 2, "februari": 2, "february": 2,
    "mac": 3, "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "mei": 5, "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "julai": 7, "july": 7,
    "ogos": 8, "ogo": 8, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "okt": 10, "oct": 10, "oktober": 10, "october": 10,
    "nov": 11, "november": 11,
    "dis": 12, "dec": 12, "disember": 12, "december": 12,
}

_AMOUNT = r"(\d{1,3}(?:,\d{3})*|\d+)\.(\d{2})"


def _lines(text):
    return [l.strip()[:500] for l in (text or "").splitlines() if l.strip()]


def _amount(s):
    m = re.search(_AMOUNT, s)
    if not m:
        return None
    return float(m.group(1).replace(",", "") + "." + m.group(2))


def _valid(y, mo, d):
    try:
        date(y, mo, d)
        return True
    except ValueError:
        return False


def _year(y):
    y = int(y)
    return y + 2000 if y < 100 else y


def extract_date(text):
    """Return ISO date (YYYY-MM-DD). DD/MM/YYYY order (Malaysia)."""
    for line in _lines(text):
        m = re.search(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4}|\d{2})\b", line)
        if m:
            d, mo, y = int(m.group(1)), int(m.group(2)), _year(m.group(3))
            if _valid(y, mo, d):
                return FieldResult("date", f"{y:04d}-{mo:02d}-{d:02d}", 0.9, FOUND, line)
            if _valid(y, d, mo) and mo > 12:  # printed as MM/DD/YYYY
                return FieldResult("date", f"{y:04d}-{d:02d}-{mo:02d}", 0.6, FOUND, line)
        m = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(\d{4}|\d{2})\b", line)
        if m and m.group(2).lower() in MONTHS:
            d, mo, y = int(m.group(1)), MONTHS[m.group(2).lower()], _year(m.group(3))
            if _valid(y, mo, d):
                return FieldResult("date", f"{y:04d}-{mo:02d}-{d:02d}", 0.9, FOUND, line)
    return FieldResult.missing("date")


_TOTAL_KEYS = re.compile(r"(grand\s*total|jumlah\s*besar|jumlah|total|amount\s*due|amaun)", re.I)
_NOT_TOTAL = re.compile(r"(sub\s*total|jumlah\s*kecil|total\s*(sst|tax|cukai)|total\s*\(?\s*excl|sst|cukai|tax|change|baki|tunai|cash)", re.I)


# the amount to pay after rounding: "TOTAL ROUNDED", "Rounded Total", "Net total", "Jumlah bulat"
_ROUNDED_TOTAL = re.compile(r"(round\w*[^0-9]{0,12}total|total[^0-9]{0,12}round\w*|n[ae]tt?\s*(?:total|amount)|jumlah\s*bulat)", re.I)
_COMMA_DEC = re.compile(r"(?<![\d,])(\d{1,5}),(\d{2})(?!\d)")


def _amount_loose(line):
    """Like _amount, but also reads an OCR'd comma decimal (33,90)."""
    v = _amount(line)
    if v is not None:
        return v
    m = _COMMA_DEC.search(line)
    return float(m.group(1) + "." + m.group(2)) if m else None


_SUMMARY_HEAD = re.compile(r"((gst|tax|sst)\s*summar|\bamount\b[^\n]{0,12}\btax\b)", re.I)


def _total_from_cash(text):
    """No TOTAL line, but SUBTOTAL equals cash given minus change: that is what was paid."""
    sub, paid, chg = extract_subtotal(text), extract_amount_paid(text), extract_change(text)
    try:
        s, p, c = float(sub.value), float(paid.value), float(chg.value)
    except (TypeError, ValueError):
        return None
    if abs((p - c) - s) < 0.011:
        return (s, sub.source, 0.6)
    return None


def extract_total(text):
    best, rounded = None, None
    for line in _lines(text):
        if (best or rounded) and _SUMMARY_HEAD.search(line):
            break  # the tax summary table under the receipt repeats amounts: the total was already seen
        if _TOTAL_KEYS.search(line) and not _NOT_TOTAL.search(line) and not _ROUNDED_TOTAL.search(line):
            v = _amount(line)
            if v is not None:
                conf = 0.9 if re.search(r"grand|besar", line, re.I) else 0.8
                best = (v, line, conf)  # last matching line wins (grand total is usually last)
        if _ROUNDED_TOTAL.search(line) and not _NOT_TOTAL.search(line):
            v = _amount_loose(line)
            if v is not None:
                rounded = (v, line, 0.85)  # the rounded total is what is actually paid: it beats a plain TOTAL line
    if rounded and best and 0.10 < abs(rounded[0] - best[0]) <= 1.00:
        rounded = None  # rounding is a few sen: a bigger gap means a misread digit, so trust the plain TOTAL line
    best = rounded or best or _total_from_cash(text)
    if not best:
        return FieldResult.missing("total")
    return FieldResult("total", f"{best[0]:.2f}", best[2], FOUND, best[1])


def extract_tax(text):
    for line in _lines(text):
        if re.search(r"\b(sst|cukai|tax|gst)\b", line, re.I) and not re.search(
            r"(no\.?|reg|id)\s*[:.]?\s*[A-Z]\d{2}-\d{4}-\d{8}", line, re.I
        ):
            amounts = re.findall(_AMOUNT, line)
            if amounts:
                g = amounts[-1]
                v = float(g[0].replace(",", "") + "." + g[1])
                return FieldResult("tax", f"{v:.2f}", 0.8, FOUND, line)
    return FieldResult.missing("tax")


def extract_reg_no(text):
    """SST no. (e.g. W10-1808-32000123) or SSM no. (12 digits or old format with check letter)."""
    for line in _lines(text):
        m = re.search(r"\b([A-Z]\d{2}-\d{4}-\d{8})\b", line)
        if m:
            return FieldResult("reg_no", m.group(1), 0.9, FOUND, line)
    for line in _lines(text):
        if re.search(r"\b(ssm|roc|co\.?\s*reg|reg(istration)?\.?\s*no|no\.?\s*daftar|sst\s*(id|no))", line, re.I):
            m = re.search(r"\b(\d{12}|\d{5,7}-?[A-Z])\b", line)
            if m:
                return FieldResult("reg_no", m.group(1), 0.8, FOUND, line)
            m = re.search(r"\((\d{5,7}-?[A-Z])\)", line)
            if m:
                return FieldResult("reg_no", m.group(1), 0.7, FOUND, line)
    # company no. in brackets after the company name, e.g. "NORTHWIND SDN BHD (123456-A)"
    for line in _lines(text):
        m = re.search(r"(?:s[do]n\.?\s*bhd|berhad|\bbhd)\.?\s*\(?\s*(\d{5,7}\s?-\s?[A-Z]|\d{12})\s*\)?", line, re.I)
        if m:
            return FieldResult("reg_no", re.sub(r"\s+", "", m.group(1)).upper(), 0.7, FOUND, line)
    # bare bracketed 12-digit SSM no. on its own line, e.g. "(201501006840)"
    for line in _lines(text)[:8]:
        m = re.fullmatch(r"\(?\s*(\d{12})\s*\)?", line)
        if m:
            return FieldResult("reg_no", m.group(1), 0.7, FOUND, line)
    return FieldResult.missing("reg_no")


_VENDOR_SKIP = re.compile(
    r"(receipt|resit|invois|invoice|tel\b|phone|fax|www\.|http|@|\d{2}[/\-]\d{2}[/\-]\d{2,4}|ssm|sst|reg\b|tin\b|msic|cashsale|cash sale)", re.I
)
_PARENT = re.compile(r"wholly\s+owned|subsidiary|anak\s+syarikat|milik\s+penuh", re.I)
_REG_SUFFIX = re.compile(r"\s*[-\u2013:]?\s*\(?\s*(\d{5,7}\s?-\s?[A-Z]|\d{12})\s*\)?\s*$")


def _clean_vendor_line(line):
    line = _REG_SUFFIX.sub("", line)
    line = re.sub(r"^[^A-Za-z0-9(]+", "", line)  # OCR noise at the start
    return line.strip(" -:|_.,'\"")


def extract_parent_company(text):
    """'(WHOLLY OWNED BY X SDN BHD (123456-W))' -> 'X SDN BHD'. Not the shop name."""
    for line in _lines(text)[:6]:
        m = _PARENT.search(line)
        if m:
            rest = line[m.end():]
            rest = re.sub(r"^\s*by\s*|^\s*oleh\s*", "", rest, flags=re.I)
            rest = re.sub(r"\s*\(?\s*\d{5,7}\s?-\s?[A-Z]\s*\)?.*$", "", rest)
            rest = rest.strip(" ()-:.")
            rest = re.sub(r"\bS[O0D]N\b", "SDN", rest)  # common OCR slip: SON/S0N -> SDN
            if len(rest) >= 4:
                return FieldResult("parent_company", rest, 0.7, FOUND, line)
    return FieldResult.missing("parent_company")


_COMPANY_WORD = re.compile(
    r"(sdn\.?\s*bhd|\bsdn\b|\bbhd\b|berhad|enterprise|restoran|restaurant|kedai|cafe|mart\b|trading|image|corner|multimedia|hardware|"
    r"gallery|machinery|stationery|resources|industries|holdings|services|perniagaan|kopitiam|bistro|bakery|farmasi|pharmacy|"
    r"motor|petro|supermarket|\bplt\b|\bltd\b|\binc\b)", re.I)


def _upper_ratio(s):
    letters = [c for c in s if c.isalpha()]
    return sum(c.isupper() for c in letters) / max(len(letters), 1)


_ADDRESS_LINE = re.compile(
    r"\b(jalan|jln|lorong|persiaran|selangor|johor|kuala lumpur|darul ehsan|pulau pinang|sabah|sarawak)\b|\b\d{5}\b", re.I)
_ADDRESS_WORD = re.compile(r"\b(jalan|jln|lorong|taman|lot|persiaran|no\.?)\b|\d", re.I)


def extract_vendor(text):
    cands = []
    lines = _lines(text)
    for idx, line in enumerate(lines[:8]):
        if _PARENT.search(line) or _VENDOR_SKIP.search(line):
            continue
        cleaned = _clean_vendor_line(line)
        letters = sum(c.isalpha() for c in cleaned)
        if letters >= 4 and letters / max(len(cleaned), 1) > 0.6:
            cands.append((cleaned, line, idx))
    if not cands:
        return FieldResult.missing("vendor")
    first = cands[0]
    # Usual case: the first plain line is the shop. Exception: a line with (almost) no capitals, such as a person's
    # name printed above the logo, is skipped when a later line reads like a company name.
    if first[2] < 6 and _upper_ratio(first[0]) < 0.15 and not _COMPANY_WORD.search(first[0]):
        for cleaned, line, idx in cands[1:]:
            if _COMPANY_WORD.search(cleaned):
                return FieldResult("vendor", cleaned, 0.65, FOUND, line)
        for cleaned, line, idx in cands[1:]:
            if idx < 6 and _upper_ratio(cleaned) >= 0.8 and not _ADDRESS_WORD.search(cleaned):
                return FieldResult("vendor", cleaned, 0.55, FOUND, line)
    if not _COMPANY_WORD.search(first[0]):
        weak_first = (_ADDRESS_LINE.search(first[0]) or len(first[0].split()) <= 2 or _upper_ratio(first[0]) < 0.5)
        if weak_first:
            for cleaned, line, idx in cands[1:]:
                bare = re.sub(r"(?i)sdn|bhd|berhad|ltd|inc|plt|[^a-z]", "", cleaned)
                if idx < 6 and _COMPANY_WORD.search(cleaned) and len(bare) >= 4:  # not just a suffix line
                    return FieldResult("vendor", cleaned, 0.6, FOUND, line)
        if _ADDRESS_LINE.search(first[0]):
            return FieldResult.missing("vendor")  # the shop name is not in the text (logo?); an address line is never the shop
    cleaned, line, idx = first
    if idx >= 6:
        return FieldResult.missing("vendor")
    return FieldResult("vendor", cleaned, 0.7 if _COMPANY_WORD.search(cleaned) else 0.55, FOUND, line)


def extract_phone(text):
    """Malaysian phone: +60-88-000111, 03-2345 6789, 012-838 7789, 013-5550123."""
    pat = re.compile(r"(\+?60[\s\-]?\d{1,2}[\s\-]?\d{3,4}[\s\-]?\d{3,4}|\b0\d{1,2}[\s\-]?\d{3,4}[\s\-]?\d{3,4}\b)")
    for line in _lines(text):
        m = pat.search(line)
        if not m:
            continue
        exact = re.search(r"(tel|phone|hp|call|fon|sales|no)", line, re.I)
        slip = re.search(r"\b(te[tl1i]|t[e3]l)\b", line, re.I)  # OCR slips of "Tel"
        if exact or slip:
            digits = re.sub(r"[\s]+", "", m.group(1))
            if len(re.sub(r"\D", "", digits)) >= 9:
                return FieldResult("phone", digits, 0.8 if exact else 0.55, FOUND, line)
    return FieldResult.missing("phone")


_ADDR_START = re.compile(r"\b(jalan|jln|lorong|taman|lot|no\.?\s*\d+|persiaran)\b", re.I)
_ADDR_PART = re.compile(
    r"(\b(jalan|jln|lorong|taman|tmn|lot|persiaran|bandar|kawasan|seksyen|section|mukim|kampung|kg|batu|km)\b|\b\d{5}\b|"
    r"\b(johor|selangor|kedah|kelantan|melaka|malacca|negeri\s*sembilan|pahang|perak|perlis|penang|pulau\s*pinang|sabah|sarawak|"
    r"terengganu|kuala\s*lumpur|kl|putrajaya|labuan|malaysia|shah\s*alam|klang|petaling\s*jaya|bahru)\b)", re.I)
_ADDR_STOP = re.compile(
    r"(\btel\b|\bfax\b|phone|\bgst\b|\bsst\b|\broc\b|\breg\b|co\.?\s*reg|www\.|http|@|invoice|receipt|resit|\bbill\b|"
    r"\bdate\b|cashier|\bdoc|\d+\.\d{2}\b|\btin\b|msic)", re.I)


def extract_address(text):
    """The street address, joined over its lines (up to 4) when the next lines continue it (street, town, postcode, state)."""
    lines = _lines(text)
    for i, line in enumerate(lines[:10]):
        if re.search(r"\b(tin|msic)\b", line, re.I) or _COMPANY_WORD.search(line):
            continue  # a company-name line is the shop, even when it contains TAMAN
        if _ADDR_START.search(line) or re.search(r"\b\d{5}\b", line):
            parts = [line]
            for nxt in lines[i + 1:i + 4]:
                if _ADDR_STOP.search(nxt):
                    break
                if parts[-1].rstrip().endswith(",") or _ADDR_PART.search(nxt):
                    parts.append(nxt)
                else:
                    break
            joined = re.sub(r"\s+", " ", " ".join(x.strip(" |_") for x in parts)).strip()
            return FieldResult("address", joined, 0.6, FOUND, line)
    return FieldResult.missing("address")


def _amount_line(name, pattern, text, conf=0.8, exclude=None):
    """First line matching `pattern` (and not `exclude`) that carries an amount."""
    for line in _lines(text):
        m = re.search(pattern, line, re.I)
        if m and not (exclude and re.search(exclude, line, re.I)):
            norm = re.sub(r"(?<=\d),(\d{2})(?!\d)", r".\1", line)  # 2500,00 -> 2500.00 (same length, so m.end() still fits)
            amounts = re.findall(_AMOUNT, norm[m.end():]) or re.findall(_AMOUNT, norm)
            if amounts:
                g = amounts[0] if re.findall(_AMOUNT, norm[m.end():]) else amounts[-1]  # first amount after the label
                return FieldResult(name, f"{float(g[0].replace(',', '') + '.' + g[1]):.2f}", conf, FOUND, line)
    return FieldResult.missing(name)


def extract_receipt_no(text):
    """Invoice / receipt / bill / order number. The value must contain a digit and is not a date."""
    pat = re.compile(
        r"(?:invoice|invois|receipt|resit|bill|inv|doc(?:ument)?|order|trans(?:action)?|ref(?:erence)?|slip)"
        r"\s*(?:no\.?|number|num|#|id)?\s*[:#.\-]?\s*([A-Z0-9][A-Z0-9\-/]{2,25})", re.I)
    for line in _lines(text):
        if re.search(r"\b(sst|ssm|tin|msic|tel|fax)\b", line, re.I):
            continue
        for m in pat.finditer(line):
            v = m.group(1)
            if re.search(r"\d", v) and not re.fullmatch(r"\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}", v):
                return FieldResult("receipt_no", v.upper(), 0.7, FOUND, line)
    # Receipts that print only "NO : ABC-PCI-1000003/2000003" (no word "invoice"): needs a code of 6+ characters with a digit
    for line in _lines(text):
        if re.search(r"\b(a/?i?c|acc(?:ount)?|sst|ssm|tin|msic)\b", line, re.I):
            continue  # (a "Tel:" in front is fine: OCR often merges the line with the one above)
        for m in re.finditer(r"\bno[\W_]{0,12}([A-Z0-9][A-Z0-9\-/]{5,30})", line, re.I):
            v = m.group(1)
            if re.search(r"\d", v) and not re.fullmatch(r"\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}", v):
                return FieldResult("receipt_no", v.upper(), 0.6, FOUND, line)
    return FieldResult.missing("receipt_no")


def extract_time(text):
    for line in _lines(text):
        m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?\s*([AaPp][Mm])?\b", line)
        if m:
            h, mi, s, ap = int(m.group(1)), m.group(2), m.group(3), (m.group(4) or "").upper()
            if ap == "PM" and h < 12:
                h += 12
            if ap == "AM" and h == 12:
                h = 0
            return FieldResult("time", f"{h:02d}:{mi}" + (f":{s}" if s else ""), 0.75, FOUND, line)
    return FieldResult.missing("time")


def extract_subtotal(text):
    return _amount_line("subtotal", r"sub\s*-?\s*total|jumlah\s*kecil", text)


def extract_discount(text):
    return _amount_line("discount", r"discount|diskaun|rebate|voucher|promo", text, 0.7)


def extract_service_charge(text):
    return _amount_line("service_charge", r"service\s*charge|caj\s*perkhidmatan|\bsvc\b", text, 0.75)


def extract_rounding(text):
    return _amount_line("rounding", r"round(?:ing)?|pembulatan", text, 0.75)


def extract_amount_paid(text):
    return _amount_line("amount_paid", r"\b(cash|tunai|tendered|paid|paying|payment|bayaran|visa|master\s*card|mastercard|debit|credit|card)\b",
                        text, 0.7, exclude=r"change|baki|sale|jualan|total")


def extract_change(text):
    return _amount_line("change", r"\bchange\b|\bbaki\b", text, 0.75)


_PAYMENTS = (
    ("E-wallet", r"touch\s*['n]*\s*go|\btng\b|grab\s*pay|boost|shopee\s*pay|duitnow|qr\s*pay|pay\s*by\s*qr|e-?wallet|bigpay|merchant\s*type[^\n]*\bqr\b"),
    ("Online banking", r"online\s*banking|\bfpx\b|transfer"),
    ("Card", r"\b(visa|master\s*card|mastercard|debit|credit|amex|card|kad)\b"),
)


def extract_payment_method(text):
    lines = _lines(text)
    for label, pat in _PAYMENTS:
        for line in lines:
            if re.search(pat, line, re.I):
                return FieldResult("payment_method", label, 0.7, FOUND, line)
    for line in lines:
        if re.search(r"\b(cash|tunai)\b", line, re.I) and re.search(_AMOUNT, line) and not re.search(r"sale|jualan", line, re.I):
            return FieldResult("payment_method", "Cash", 0.6, FOUND, line)
    return FieldResult.missing("payment_method")


_CURRENCIES = (("MYR", r"\bRM\b|\bMYR\b"), ("SGD", r"\bSGD\b|\bS\$"), ("USD", r"\bUSD\b|\bUS\$"), ("IDR", r"\bIDR\b|\bRp\b"))


def extract_currency(text):
    t = text or ""
    for code, pat in _CURRENCIES:
        m = re.search(pat, t)
        if m:
            return FieldResult("currency", code, 0.8, FOUND, m.group(0))
    return FieldResult.missing("currency")


_CUSTOMER = re.compile(
    r"^\W*(?:(?:customer(?:\s*name)?|cust(?:omer)?\.?|nama(?:\s*pelanggan)?|pelanggan|bill(?:ed)?\s*to|sold\s*to|kepada|attn)"
    r"(?:\s*[:\-]\s*|\s{2,})|name\s*[:\-]\s*)(.+)$", re.I)  # two spaces = a spreadsheet label/value pair


def extract_customer(text):
    """Customer name, only when printed with a label (Customer:, Nama:, Bill to:, ...)."""
    for line in _lines(text):
        m = _CUSTOMER.match(line)
        if m:
            v = m.group(1).strip(" -:|_.,'\"")
            letters = sum(c.isalpha() for c in v)
            if letters >= 3 and letters / max(len(v), 1) > 0.6:
                return FieldResult("customer", v, 0.65, FOUND, line)
    # Layout without a label: the customer name sits on the CASHSALE line (before the word) or on the line just above it
    lines = _lines(text)
    for i, line in enumerate(lines):
        m = re.search(r"cash\s*sale", line, re.I)
        if not m:
            continue
        lead = line[:m.start()].strip(" -:|_.,'\"")
        cands = [lead] if sum(c.isalpha() for c in lead) >= 3 else ([lines[i - 1]] if i > 0 else [])
        for c in cands:
            c = c.strip(" -:|_.,'\"")
            letters = sum(ch.isalpha() for ch in c)
            if letters >= 3 and letters / max(len(c), 1) > 0.6 and not re.search(
                    r"\b(tel|fax|www|http|lot|jalan|jln|block|blok|floor|sdn|bhd|complex|kota|sabah|salesman|date|no)\b", c, re.I):
                return FieldResult("customer", c, 0.5, FOUND, line)
    return FieldResult.missing("customer")


def extract_customer_phone(text):
    """Phone number printed beside CASHSALE, e.g. '013-5550123 CASHSALE' (the customer's, not the shop's)."""
    for line in _lines(text):
        m = re.search(r"cash\s*sale", line, re.I)
        if m:
            p = re.search(r"\+?\d[\d\s\-]{7,14}\d", line[:m.start()])
            if p and len(re.sub(r"\D", "", p.group(0))) >= 9:
                return FieldResult("customer_phone", re.sub(r"\s+", "", p.group(0)), 0.6, FOUND, line)
    return FieldResult.missing("customer_phone")


_NOT_ITEM = re.compile(
    r"(total|jumlah|sub\s*-?\s*total|\bsst\b|cukai|\btax\b|\bgst\b|\b(?:tunai|cash|change|baki|card|kad|visa|master\s*card|tin|tel|fax|lot|date|tarikh)\b|"
    r"round|pembulatan|amaun|amount|discount|diskaun|service\s*charge|\bcaj\b|\bpaid\b|payment|bayaran|msic|phone|"
    r"invoice|invois|receipt|resit|\bjalan\b|\bjln\b|\btaman\b|www\.|http|@)", re.I)
_AMT_ANY = re.compile(r"(?:RM|MYR)?\s?(\d{1,3}(?:,\d{3})*|\d+)\.(\d{2})\b", re.I)
_UNITS = r"(?:ekor|pcs|pc|unit|pax|set|kg|biji|orang|botol|kotak|bungkus|hari|malam)"
_ROW_NO = re.compile(r"^(\d{1,2})(?:[.)]\s*|\s+)(?![xX]\s)(.+)$")


def _money(m):
    return f"{float(m.group(1).replace(',', '') + '.' + m.group(2)):.2f}"


def _parse_item_line(line):
    """One line -> item dict or None. Handles table rows (no. code description qty price amount)
    and plain receipt lines (name amount, optional 'qty x')."""
    line = re.sub(r"(?<=\d),(\d{2})(?!\d)", r".\1", line)  # OCR/format: 0,00 -> 0.00 (thousands use 3 digits)
    amts = list(_AMT_ANY.finditer(line))
    if not amts:
        return None
    no = None
    body = line
    rn = _ROW_NO.match(line)
    if rn and (len(amts) >= 2 or re.match(r"^\d{1,2}[.)]", line)):
        no, body = rn.group(1), rn.group(2)
        amts = list(_AMT_ANY.finditer(body))
        if not amts:
            return None
    first = amts[0]
    desc = body[:first.start()].strip()
    unit_price = _money(first) if len(amts) >= 2 else None
    amount = _money(amts[-1])
    # anything but OCR noise after the last amount means this is not an item row
    if re.search(r"[A-Za-z]{3,}", body[amts[-1].end():]):
        return None
    qty = None
    q = re.search(r"(?:^|\s)(\d+(?:\.\d+)?)\s*[xX@]\s*$", desc)
    if q:
        qty, desc = q.group(1), desc[:q.start()]
    else:
        q = re.match(r"^(\d{1,3})\s*[xX]\s+(?=\S)", desc)
        if q:
            qty, desc = q.group(1), desc[q.end():]
        else:
            q = re.search(r"\s(\d+(?:\.\d+)?)\s*(" + _UNITS + r")?\s*(?:RM|MYR)?\s*$", desc, re.I)
            if q and (len(amts) >= 2 or q.group(2)):
                qty, desc = q.group(1), desc[:q.start()]
    desc = re.sub(r"\s*(?:RM|MYR)\s*$", "", desc, flags=re.I)
    desc = re.sub(r"\s+SN\S*\s*$", "", desc, flags=re.I)
    code = None
    parts = desc.split(None, 1)
    if no and len(parts) == 2 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-/]{3,}", parts[0]) and re.search(r"\d", parts[0]) and re.search(r"[A-Za-z]", parts[0]):
        code, desc = parts[0], parts[1]
        pm = re.match(r"^(\([A-Za-z0-9]+\))\s+(.+)$", desc)  # e.g. "E410 (FOC)"
        if pm:
            code, desc = code + " " + pm.group(1), pm.group(2)
    elif no:
        # multi-word code that the description repeats, e.g. "HP PRELUDE BP | HP PRELUDE 15.6 BACKPACK"
        toks = desc.split()
        for k in (3, 2):
            if len(toks) > k + 1 and all(re.fullmatch(r"[A-Z0-9][A-Z0-9\-/]*", t) for t in toks[:k]) and toks[k].lower() == toks[0].lower():
                code, desc = " ".join(toks[:k]), " ".join(toks[k:])
                break
    name = desc.strip(" -:|_.,'\"")
    letters = sum(c.isalpha() for c in name)
    if letters < 3 or letters / max(len(name), 1) < (0.3 if no else 0.5):
        return None
    return {"no": no, "code": code, "name": name, "qty": qty, "unit_price": unit_price, "amount": amount, "detail": ""}


def extract_item_lines(text):
    """Line items from table rows or plain lines. Returns a list of
    {"no", "code", "name", "qty", "unit_price", "amount", "detail"}.
    Best effort: OCR can split columns badly, so treat the result as a draft."""
    items = []
    extra = 0  # wrapped lines taken for the current item
    for line in _lines(text):
        if _NOT_ITEM.search(line):
            extra = 99  # totals/footer reached: stop collecting wrapped lines
            continue
        it = _parse_item_line(line)
        if it:
            items.append(it)
            extra = 0
        elif items and extra < 2 and re.search(r"[A-Za-z]{3,}", line):
            letters = sum(c.isalpha() for c in line)
            if letters / max(len(line), 1) > 0.5:
                # continuation of a wrapped description (specs, serial no.)
                items[-1]["detail"] = (items[-1]["detail"] + " " + line).strip()
                extra += 1
    return items


def extract_items(text):
    items = extract_item_lines(text)
    if not items:
        return FieldResult.missing("items")
    lines = [(f"[{i['code']}] " if i.get("code") else "") + f"{i['name']}" + (f" x{i['qty']}" if i["qty"] else "") + f" - {i['amount']}"
             for i in items]
    return FieldResult("items", "\n".join(lines), 0.5, FOUND, f"{len(items)} line(s)")


_TBL_HEAD = re.compile(r"^\W*(?:no|bil)\.?\s+(?:item|perkara|butiran|perihal|description|particulars|nama)\b", re.I)
_TBL_ITEM_TABLE = re.compile(r"\b(qty|kuantiti|quantity|harga|price|kod|code)\b", re.I)
_DATE_ANY = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4}|\d{2})\b")


def _iso(m):
    d, mo, y = int(m.group(1)), int(m.group(2)), _year(m.group(3))
    return f"{y:04d}-{mo:02d}-{d:02d}" if _valid(y, mo, d) else None


def _table_numbered(text):
    """A title followed by a table where each row is one entry, e.g. 'NO. | ITEM | TARIKH | NO RESIT | JUMLAH (RM)'
    (a list of purchases, not one receipt). Returns None when there is no such table, or when the header has qty/price
    columns (that is an item table of one receipt, handled by the items reader).
    Returns {"title", "rows": [{no, item, date, receipt_no, amount}], "total", "total_source", "sum_of_rows", "sum_matches_total"}."""
    lines = _lines(text)
    h = next((i for i, l in enumerate(lines) if _TBL_HEAD.match(l)), None)
    if h is None or _TBL_ITEM_TABLE.search(lines[h]):
        return None
    title = " ".join(l for l in lines[max(0, h - 3):h] if sum(c.isalpha() for c in l) >= 8)
    rows, total, total_src = [], None, None
    extra = 0
    for line in lines[h + 1:]:
        norm = re.sub(r"(?<=\d),(\d{2})(?!\d)", r".\1", line)
        amts = list(_AMT_ANY.finditer(norm))
        rn = re.match(r"^\W{0,2}(\d{1,3})[.)]?\s+(.+)$", norm)
        if rn and amts and amts[0].start() > rn.start(2) - 0:
            body = rn.group(2)
            bam = list(_AMT_ANY.finditer(body))
            if not bam:
                continue
            first = bam[0]
            pre = body[:first.start()].strip()
            dm = _DATE_ANY.search(pre)
            date_iso = _iso(dm) if dm else None
            item = pre[:dm.start()] if dm else pre
            ref = pre[dm.end():] if dm else ""
            item = re.sub(r"\s*(?:RM|MYR)\s*$", "", item.strip(" -:|_.,'\""), flags=re.I)
            ref = re.sub(r"\s*(?:RM|MYR)\s*$", "", ref.strip(" -:|_.,'\""), flags=re.I)
            if sum(c.isalpha() for c in item) < 3:
                continue
            rows.append({"no": rn.group(1), "item": item, "date": date_iso, "receipt_no": ref or None, "amount": _money(first)})
            if len(bam) >= 2 and total is None:  # a merged/side cell holding the total next to a row
                total, total_src = _money(bam[-1]), f"beside row {rn.group(1)}"
            extra = 0
        elif amts and re.fullmatch(r"\W*(?:(?:total|jumlah(?:\s*besar|\s*keseluruhan)?|grand\s*total)\W*)?(?:RM|MYR)?\s*[\d,]+\.\d{2}\W*", norm, re.I):
            total, total_src = _money(amts[-1]), "total line"
        elif rows and not amts and extra < 2 and re.search(r"[A-Za-z]{3,}", line) and not re.match(r"^\W{0,2}\d", line):
            rows[-1]["item"] = (rows[-1]["item"] + " " + line.strip()).strip()  # wrapped item text
            extra += 1
    if not rows:
        return None
    s = round(sum(float(r["amount"]) for r in rows), 2)
    return {
        "title": title, "rows": rows, "total": total, "total_source": total_src, "sum_of_rows": f"{s:.2f}",
        "sum_matches_total": (abs(s - float(total)) <= 0.05) if total is not None else None,
    }


_ROW_DATE_AMT = re.compile(
    r"^(?P<pre>.*?)\s*(?P<date>\b\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})\b)\s*(?P<mid>.*?)\s*\|?\s*(?:RM|MYR)?\s*"
    r"(?P<amt>(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})\s*$", re.I)


def _letters(s):
    return sum(c.isalpha() for c in s)


def _is_heading(s):
    up = sum(c.isupper() for c in s)
    return _letters(s) >= 6 and up / max(_letters(s), 1) >= 0.8 and not re.search(r"\d{2,}", s)


def _table_dated(text):
    """Grouped list without row numbers: every row is 'description  date  receipt no  RM  amount', rows sit under
    category headings (an UPPERCASE line followed by a small subtitle line) and a group may end with 'JUMLAH (A)  RM 378.00'.
    Needs at least two such rows, so a normal receipt (one date) never matches."""
    lines = _lines(text)
    rows, groups, title, pending = [], [], [], []
    grand = None
    group = last = None
    cont = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        norm = re.sub(r"(?<=\d),(\d{2})(?!\d)", r".\1", line)
        i += 1
        m = _ROW_DATE_AMT.match(norm)
        dm = _DATE_ANY.search(m.group("date")) if m else None
        if m and dm and _iso(dm):
            desc = m.group("pre").strip(" -:|_.,'\"")
            if _letters(desc) < 3 and pending:
                desc, pending = " ".join(pending), []
            if _letters(desc) < 3:
                continue
            ref = re.sub(r"\s*\|?\s*(?:RM|MYR)\s*$", "", m.group("mid").strip(" -:|_.,'\""), flags=re.I).strip(" |")
            last = {"no": str(len(rows) + 1), "item": desc, "date": _iso(dm), "receipt_no": ref or None,
                    "amount": f"{float(m.group('amt').replace(',', '')):.2f}", "group": group["name"] if group else None}
            rows.append(last)
            cont = 0
            continue
        if re.match(r"^\W*jumlah\b", norm, re.I):
            am = re.findall(_AMOUNT, norm)
            val = f"{float(am[-1][0].replace(',', '') + '.' + am[-1][1]):.2f}" if am else None
            if re.search(r"besar|keseluruhan|perbelanjaan|grand", norm, re.I) and not re.search(r"\([A-Za-z]\)", norm):
                grand = val or grand
            elif group is not None:
                group["subtotal"] = val
            last, pending = None, []
            continue
        nxt = lines[i] if i < len(lines) else ""
        if _is_heading(line) and not line.endswith(":") and nxt[:1].isupper() and not _is_heading(nxt) \
                and not _ROW_DATE_AMT.match(nxt) and _letters(nxt) >= 4:
            group = {"name": line.strip(" -:|_.,'\""), "name_en": nxt.strip(), "subtotal": None}
            groups.append(group)
            i += 1  # the subtitle line is part of the heading
            last, pending = None, []
            continue
        if _is_heading(line) and not rows:
            title.append(line.strip(" -:|_.,'\""))
            continue
        if last and cont < 2 and (line[:1].islower() or line[:1] in ")("):
            last["item"] = (last["item"] + " " + line).strip()  # wrapped description under the row
            cont += 1
        elif _letters(line) >= 3 and _letters(line) / max(len(line), 1) > 0.5 and len(pending) < 3:
            pending.append(line)
    if len(rows) < 2:
        return None
    s = round(sum(float(r["amount"]) for r in rows), 2)
    out_groups = []
    for g in groups:
        gs = round(sum(float(r["amount"]) for r in rows if r["group"] == g["name"]), 2)
        out_groups.append({"name": g["name"], "name_en": g["name_en"], "subtotal": g["subtotal"], "sum_of_rows": f"{gs:.2f}",
                           "sum_matches_subtotal": (abs(gs - float(g["subtotal"])) <= 0.05) if g["subtotal"] else None})
    return {"title": " ".join(title[:3]), "rows": rows, "groups": out_groups, "total": grand,
            "total_source": "total line" if grand else None, "sum_of_rows": f"{s:.2f}",
            "sum_matches_total": (abs(s - float(grand)) <= 0.05) if grand else None}


def extract_table(text):
    """Title + table(s) where each row is one entry: numbered rows with a header (NO | ITEM | TARIKH | NO RESIT | JUMLAH)
    or grouped rows that each carry a date. Returns None for a normal receipt or an item table with qty/price."""
    return _table_numbered(text) or _table_dated(text)


EXPECTED = ("vendor", "date", "total", "tax", "reg_no")
NICE_TO_HAVE = ("phone", "address", "parent_company")

_EXTRACTORS = {
    "receipt_no": extract_receipt_no,
    "time": extract_time,
    "subtotal": extract_subtotal,
    "discount": extract_discount,
    "service_charge": extract_service_charge,
    "rounding": extract_rounding,
    "payment_method": extract_payment_method,
    "amount_paid": extract_amount_paid,
    "change": extract_change,
    "currency": extract_currency,
    "customer": extract_customer,
    "customer_phone": extract_customer_phone,
    "items": extract_items,
    "vendor": extract_vendor,
    "date": extract_date,
    "total": extract_total,
    "tax": extract_tax,
    "reg_no": extract_reg_no,
    "phone": extract_phone,
    "address": extract_address,
    "parent_company": extract_parent_company,
}


def extract_all(text):
    return {name: fn(text) for name, fn in _EXTRACTORS.items()}
