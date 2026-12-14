"""Optional second OCR engine (RapidOCR) run in a separate virtualenv. Plain Python, no frappe.
Used only to fill fields the main engine (Tesseract) did not find."""
import os
import subprocess

RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rapid_runner.py")
MAX_CHARS = 20000
ARBITRATED = ('total', 'vendor', 'date')


def usable(python_path):
    p = (python_path or "").strip()
    return bool(p) and os.path.isabs(p) and os.path.isfile(p) and os.access(p, os.X_OK)


def rapid_text(png, python_path, timeout=120):
    """Text read by RapidOCR, or "" when it is not set up or fails (the caller then keeps the Tesseract result)."""
    if not usable(python_path):
        return ""
    try:
        r = subprocess.run([python_path, "-I", RUNNER, png], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout[:MAX_CHARS] if r.returncode == 0 else ""


def merge_missing(main, extra):
    """Add to result `main` the fields found only in `extra`. Returns the list of field labels that were added."""
    added = []
    for key, v in (extra.get("detected") or {}).items():
        if v.get("custom"):
            continue
        cur = main["detected"].get(key)
        if cur is not None:
            # both engines found it but read it differently: the reading with the higher confidence wins
            # (confidence already counts the amount cross-checks and company-name hints); ties keep Tesseract
            if key in ARBITRATED and cur["value"] != v["value"] and v["confidence_pct"] > cur["confidence_pct"]:
                main["detected"][key] = dict(v, engine="RapidOCR")
                added.append(v["label"] + " (changed)")
            continue
        main["detected"][key] = dict(v, confidence_pct=int(v["confidence_pct"] * 0.9), engine="RapidOCR")
        label = v["label"]
        if label in main["not_detected"]:
            main["not_detected"].remove(label)
        added.append(label)
    if added:
        main["detected_count"] = len(main["detected"])
        main["remarks"].append("Found by the second OCR engine (RapidOCR), please check: " + ", ".join(added) + ".")
    return added
