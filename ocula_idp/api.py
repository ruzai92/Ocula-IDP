"""Whitelisted API for the Ocula admin page. Thin wrapper, logic is in ocula_idp.core."""
import contextlib
import json
import re
import uuid

import frappe
from frappe import _
from frappe.utils import cint

from ocula_idp.core.ai import (AiError, STYLES, build_prompt, build_scan_prompt, call_ai, clean_ai_items,
                           compare_fields, estimate_cost, scan_to_page, parse_scan_json)
from ocula_idp.core.custom import parse_defs
from ocula_idp.core.ocr import OcrError, available_languages, extract_file as _extract, images_for_ai
from ocula_idp.core.shops import match_shop
from ocula_idp.tasks import keep_hours

CACHE_SECONDS = 3600


def _settings():
    return frappe.get_cached_doc("Ocula IDP Settings")


def _check_access():
    """Callers must hold System Manager or a role listed in Ocula IDP Settings > API roles."""
    roles = ["System Manager"]
    for r in (_settings().api_roles or "").splitlines():
        r = r.strip()
        if r and frappe.db.exists("Role", r):
            roles.append(r)
    frappe.only_for(roles)


def _is_page_upload(file_name):
    return frappe.db.get_value("File", file_name, "attached_to_doctype") == "Ocula IDP Settings"


CANCELLED = "Cancelled by user."
_PROGRESS_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _pkey(progress_id):
    if not _PROGRESS_ID.match(str(progress_id or "")):
        frappe.throw(_("Invalid progress id."))
    return f"ocula_idp_progress:{frappe.session.user}:{progress_id}"


def _read_progress(progress_id):
    """Read straight from Redis (not frappe.local.cache), so other requests see the latest value."""
    raw = frappe.cache().get(_pkey(progress_id))
    if not raw:
        return {}
    try:
        return json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    except ValueError:
        return {}


def _write_progress(progress_id, data):
    frappe.cache().setex(name=_pkey(progress_id), time=600, value=json.dumps(data))


def _set_progress(progress_id, pct, message, state="running"):
    if not progress_id:
        return
    cur = _read_progress(progress_id)
    _write_progress(progress_id, {"percent": round(pct), "message": message, "state": state,
                                  "cancel": cur.get("cancel", False)})


def _progress_reporter(progress_id):
    if not progress_id:
        return None

    def report(pct, message):
        cur = _read_progress(progress_id)
        if cur.get("cancel"):
            raise OcrError(CANCELLED)
        _set_progress(progress_id, pct, message)

    return report


@frappe.whitelist()
def get_progress(progress_id):
    _check_access()
    return _read_progress(progress_id) or {"percent": 0, "message": "Waiting", "state": "running"}


@frappe.whitelist()
def cancel_extract(progress_id):
    _check_access()
    cur = _read_progress(progress_id) or {"percent": 0, "message": "Cancelling", "state": "running"}
    cur["cancel"] = True
    _write_progress(progress_id, cur)
    return True


def _rotate_mode(requested, s):
    """off | images | all. Page choice wins, else settings, else images-only."""
    m = (requested or s.auto_rotate or "Images only").strip().lower()
    return {"off": "off", "images only": "images", "images": "images", "all pages": "all", "all": "all"}.get(m, "images")


def _page_limit(requested, s):
    """Settings value is the ceiling (0/empty = 5). The page may only ask for fewer."""
    ceiling = min(cint(s.max_pages) or 5, 20)
    return min(cint(requested) or ceiling, ceiling)


def _ai_ready(s=None):
    s = s or _settings()
    return bool(s.ai_enabled and s.ai_provider and s.ai_model and s.ai_send_text_consent)


def _ai_image_ready(s=None):
    """Image scan needs AI ready plus its own, separate consent (the whole page image is sent)."""
    s = s or _settings()
    return _ai_ready(s) and bool(cint(s.ai_send_image_consent))


def _looks_like(ext, head):
    """Cheap magic-byte check so a renamed file is refused. CSV has no signature, so only "is text" is checked."""
    h = head[:8]
    if ext == ".pdf":
        return head[:1024].lstrip().startswith(b"%PDF")
    if ext == ".png":
        return h.startswith(b"\x89PNG")
    if ext in (".jpg", ".jpeg"):
        return h.startswith(b"\xff\xd8")
    if ext in (".xlsx", ".xlsm"):
        return h.startswith(b"PK")
    if ext == ".xls":
        return h.startswith(b"\xd0\xcf\x11\xe0") or h.startswith(b"PK")
    if ext == ".csv":
        return b"\x00" not in head[:4096]
    return True


@frappe.whitelist()
def upload_file():
    """Upload for API/MCP callers that hold an API role but cannot write Ocula IDP Settings.
    The file is attached to Ocula IDP Settings so the scheduled clean-up removes it later."""
    _check_access()
    from ocula_idp.core.ocr import ALLOWED
    # refuse an oversized body before the framework parses it
    if getattr(frappe, "request", None) and (frappe.request.content_length or 0) > 20 * 1024 * 1024 + 65536:
        frappe.throw(_("File is larger than 20 MB."))
    import os
    # Called through frappe's own upload route (the page does this) the framework has already read the body;
    # called directly (API / MCP) the file is still in the request.
    content = getattr(frappe.local, "uploaded_file", None)
    filename = getattr(frappe.local, "uploaded_filename", None)
    f = frappe.request.files.get("file") if getattr(frappe, "request", None) else None
    if content is None:
        if not f or not f.filename:
            frappe.throw(_("No file sent."))
        filename = f.filename
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in ALLOWED:
        frappe.throw(_("File type not allowed."))
    limit = 20 * 1024 * 1024
    if content is None:
        if (frappe.request.content_length or 0) > limit + 65536:
            frappe.throw(_("File is larger than 20 MB."))
        content = f.stream.read(limit + 1)
    if len(content) > limit:
        frappe.throw(_("File is larger than 20 MB."))
    if not _looks_like(ext, content):
        frappe.throw(_("The file content does not match its type."))
    doc = frappe.get_doc({
        "doctype": "File", "file_name": os.path.basename(filename), "content": content, "is_private": 1,
        "attached_to_doctype": "Ocula IDP Settings", "attached_to_name": "Ocula IDP Settings",
    }).insert(ignore_permissions=True)
    return {"doctype": "File", "file_url": doc.file_url, "name": doc.name, "file_name": doc.file_name}


@frappe.whitelist()
def get_options():
    frappe.only_for("System Manager")
    s = _settings()
    return {
        "languages": available_languages(),
        "defaults": {
            "lang": s.default_lang or "msa+eng",
            "dpi": cint(s.default_dpi) or 300,
            "psm": cint(s.default_psm) or 6,
            "preprocess": cint(s.default_preprocess),
            "max_pages": min(cint(s.max_pages) or 5, 20),
            "auto_rotate": (s.auto_rotate or "Images only"),
        },
        "ai": {
            "ready": _ai_ready(s),
            "scan_ready": _ai_image_ready(s),
            "enabled": bool(s.ai_enabled),
            "provider": s.ai_provider,
            "model": s.ai_model,
            "styles": list(STYLES),
        },
    }


def _get_file_doc(file_url):
    """The File row for `file_url` that the caller may read, or an error."""
    names = frappe.get_all("File", filters={"file_url": file_url}, pluck="name")
    if not names:
        frappe.throw(_("File not found."))
    # Frappe reuses one file_url for identical content, so several File rows can share it: take one the caller may read.
    # Allowed: the caller's own file, any file for a System Manager, or a public file Frappe lets them read.
    fdoc = None
    for nm in names:
        cand = frappe.get_doc("File", nm)
        if (cand.owner == frappe.session.user or "System Manager" in frappe.get_roles()
                or (not cand.is_private and frappe.has_permission("File", "read", doc=cand))):
            fdoc = cand
            break
    if fdoc is None:
        frappe.throw(_("You do not have access to this file."), frappe.PermissionError)
    return fdoc


def _extract_file_impl(file_url, lang=None, dpi=None, psm=None, preprocess=None, include_text=0, watchlist=None, progress_id=None, auto_rotate=None, max_pages=None):
    """Extract a stored File. `watchlist` (optional) is supplied by the CALLER (a module or the page):
    a JSON list of {"name", "company_no", "aliases"}. Ocula keeps no shop list of its own.
    Other modules may call this and decide what to detect and where to put the result."""
    _check_access()
    if not file_url:
        frappe.throw(_("Please choose a file."))
    fdoc = _get_file_doc(file_url)
    name = fdoc.name
    s = _settings()
    path = fdoc.get_full_path()
    progress = _progress_reporter(progress_id)
    try:
        result = _extract(
            path,
            lang=lang or s.default_lang or "msa+eng",
            dpi=cint(dpi) or cint(s.default_dpi) or 300,
            psm=cint(psm) or cint(s.default_psm) or 6,
            do_preprocess=bool(cint(preprocess)) if preprocess is not None else bool(cint(s.default_preprocess)),
            include_text=True,
            progress=progress,
            auto_rotate=_rotate_mode(auto_rotate, s),
            max_pages=_page_limit(max_pages, s),
            keep_images=_ai_image_ready(s),
            custom=parse_defs(s.get("custom_fields"))[0],
            rapid_python=(s.get("rapidocr_python") or "").strip() or None,
        )
    except OcrError as e:
        _set_progress(progress_id, 100, str(e), state="error")
        if str(e) == CANCELLED:
            return {"cancelled": True, "pages": [], "message": CANCELLED}  # a normal outcome, not an HTTP error
        frappe.throw(str(e))

    shops = _parse_watchlist(watchlist)
    texts, images = {}, {}
    for p in result["pages"]:
        texts[p["page"]] = p.get("text", "")
        img = p.pop("_image_b64", None)  # never sent to the browser; kept server-side for "Scan with AI"
        if img:
            images[p["page"]] = img
        v = p["detected"].get("vendor")
        r = p["detected"].get("reg_no")
        if shops and p["page_kind"] == "receipt/invoice":
            p["shop_match"] = match_shop(shops, v and v["value"], r and r["value"])
            if p["shop_match"]["status"] in ("suggested", "new"):
                p["remarks"].append(p["shop_match"]["remark"])
        if not cint(include_text):
            p.pop("text", None)

    # keep text server-side for a short time so "explain" does not need to re-run OCR
    token = uuid.uuid4().hex
    frappe.cache().set_value(f"ocula_idp_result:{frappe.session.user}:{token}",
                             {"pages": result["pages"], "texts": texts, "images": images}, expires_in_sec=CACHE_SECONDS)
    if result.get("truncated"):
        result["warning"] = (f"Only the first {result['page_count']} of {result['total_pages']} pages were read. "
                             "Raise 'Max pages per file' in Ocula IDP Settings if you need more.")
    result["result_id"] = token
    _set_progress(progress_id, 100, "Done", state="done")
    if _is_page_upload(name) and keep_hours() == 0:
        frappe.delete_doc("File", name, ignore_permissions=True, force=True)
    result["ai_ready"] = _ai_ready(s)
    result["ai_scan_ready"] = _ai_image_ready(s)
    result["ai_auto_scan"] = bool(_ai_image_ready(s) and cint(s.get("ai_auto_scan")))
    return result


MAX_ACTIVE = 3
DIRECT_MAX_PAGES = 3


@frappe.whitelist()
def extract_file(file_url, lang=None, dpi=None, psm=None, preprocess=None, include_text=0, watchlist=None, progress_id=None, auto_rotate=None, max_pages=None):
    """At most MAX_ACTIVE extractions run at once per user (OCR is heavy). Work is in _extract_file_impl."""
    _check_access()
    with _slot():
        return _extract_file_impl(file_url, lang, dpi, psm, preprocess, include_text, watchlist, progress_id, auto_rotate, max_pages)


@contextlib.contextmanager
def _slot():
    """At most MAX_ACTIVE heavy jobs per user at the same time."""
    key = f"{frappe.local.site}|ocula_idp_active:{frappe.session.user}"
    cache = frappe.cache()
    n = cache.incr(key)
    try:
        cache.expire(key, 900)  # a crashed worker can never block the user for long
        if n > MAX_ACTIVE:
            frappe.throw(_("Too many extractions are running for your user. Wait for one to finish."))
        yield
    finally:
        if cache.decr(key) < 0:
            cache.delete(key)


def _parse_watchlist(watchlist):
    if not watchlist:
        return []
    if isinstance(watchlist, str):
        try:
            watchlist = json.loads(watchlist)
        except ValueError:
            frappe.throw(_("Invalid watchlist."))
    out = []
    for w in (watchlist or [])[:500]:
        if isinstance(w, dict) and (w.get("name") or w.get("company_no")):
            out.append({"name": w.get("name") or "", "company_no": w.get("company_no") or "",
                        "parent_company": w.get("parent_company") or "", "aliases": w.get("aliases") or ""})
    return out


def _record_usage(s, action, usage):
    """Log one AI call (tokens + estimated cost) and return the figures for the page. Never breaks the AI answer."""
    tin, tout = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    cost = estimate_cost(tin, tout, s.ai_price_in, s.ai_price_out)
    try:
        frappe.get_doc({"doctype": "Ocula IDP AI Usage", "user": frappe.session.user, "action": action,
                        "provider": s.ai_provider, "model": s.ai_model, "input_tokens": tin,
                        "output_tokens": tout, "cost": cost}).insert(ignore_permissions=True)
    except Exception:
        frappe.log_error("Ocula: could not log AI usage")
    return {"input_tokens": tin, "output_tokens": tout, "cost": cost}


@frappe.whitelist()
def ai_usage_summary(days=30):
    """Totals of AI calls over the last N days, per action. System Manager only."""
    frappe.only_for("System Manager")
    from frappe.utils import add_to_date, now_datetime
    since = add_to_date(now_datetime(), days=-(cint(days) or 30))
    rows = frappe.get_all("Ocula IDP AI Usage", filters={"creation": [">=", since]},
                          fields=["action", "count(name) as calls", "sum(input_tokens) as input_tokens",
                                  "sum(output_tokens) as output_tokens", "sum(cost) as cost"], group_by="action")
    for r in rows:
        r["input_tokens"], r["output_tokens"] = cint(r["input_tokens"]), cint(r["output_tokens"])
    return {"days": cint(days) or 30, "by_action": rows,
            "total_calls": sum(r["calls"] for r in rows),
            "total_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in rows),
            "total_cost": (sum(r["cost"] or 0 for r in rows) or None)}  # None = no price was set


@frappe.whitelist()
def ai_scan_direct(file_url, max_pages=None):
    """Read a PDF / picture with the AI only, no OCR first. Needs AI plus the image consent (the page image is sent).
    Costs about one image scan of tokens per page, so at most DIRECT_MAX_PAGES pages are read."""
    _check_access()
    s = _settings()
    if not _ai_image_ready(s):
        frappe.throw(_("Direct AI scan is off. Enable AI and tick the image consent in Ocula IDP Settings."))
    fdoc = _get_file_doc(file_url)
    limit = min(_page_limit(max_pages, s), DIRECT_MAX_PAGES)
    with _slot():
        try:
            images = images_for_ai(fdoc.get_full_path(), limit)
        except OcrError as e:
            frappe.throw(str(e))
        pages = []
        for n, img in enumerate(images, 1):
            usage = {}
            prompt = build_scan_prompt("", extra=s.ai_extra_prompt or "")
            try:
                answer = call_ai(s.ai_provider, s.ai_model, s.get_password("ai_api_key", raise_exception=False),
                                 prompt, base_url=s.ai_base_url or None, timeout=120,
                                 images=[("image/jpeg", img)], max_tokens=2500, usage=usage)
                page = scan_to_page(parse_scan_json(answer), n)
            except AiError as e:
                frappe.throw(str(e))
            page["usage"] = _record_usage(s, "direct scan", usage)
            pages.append(page)
    total = {"input_tokens": sum(p["usage"]["input_tokens"] for p in pages), "output_tokens": sum(p["usage"]["output_tokens"] for p in pages)}
    costs = [p["usage"]["cost"] for p in pages if p["usage"]["cost"] is not None]
    total["cost"] = sum(costs) if costs else None
    return {"direct_ai": True, "pages": pages, "page_count": len(pages), "total_pages": None, "truncated": False,
            "provider": s.ai_provider, "model": s.ai_model, "usage": total,
            "options": {}, "seconds": None, "ai_ready": False, "ai_scan_ready": False,
            "warning": (f"Only the first {len(pages)} page(s) were read (direct AI scan reads at most {DIRECT_MAX_PAGES}).")
                       if len(pages) >= DIRECT_MAX_PAGES else None}


@frappe.whitelist()
def ai_scan(result_id, page=1):
    """Let the configured AI read the page IMAGE, then compare its reading with the OCR result.
    Needs the separate image consent in Ocula IDP Settings. The OCR result is never replaced."""
    _check_access()
    s = _settings()
    if not _ai_image_ready(s):
        frappe.throw(_("Image scan is off. Enable AI and tick the image consent in Ocula IDP Settings."))
    data = frappe.cache().get_value(f"ocula_idp_result:{frappe.session.user}:{result_id}")
    if not data:
        frappe.throw(_("The result has expired. Run the extraction again."))
    page = cint(page) or 1
    img = (data.get("images") or {}).get(page) or (data.get("images") or {}).get(str(page))
    pg = next((p for p in data["pages"] if p["page"] == page), None)
    if pg is not None and str(pg.get("text_source", "")).startswith("spreadsheet"):
        frappe.throw(_("Image scan is not available for spreadsheets: there is no image, and the cell text is already exact."))
    if pg is None or not img:
        frappe.throw(_("Page image not available. Run the extraction again."))
    text = data["texts"].get(page) or data["texts"].get(str(page)) or ""
    prompt = build_scan_prompt(text, extra=s.ai_extra_prompt or "")
    usage = {}
    try:
        answer = call_ai(s.ai_provider, s.ai_model, s.get_password("ai_api_key", raise_exception=False),
                         prompt, base_url=s.ai_base_url or None, timeout=120,
                         images=[("image/jpeg", img)], max_tokens=2500, usage=usage)
        ai = parse_scan_json(answer)
    except AiError as e:
        frappe.throw(str(e))
    rows = compare_fields(pg["detected"], ai, ocr_text=text)
    return {
        "fields": rows,
        "items": clean_ai_items(ai.get("items")),
        "ocr_items": pg.get("items") or [],
        "summary": {k: sum(1 for r in rows if r["status"] == k) for k in ("same", "different", "AI only", "AI unverified", "OCR only")},
        "provider": s.ai_provider, "model": s.ai_model,
        "usage": _record_usage(s, "scan", usage),
    }


@frappe.whitelist()
def explain(result_id, page=1, style="brief"):
    """Ask the configured AI to explain one page. Sends OCR text + detected fields only."""
    _check_access()
    s = _settings()
    if not _ai_ready(s):
        frappe.throw(_("AI is not enabled. Configure it in Ocula IDP Settings."))
    data = frappe.cache().get_value(f"ocula_idp_result:{frappe.session.user}:{result_id}")
    if not data:
        frappe.throw(_("The result has expired. Run the extraction again."))
    page = cint(page) or 1
    text = data["texts"].get(page) or data["texts"].get(str(page)) or ""
    pg = next((p for p in data["pages"] if p["page"] == page), None)
    if pg is None:
        frappe.throw(_("Page not found."))
    fields = {k: {"value": v["value"], "percent": v["confidence_pct"]} for k, v in pg["detected"].items()}
    limit = cint(s.ai_max_chars) or 6000
    prompt = build_prompt(fields, text, style=style, extra=s.ai_extra_prompt or "", max_chars=limit)
    usage = {}
    try:
        answer = call_ai(s.ai_provider, s.ai_model, s.get_password("ai_api_key", raise_exception=False),
                         prompt, base_url=s.ai_base_url or None, usage=usage)
    except AiError as e:
        frappe.throw(str(e))
    return {"answer": answer, "provider": s.ai_provider, "model": s.ai_model, "chars_sent": len(text[:limit]),
            "usage": _record_usage(s, "explain", usage)}
