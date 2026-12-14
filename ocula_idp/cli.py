"""Command line / batch mode. Needs no Frappe site: it uses only ocula_idp.core.

  python -m ocula_idp.cli FILE_OR_FOLDER [...] [--csv out.csv] [--json out.json] [--labels labels.json]

Run from the app folder (apps/ocula_idp) with the bench environment active. Tesseract and poppler must be installed.
"""
import argparse
import csv
import json
import os
import sys

from .core import accuracy
from .core.ocr import ALLOWED, OcrError, extract_file


def find_files(paths, recursive=False):
    out = []
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, names in os.walk(p):
                out += [os.path.join(root, n) for n in sorted(names) if os.path.splitext(n)[1].lower() in ALLOWED]
                if not recursive:
                    break
        elif os.path.splitext(p)[1].lower() in ALLOWED and os.path.isfile(p):
            out.append(p)
        else:
            print(f"skipped (not a pdf/jpg/png file): {p}", file=sys.stderr)
    return out


def _safe_cell(v):
    """A cell that starts with = + - @ (or tab/CR) can run as a formula in Excel: prefix a quote."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", chr(9), chr(13)):
        return "'" + v
    return v


def csv_rows(file_name, result):
    return [[_safe_cell(c) for c in row] for row in _csv_rows(file_name, result)]


def _csv_rows(file_name, result):
    """Long format: one row per detected value and per item row."""
    rows = []
    for p in result["pages"]:
        for key, v in p["detected"].items():
            if key == "items":
                continue
            rows.append([file_name, p["page"], v["label"], v["value"], v["confidence_pct"], v["status"]])
        t = p.get("table")
        if t:
            for n, r in enumerate(t["rows"], 1):
                rows.append([file_name, p["page"], f"Table row {r.get('no') or n}",
                             " | ".join(x for x in (r.get("group") or "", r["item"], r["date"] or "", r["receipt_no"] or "", r["amount"]) if x),
                             "", "draft"])
            for g in t.get("groups") or []:
                rows.append([file_name, p["page"], f"Group total {g['name']}", g["subtotal"] or "", "",
                             "rows match" if g["sum_matches_subtotal"] else
                             ("rows differ" if g["sum_matches_subtotal"] is False else "no total")])
            rows.append([file_name, p["page"], "Table total", t["total"] or "", "", "rows match" if t["sum_matches_total"] else
                         ("rows differ" if t["sum_matches_total"] is False else "no total")])
        for i, it in enumerate(p.get("items") or [], 1):
            rows.append([file_name, p["page"], f"Item {i}", f"{it['name']} | qty {it['qty'] or ''} | {it['amount']}", "", "draft"])
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m ocula_idp.cli", description="Extract receipt/invoice fields from files.")
    ap.add_argument("paths", nargs="+", help="files or folders (pdf, jpg, png)")
    ap.add_argument("-r", "--recursive", action="store_true", help="also read sub-folders")
    ap.add_argument("--lang", default="msa+eng")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--psm", type=int, default=6, choices=(3, 4, 6, 11), help="Tesseract page mode (default 6)")
    ap.add_argument("--max-pages", type=int, default=5)
    ap.add_argument("--rotate", choices=("off", "images", "all"), default="images")
    ap.add_argument("--clean", action="store_true", help="clean the image before reading")
    ap.add_argument("--no-pdf-text", action="store_true", help="always OCR, even when a PDF has its own text")
    ap.add_argument("--rapid-python", help="full path to the python of a virtualenv with rapidocr-onnxruntime (second engine, fills only missing fields)")
    ap.add_argument("--csv", help="write all detected values to this CSV file")
    ap.add_argument("--json", help="write the full results to this JSON file")
    ap.add_argument("--labels", help="labels.json with correct answers: report real accuracy")
    args = ap.parse_args(argv)

    files = find_files(args.paths, args.recursive)
    if not files:
        print("No pdf/jpg/png files found.", file=sys.stderr)
        return 2
    labels = json.load(open(args.labels, encoding="utf-8")) if args.labels else None

    all_results, rows, scores = {}, [], []
    for n, path in enumerate(files, 1):
        name = os.path.basename(path)
        print(f"[{n}/{len(files)}] {name} ...", file=sys.stderr, flush=True)
        try:
            res = extract_file(path, lang=args.lang, dpi=args.dpi, psm=args.psm, max_pages=args.max_pages, auto_rotate=args.rotate,
                               do_preprocess=args.clean, include_text=False, use_pdf_text=not args.no_pdf_text, rapid_python=args.rapid_python)
        except OcrError as e:
            print(f"   failed: {e}", file=sys.stderr)
            all_results[name] = {"error": str(e)}
            continue
        all_results[name] = res
        rows += csv_rows(name, res)
        for p in res["pages"]:
            vals = {v["label"]: v["value"] for k, v in p["detected"].items() if k != "items"}
            print(f"   page {p['page']} ({p['page_kind']}, {p['text_source']}): "
                  + (", ".join(f"{k}={v}" for k, v in list(vals.items())[:6]) or "nothing detected")
                  + (f"  [+{len(p['items'])} items]" if p.get("items") else ""))
            if labels and name in labels:
                s = accuracy.score_page(p, accuracy.labels_for(labels[name], p["page"]))
                s["file"], s["page"] = name, p["page"]
                scores.append(s)

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["file", "page", "field", "value", "confidence_pct", "status"])
            w.writerows(rows)
        print(f"CSV written: {args.csv} ({len(rows)} rows)")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(all_results, f, ensure_ascii=False, indent=1)
        print(f"JSON written: {args.json}")
    if labels is not None:
        print("\nAccuracy against your labels:")
        for s in scores:
            for f in s["fields"]:
                mark = {"correct": "OK   ", "wrong": "WRONG", "missed": "MISS "}[f["status"]]
                print(f"  {mark} {s['file']} p{s['page']} {f['field']}: expected {f['expected']!r}, got {f['got']!r}")
            if s["items"]:
                it = s["items"]
                print(f"  items {s['file']} p{s['page']}: {it['correct']}/{it['expected']} rows correct ({it['found']} found)")
        print("Summary:", json.dumps(accuracy.summarize(scores)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
