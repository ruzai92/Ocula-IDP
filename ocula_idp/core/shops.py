"""Shop matching. Plain Python (no frappe). Shops are a list of dicts:
{"name": str, "company_no": str, "parent_company": str, "aliases": str (comma/newline separated)}
Rule: company no. first (certain), then fuzzy name match, else 'new shop'."""
import re
from difflib import SequenceMatcher

NAME_MATCH_MIN = 85  # % similarity to accept a name match automatically
NAME_REVIEW_MIN = 60  # % similarity to suggest as "please confirm"

_NOISE = re.compile(r"\b(sdn|bhd|berhad|enterprise|trading|co|company|ltd)\b")


def norm_company_no(no):
    return re.sub(r"[^A-Z0-9]", "", (no or "").upper())


def norm_name(name):
    s = re.sub(r"[^a-z0-9 ]", "", (name or "").lower().replace(".", ""))
    s = _NOISE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def similarity(a, b):
    a, b = norm_name(a), norm_name(b)
    if not a or not b:
        return 0
    return round(100 * SequenceMatcher(None, a, b).ratio())


def _names(shop):
    out = [shop.get("name") or ""]
    out += [x.strip() for x in re.split(r"[,\n]", shop.get("aliases") or "") if x.strip()]
    return out


def match_shop(shops, vendor=None, company_no=None):
    """Return {status, shop, match_pct, by, remark}. status: matched | suggested | new | unknown."""
    no = norm_company_no(company_no)
    if no:
        for s in shops:
            if norm_company_no(s.get("company_no")) == no:
                return {"status": "matched", "shop": s.get("name"), "match_pct": 100, "by": "company no.",
                        "remark": "Matched by company no."}
    if vendor:
        best, best_pct = None, 0
        for s in shops:
            pct = max((similarity(vendor, n) for n in _names(s)), default=0)
            if pct > best_pct:
                best, best_pct = s, pct
        if best and best_pct >= NAME_MATCH_MIN:
            return {"status": "matched", "shop": best.get("name"), "match_pct": best_pct, "by": "name",
                    "remark": f"Matched by name ({best_pct}%). Please confirm if unsure."}
        if best and best_pct >= NAME_REVIEW_MIN:
            return {"status": "suggested", "shop": best.get("name"), "match_pct": best_pct, "by": "name",
                    "remark": f"Possibly '{best.get('name')}' ({best_pct}%). Needs confirmation."}
        return {"status": "new", "shop": None, "match_pct": best_pct, "by": None,
                "remark": "Not in the list you supplied. Review before adding."}
    return {"status": "unknown", "shop": None, "match_pct": 0, "by": None,
            "remark": "No shop name or company no. detected to match."}
