"""File -> page images -> text -> detect(). Plain Python, no frappe.
Calls the system `tesseract` and `pdftoppm` directly (no extra pip packages)."""
import os
import shutil
import subprocess
import tempfile

from .detect import detect
from .sheet import SHEET_EXT, SheetError, read_sheets

DOC_EXT = {".pdf", ".jpg", ".jpeg", ".png"}  # read with OCR / the PDF text layer
ALLOWED = DOC_EXT | SHEET_EXT                # spreadsheets are read as cell text, no OCR
MAX_PAGES_CAP = 20  # hard upper limit, whatever the settings say
DEFAULT_MAX_PAGES = 5
ROTATE_MODES = ("off", "images", "all")


class OcrError(Exception):
    pass


def _need(binary):
    if not shutil.which(binary):
        raise OcrError(f"'{binary}' is not installed on the server. Install tesseract-ocr and poppler-utils.")


def count_pdf_pages(path):
    """Total pages of a PDF (pdfinfo), or None if unknown."""
    if not shutil.which("pdfinfo"):
        return None
    r = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=30)
    for line in r.stdout.splitlines():
        if line.startswith("Pages:"):
            try:
                return int(line.split(":")[1])
            except ValueError:
                return None
    return None


def pdf_page_size(path):
    """(width, height) in points of the first page (pdfinfo), or None if unknown."""
    if not shutil.which("pdfinfo"):
        return None
    try:
        r = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=30)
        for line in r.stdout.splitlines():
            if line.startswith("Page size:"):
                parts = line.split(":", 1)[1].split()
                return float(parts[0]), float(parts[2])
    except Exception:
        pass
    return None


def file_to_images(path, workdir, dpi=300, max_pages=DEFAULT_MAX_PAGES):
    ext = os.path.splitext(path)[1].lower()
    if ext not in DOC_EXT:
        raise OcrError(f"File type '{ext}' is not supported. Use PDF, JPG, PNG, XLSX, XLSM, XLS or CSV. (iPhone HEIC photos: send as JPG.)")
    if ext == ".pdf":
        _need("pdftoppm")
        size = pdf_page_size(path)
        if size and (size[0] / 72 * dpi) * (size[1] / 72 * dpi) > MAX_IMAGE_PIXELS:
            raise OcrError("The PDF page is too large to read (it would need over 50 million pixels). Lower the scan quality (DPI) or use a smaller page.")
        out = os.path.join(workdir, "page")
        r = subprocess.run(["pdftoppm", "-r", str(dpi), "-l", str(max_pages), "-png", path, out],
                           capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise OcrError("Could not read the PDF. It may be damaged or password protected.")
        pages = sorted(f for f in os.listdir(workdir) if f.startswith("page") and f.endswith(".png"))
        return [os.path.join(workdir, p) for p in pages]
    # image: honour EXIF rotation (phone photos), save as PNG
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    out = os.path.join(workdir, "page-1.png")
    img.save(out)
    return [out]


def available_languages():
    """Languages installed in Tesseract (e.g. ['eng', 'msa'])."""
    if not shutil.which("tesseract"):
        return []
    r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=30)
    return [l.strip() for l in r.stdout.splitlines()[1:] if l.strip() and l.strip() != "osd"]


def preprocess(png, upscale_to=1800):
    """Grayscale + auto-contrast, upscale small images. Pillow only."""
    from PIL import Image, ImageOps
    img = ImageOps.autocontrast(ImageOps.grayscale(Image.open(png)))
    if img.width < upscale_to:
        f = upscale_to / img.width
        img = img.resize((int(img.width * f), int(img.height * f)), Image.LANCZOS)
    img.save(png)


def _score(img, lang):
    """Reading-quality score of an image: sum of word confidences for real-looking words. Fast (downscaled)."""
    import os
    import tempfile
    from PIL import Image
    small = img.copy()
    if small.width > 800:
        small = small.resize((800, int(small.height * 800 / small.width)), Image.LANCZOS)
    # orientation only needs "does this look like text": one language is enough and about 2x faster
    lang = "eng" if "eng" in lang.split("+") else lang.split("+")[0]
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        small.save(tmp)
        r = subprocess.run(["tesseract", tmp, "stdout", "-l", lang, "--psm", "6", "tsv"],
                           capture_output=True, text=True, timeout=120)
    finally:
        os.unlink(tmp)
    score = 0.0
    words = 0
    for line in r.stdout.splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) < 12:
            continue
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        word = cols[11].strip()
        if conf > 0 and sum(c.isalpha() for c in word) >= 3:
            score += conf
            words += 1
    return score, words


def _osd_rotation(png):
    r = subprocess.run(["tesseract", png, "stdout", "--psm", "0"], capture_output=True, text=True, timeout=60)
    for line in r.stdout.splitlines():
        if line.startswith("Rotate:"):
            try:
                return int(line.split(":")[1])
            except ValueError:
                return None
    return None


def auto_orient(png, lang="msa+eng"):
    """Fix sideways / upside-down images. Tries a few rotations and keeps the one that reads best.
    Returns the clockwise degrees that were applied (0 = unchanged). Pillow + Tesseract only."""
    from PIL import Image
    img = Image.open(png).convert("RGB")
    GOOD_ENOUGH = 40  # words that already read well: do not try other rotations
    base_score, base_words = _score(img, lang)
    if base_words >= GOOD_ENOUGH:
        return 0
    hint = _osd_rotation(png)  # may be None (Tesseract could not decide)
    order = []
    if hint:
        order.append(hint % 360)
    order += [d for d in ([90, 270] if img.width > img.height else [180]) if d not in order]
    best, best_score = 0, base_score
    for deg in [d for d in order if d]:  # compare ALL candidates: 90 vs 270 differ only by direction
        sc, _w = _score(img.rotate(-deg, expand=True), lang)  # PIL rotates counter-clockwise
        if sc > best_score:
            best, best_score = deg, sc
    # require a clear win so noise does not rotate a correct image
    if best != 0 and best_score < base_score * 1.3 + 50:
        best = 0
    if best:
        img.rotate(-best, expand=True).save(png)
    return best


def ocr_image(png, lang="msa+eng", psm=6):
    _need("tesseract")
    r = subprocess.run(["tesseract", png, "stdout", "-l", lang, "--psm", str(psm)],
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise OcrError("Tesseract could not read this page.")
    return r.stdout


MIN_TEXT_LAYER_WORDS = 25
SMALL_IMAGE_PX = 1100  # pictures narrower than this are enlarged automatically


MAX_IMAGE_PIXELS = 50_000_000


def _check_pixels(path):
    from PIL import Image as _I
    with _I.open(path) as im:
        if im.size[0] * im.size[1] > MAX_IMAGE_PIXELS:
            raise OcrError("The picture is too large (over 50 million pixels). Please reduce its size.")


def _image_width(png):
    from PIL import Image
    with Image.open(png) as im:
        return im.size[0]


def pdf_page_text(path, page):
    """Text stored inside a PDF page (empty for scans). Uses poppler's pdftotext."""
    if not shutil.which("pdftotext"):
        return ""
    try:
        r = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-layout", path, "-"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def jpeg_b64(png, max_side=1600, quality=82):
    """Downscaled JPEG of a page image as base64 text (for the optional AI image scan)."""
    import base64
    import io
    from PIL import Image
    with Image.open(png) as im:
        im = im.convert("RGB")
        im.thumbnail((max_side, max_side))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def page_kind(result):
    """Heuristic only. A receipt/invoice normally has a total, or at least a date plus a company no.
    A page with just a date (notice, certificate, form) is not treated as a receipt."""
    d = result["detected"]
    if result.get("table"):
        return "list / statement (title + table)"
    if "total" in d or ("date" in d and "reg_no" in d):
        return "receipt/invoice"
    return "not a receipt (maybe a notice or form)"


def _safe_lang(lang):
    langs = available_languages()
    parts = [p for p in (lang or "msa+eng").split("+") if p in langs]
    if not parts:
        raise OcrError("OCR language not available. Installed: " + ", ".join(langs))
    return "+".join(parts)


def _extract_sheet(path, include_text, report, max_pages, t0, custom=None):
    """Spreadsheet: each sheet is one 'page'. The cell text is exact, so there is no OCR and no page image."""
    import time
    max_pages = min(max(int(max_pages or DEFAULT_MAX_PAGES), 1), MAX_PAGES_CAP)
    report(6, "Reading spreadsheet")
    try:
        sheets, total = read_sheets(path, max_pages)
    except SheetError as e:
        raise OcrError(str(e)) from e
    if not any((text or "").strip() for _n, text in sheets):
        raise OcrError("The spreadsheet has no readable text: every visible sheet is empty (hidden sheets are skipped).")
    pages = []
    for i, (name, text) in enumerate(sheets, 1):
        report(10 + 85.0 * i / max(len(sheets), 1), f"Detecting fields, sheet {i} of {len(sheets)}")
        res = detect(text, custom=custom)
        res["page"] = i
        res["sheet_name"] = name
        res["text_source"] = "spreadsheet cell text (exact, no OCR)"
        res["rotated_degrees"] = 0
        res["page_kind"] = page_kind(res)
        if res["page_kind"] != "receipt/invoice":
            res["remarks"].append("This sheet does not look like a receipt/invoice, so the result may not be relevant.")
        res["text_chars"] = len(text)
        if include_text:
            res["text"] = text
        pages.append(res)
    report(99, "Finishing")
    return {
        "pages": pages, "page_count": len(pages), "total_pages": total,
        "truncated": bool(total and total > max_pages and len(pages) >= max_pages), "seconds": round(time.time() - t0, 1),
        "options": {"lang": None, "dpi": None, "psm": None, "preprocess": False, "auto_rotate": "off", "max_pages": max_pages},
    }


AI_DIRECT_EXT = {".pdf", ".jpg", ".jpeg", ".png"}


def images_for_ai(path, max_pages=3, dpi=200):
    """Page images of a PDF / picture as base64 JPEGs for the direct AI scan (no OCR). Spreadsheets are refused."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in AI_DIRECT_EXT:
        raise OcrError("Direct AI scan reads PDFs and pictures (JPG, PNG). Spreadsheets are already exact text: use Extract.")
    max_pages = min(max(int(max_pages or 1), 1), MAX_PAGES_CAP)
    with tempfile.TemporaryDirectory() as tmp:
        if ext != ".pdf":
            _check_pixels(path)
        return [jpeg_b64(png) for png in file_to_images(path, tmp, dpi, max_pages)]


def extract_file(path, lang="msa+eng", dpi=300, psm=6, do_preprocess=False, include_text=False, progress=None,
                 auto_rotate="images", max_pages=DEFAULT_MAX_PAGES, keep_images=False, use_pdf_text=True, custom=None,
                 rapid_python=None):
    """progress(percent, message) is optional. It may raise OcrError to cancel."""
    import time
    t0 = time.time()
    report = progress or (lambda pct, msg: None)
    report(3, "Starting")
    if os.path.splitext(path)[1].lower() in SHEET_EXT:
        return _extract_sheet(path, include_text, report, max_pages, t0, custom)
    lang = _safe_lang(lang)
    if auto_rotate is True:
        auto_rotate = "images"
    if not auto_rotate:
        auto_rotate = "off"
    if auto_rotate not in ROTATE_MODES:
        auto_rotate = "images"
    max_pages = min(max(int(max_pages or DEFAULT_MAX_PAGES), 1), MAX_PAGES_CAP)
    is_pdf = os.path.splitext(path)[1].lower() == ".pdf"
    total_pages = count_pdf_pages(path) if is_pdf else 1
    dpi = min(max(int(dpi), 150), 400)
    psm = int(psm) if int(psm) in (3, 4, 6, 11) else 6
    with tempfile.TemporaryDirectory() as tmp:
        pages = []
        report(6, "Reading file")
        if not is_pdf:
            _check_pixels(path)
        images = file_to_images(path, tmp, dpi, max_pages)
        n = len(images)
        span = 90.0 / max(n, 1)  # 8% .. 98% is shared by the pages
        for i, png in enumerate(images, 1):
            base = 8 + span * (i - 1)
            rotated = 0
            # A PDF exported from software has its own exact text: use it, no OCR needed.
            layer = pdf_page_text(path, i) if (is_pdf and use_pdf_text) else ""
            has_layer = len(layer.split()) >= MIN_TEXT_LAYER_WORDS
            if not has_layer and (auto_rotate == "all" or (auto_rotate == "images" and not is_pdf)):
                report(base, f"Checking orientation, page {i} of {n}")
                rotated = auto_orient(png, lang)
            page_image = jpeg_b64(png) if keep_images else None  # after rotation, before cleaning
            auto_clean = False
            if not do_preprocess and not has_layer and not is_pdf and _image_width(png) < SMALL_IMAGE_PX:
                auto_clean = True  # small / low-resolution picture: enlarge it, or digits get misread (63.00 -> 68.00)
            if (do_preprocess or auto_clean) and not has_layer:
                report(base + span * 0.05, f"Cleaning image, page {i} of {n}")
                preprocess(png)
            if has_layer:
                report(base + span * 0.1, f"Reading PDF text, page {i} of {n}")
                text = layer
            else:
                report(base + span * 0.1, f"Reading text, page {i} of {n}")
                text = ocr_image(png, lang, psm)
            report(base + span * 0.85, f"Detecting fields, page {i} of {n}")
            res = detect(text, custom=custom)
            if rapid_python and not has_layer and (res["not_detected"] or res.get("doubtful")):
                from .rapid import merge_missing, rapid_text  # second engine only when something is missing
                report(base + span * 0.9, f"Second reading (RapidOCR), page {i} of {n}")
                rtext = rapid_text(png, rapid_python)
                if rtext.strip():
                    merge_missing(res, detect(rtext, custom=custom))
            res["page"] = i
            res["text_source"] = "pdf text layer (exact, no OCR)" if has_layer else "OCR"
            res["rotated_degrees"] = rotated
            if auto_clean:
                res["remarks"].append("The picture is small, so it was enlarged and cleaned before reading.")
            if rotated:
                res["remarks"].append(f"The page looked sideways, so it was rotated {rotated}\u00b0 before reading.")
            res["page_kind"] = page_kind(res)
            if res["page_kind"] != "receipt/invoice":
                res["remarks"].append("This page does not look like a receipt/invoice, so the result may not be relevant.")
            res["text_chars"] = len(text)
            if include_text:
                res["text"] = text
            if page_image:
                res["_image_b64"] = page_image  # internal: the caller must remove it before returning a result
            pages.append(res)
    report(99, "Finishing")
    return {
        "pages": pages, "page_count": len(pages), "total_pages": total_pages,
        "truncated": bool(total_pages and total_pages > len(pages)), "seconds": round(time.time() - t0, 1),
        "options": {"lang": lang, "dpi": dpi, "psm": psm, "preprocess": bool(do_preprocess), "auto_rotate": auto_rotate, "max_pages": max_pages},
    }
