"""Tests for accuracy mode, CLI helpers, the MCP server and the PDF text layer. No Frappe site needed."""
import json
import os
import shutil
import tempfile
import unittest

from ocula_idp import cli, mcp_server
from ocula_idp.core import accuracy, ocr


def _pdf_with_text(lines):
    """A tiny one-page PDF that has real text (no scan)."""
    stream = "BT /F1 12 Tf 50 740 Td 14 TL " + " ".join(f"({l}) Tj T*" for l in lines) + " ET"
    objs = [
        "<</Type/Catalog/Pages 2 0 R>>",
        "<</Type/Pages/Kids[3 0 R]/Count 1>>",
        "<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        f"<</Length {len(stream)}>>\nstream\n{stream}\nendstream",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<</Root 1 0 R/Size {len(objs) + 1}>>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


class TestAccuracy(unittest.TestCase):
    PAGE = {"detected": {"vendor": {"value": "A.C.M.E. TRADING"}, "total": {"value": "2600.00"}, "date": {"value": "2026-05-04"}},
            "items": [{"name": "HP XY1002AB", "qty": "1", "amount": "2500.00"},
                      {"name": "BIG SHOPPING BAG", "qty": "1", "amount": "0.00"}]}

    def test_fields_wrong_and_missed(self):
        s = accuracy.score_page(self.PAGE, {"vendor": "Acme Trading", "total": "2599.00", "date": "2026-05-04", "phone": "088-1"})
        st = {f["field"]: f["status"] for f in s["fields"]}
        self.assertEqual(st, {"vendor": "correct", "total": "wrong", "date": "correct", "phone": "missed"})
        m = accuracy.summarize([s])
        self.assertEqual((m["correct"], m["wrong"], m["missed"], m["accuracy_pct"]), (2, 1, 1, 50.0))

    def test_items(self):
        s = accuracy.score_page(self.PAGE, {"items": [{"name": "HP XY1002AB", "qty": "1", "amount": "2500.00"},
                                                       {"name": "BIG SHOPPING BAG", "qty": "2", "amount": "0.00"},
                                                       {"name": "CANON E410", "amount": "0.00"}]})
        self.assertEqual([r["status"] for r in s["items"]["rows"]], ["correct", "wrong", "missed"])
        self.assertEqual(accuracy.summarize([s])["item_rows_correct"], 1)

    def test_labels_for_pages(self):
        self.assertEqual(accuracy.labels_for({"pages": {"2": {"total": "1.00"}}}, 2), {"total": "1.00"})
        self.assertEqual(accuracy.labels_for({"total": "1.00"}, 2), {})
        self.assertEqual(accuracy.labels_for({"total": "1.00"}, 1), {"total": "1.00"})


class TestCli(unittest.TestCase):
    def test_find_files_and_csv(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("a.pdf", "b.PNG", "c.txt"):
                open(os.path.join(d, n), "wb").close()
            self.assertEqual([os.path.basename(p) for p in cli.find_files([d])], ["a.pdf", "b.PNG"])
        res = {"pages": [{"page": 1, "detected": {"vendor": {"label": "Shop", "value": "X", "confidence_pct": 70, "status": "found"},
                                                  "items": {"label": "Items", "value": "x", "confidence_pct": 50, "status": "found"}},
                          "items": [{"name": "Bag", "qty": "2", "amount": "3.00"}]}]}
        rows = cli.csv_rows("f.pdf", res)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][:4], ["f.pdf", 1, "Shop", "X"])
        self.assertIn("Bag", rows[1][3])


class _Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


class _FakeSession:
    def __init__(self):
        self.calls = []

    def post(self, url, data=None, files=None, headers=None, timeout=None):
        self.calls.append((url, data, files, headers))
        if url.endswith("upload_file"):
            return _Resp(200, {"message": {"file_url": "/private/files/x.png"}})
        if url.endswith("extract_file"):
            return _Resp(200, {"message": {"result_id": "r1", "total_pages": 1, "ai_scan_ready": True, "pages": [{
                "page": 1, "page_kind": "receipt/invoice", "text": "RAW",
                "detected": {"total": {"label": "Total", "value": "9.00", "confidence_pct": 80, "status": "found"}},
                "items": [], "not_detected": ["Date"], "remarks": []}]}})
        if url.endswith("ai_scan"):
            return _Resp(200, {"message": {"summary": {"same": 1}}})
        return _Resp(403, {"exception": "PermissionError"})


class TestMcp(unittest.TestCase):
    def setUp(self):
        self.sess = _FakeSession()
        self.client = mcp_server.OculaIDPClient("http://site", "k", "s", session=self.sess)
        self.f = lambda: self.client

    def rpc(self, method, params=None, mid=1):
        return mcp_server.handle({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}, self.f)

    def test_initialize_and_list(self):
        r = self.rpc("initialize", {"protocolVersion": "2024-11-05"})
        self.assertEqual(r["result"]["serverInfo"]["name"], "ocula_idp")
        names = [t["name"] for t in self.rpc("tools/list")["result"]["tools"]]
        self.assertEqual(names, ["ocula_idp_extract_file", "ocula_idp_ai_scan", "ocula_idp_ai_explain"])
        self.assertIsNone(mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, self.f))
        self.assertEqual(self.rpc("nope")["error"]["code"], -32601)

    def test_extract_local_file_uploads_then_extracts(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.png")
            open(p, "wb").write(b"x")
            self.client.upload_dir = d
            r = self.rpc("tools/call", {"name": "ocula_idp_extract_file", "arguments": {"path": p, "watchlist": [{"name": "A"}]}})
        out = json.loads(r["result"]["content"][0]["text"])
        self.assertNotIn("isError", r["result"])
        self.assertEqual(out["result_id"], "r1")
        self.assertEqual(out["pages"][0]["detected"]["total"]["value"], "9.00")
        self.assertNotIn("text", out["pages"][0])  # raw text only on request
        self.assertTrue(self.sess.calls[0][0].endswith("upload_file"))
        self.assertEqual(self.sess.calls[1][1]["file_url"], "/private/files/x.png")
        self.assertEqual(self.sess.calls[1][3]["Authorization"], "token k:s")

    def test_errors_are_tool_errors(self):
        bad = self.rpc("tools/call", {"name": "ocula_idp_extract_file", "arguments": {"path": "C:/x/secret.txt"}})
        self.assertTrue(bad["result"]["isError"])
        self.assertTrue(self.rpc("tools/call", {"name": "ocula_idp_extract_file", "arguments": {}})["result"]["isError"])
        self.assertTrue(self.rpc("tools/call", {"name": "ocula_idp_ai_explain", "arguments": {"result_id": "r"}})["result"]["isError"])  # site said 403
        self.assertTrue(self.rpc("tools/call", {"name": "unknown", "arguments": {}})["result"]["isError"])
        self.assertTrue(self.rpc("tools/call", {"name": "ocula_idp_ai_scan", "arguments": {}})["result"]["isError"])  # missing result_id

    def test_upload_only_from_the_allowed_folder(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
            inside, outside = os.path.join(d, "a.png"), os.path.join(other, "b.png")
            for p in (inside, outside):
                with open(p, "wb") as f:
                    f.write(b"x")
            args = lambda p: {"name": "ocula_idp_extract_file", "arguments": {"path": p}}
            self.assertTrue(self.rpc("tools/call", args(inside))["result"]["isError"])    # no folder configured
            self.client.upload_dir = d
            self.assertTrue(self.rpc("tools/call", args(outside))["result"]["isError"])   # outside the folder
            self.assertTrue(self.rpc("tools/call", args(os.path.join(d, "..", os.path.basename(other), "b.png")))["result"]["isError"])
            self.assertNotIn("isError", self.rpc("tools/call", args(inside))["result"])

    def test_missing_config(self):
        with self.assertRaises(mcp_server.ToolError):
            mcp_server.OculaIDPClient("", "", "")


class TestTitleAndTable(unittest.TestCase):
    TEXT = ("PERINCIAN PEMBELANJAAN BAHAN MENTAH\nBAGI OPERASI RESTORAN BULAN NOVEMBER 2026\n\n"
            "NO.  ITEM  TARIKH  NO RESIT  JUMLAH (RM)\n"
            "1  Oregano, parsley,soup cream etc  1/12/2026  H03903202612010110  61.80\n"
            "2  Breadcrumb orange, salted butter  1/12/2026  CS/70691  313.30\n"
            "3  Telur Gred Medium  27/11/2026  INV001681  63,00\n"
            "4  Minyak masak 5kg  28/11/2026  RSP-0099  455.55\n"
            "                                                      893.65\n")

    def test_rows_title_total_and_sum_check(self):
        from ocula_idp.core.detect import detect
        d = detect(self.TEXT)
        t = d["table"]
        self.assertTrue(t["title"].startswith("PERINCIAN PEMBELANJAAN"))
        self.assertEqual([r["no"] for r in t["rows"]], ["1", "2", "3", "4"])
        self.assertEqual(t["rows"][0]["receipt_no"], "H03903202612010110")
        self.assertEqual((t["rows"][2]["date"], t["rows"][2]["amount"]), ("2026-11-27", "63.00"))  # comma decimal
        self.assertEqual((t["total"], t["sum_of_rows"], t["sum_matches_total"]), ("893.65", "893.65", True))
        self.assertEqual(d["detected"]["total"]["value"], "893.65")
        for gone in ("Shop", "Address", "Items", "Date"):   # not meaningful for a list of purchases
            self.assertNotIn(gone, [v["label"] for v in d["detected"].values()])

    def test_mismatch_total_and_total_beside_row(self):
        from ocula_idp.core.detect import detect
        txt = self.TEXT.replace("893.65", "900.00")
        d = detect(txt)
        self.assertFalse(d["table"]["sum_matches_total"])
        self.assertTrue(any("add up" in r for r in d["remarks"]))
        side = "NO ITEM TARIKH NO RESIT JUMLAH\n1 Garam 1/12/2026 A1 10.00\n2 Gula 1/12/2026 B2 5.00 15.00\n"
        self.assertEqual(detect(side)["table"]["total"], "15.00")

    def test_item_table_of_one_receipt_is_not_a_ledger(self):
        from ocula_idp.core.detect import detect
        txt = "NO ITEM CODE DESCRIPTION QTY U.PRICE AMOUNT\n1 PEN01 PEN BIRU 2 1.50 3.00\n"
        self.assertIsNone(detect(txt)["table"])

    def test_page_kind_and_csv(self):
        from ocula_idp.core.detect import detect
        d = detect(self.TEXT)
        self.assertEqual(ocr.page_kind(d), "list / statement (title + table)")
        rows = cli.csv_rows("l.pdf", {"pages": [dict(d, page=1)]})
        self.assertTrue(any(r[2] == "Table total" and r[3] == "893.65" and r[5] == "rows match" for r in rows))


class TestGroupedDatedTable(unittest.TestCase):
    TEXT = ("1. PERBELANJAAN\nBUTIRAN PERBELANJAAN:\n\n"
            "PERJALANAN DAN PENGANGKUTAN\nTravel and Transports\n"
            "Pengangkutan ahli projek (UMS-Kg Darau) (2 trip x 1 29/07/2026 649587369 |RM 378.00\nhari)\n"
            "JUMLAH (A) RM 378.00\n\n"
            "BEKALAN DAN BAHAN PROGRAM\nSupplies and programme materials\n"
            "aluminium, foil, dark compund, dried cranberi, spatula, 28/07/2026 SPPR02202607280085 |RM 337.40\nmarie biscuit, tart mould etc.\n"
            "Bahan tepung, santan, whipped cream, gula, 30/07/2026 RM 379,10\nmentega, telur, etc\n"
            "45L electric oven, waranty, SST 29/07/2026 GS039*SC530972 852.00\n"
            "JUMLAH (B) RM 1,568.50\n"
            "JUMLAH PERBELANJAAN RM 1,946.50\n")

    def test_rows_groups_and_totals(self):
        from ocula_idp.core.extractors import extract_table
        t = extract_table(self.TEXT)
        self.assertEqual([r["amount"] for r in t["rows"]], ["378.00", "337.40", "379.10", "852.00"])
        self.assertEqual(t["rows"][0]["item"], "Pengangkutan ahli projek (UMS-Kg Darau) (2 trip x 1 hari)")
        self.assertEqual((t["rows"][0]["date"], t["rows"][0]["receipt_no"]), ("2026-07-29", "649587369"))
        self.assertIsNone(t["rows"][1]["receipt_no"] and None) if False else None
        self.assertEqual(t["rows"][2]["receipt_no"], None)           # no receipt no. printed on this row
        self.assertTrue(t["rows"][1]["item"].endswith("tart mould etc."))
        self.assertTrue(t["rows"][2]["item"].endswith("telur, etc"))
        self.assertEqual(t["rows"][3]["receipt_no"], "GS039*SC530972")  # no "RM" before the amount
        self.assertEqual([(g["name"], g["name_en"], g["subtotal"], g["sum_matches_subtotal"]) for g in t["groups"]],
                         [("PERJALANAN DAN PENGANGKUTAN", "Travel and Transports", "378.00", True),
                          ("BEKALAN DAN BAHAN PROGRAM", "Supplies and programme materials", "1568.50", True)])
        self.assertEqual((t["total"], t["sum_of_rows"], t["sum_matches_total"]), ("1946.50", "1946.50", True))
        self.assertIn("PERBELANJAAN", t["title"])

    def test_wrong_subtotal_is_reported_and_receipts_do_not_match(self):
        from ocula_idp.core.detect import detect
        d = detect(self.TEXT.replace("RM 1,568.50", "RM 9,999.00"))
        self.assertTrue(any("BEKALAN" in r and "9999.00" in r for r in d["remarks"]))
        self.assertIsNone(detect("SHOP SDN BHD\nDATE : 04/05/2026\nTOTAL RM 15.00\n")["table"])
        self.assertIsNone(detect("Item A 3.00\nPaid 05/05/2026 RM 3.00\n")["table"])  # one dated line only


class TestSpreadsheet(unittest.TestCase):
    def _xlsx(self, d):
        import datetime
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Invoice"
        ws.append(["KEDAI CONTOH SDN BHD"])
        ws.append(["Invoice No", "INV-2026-0042"])
        ws.append(["Date", datetime.date(2026, 5, 5)])
        ws.append(["Customer", "Ali Bin Abu"])
        ws.append(["No", "Code", "Description", "Qty", "Unit Price", "Amount"])
        ws.append([1, "PEN01", "PEN BIRU", 2, 1.5, 3.0])
        ws.append([2, "KRT01", "KERTAS A4", 1, 12, 12])
        for r in (6, 7):
            for c in "EF":
                ws[f"{c}{r}"].number_format = "#,##0.00"
        ws.append(["Subtotal", None, None, None, None, 15])
        ws.append(["Total RM", None, None, None, None, 15.0])
        ws["F8"].number_format = ws["F9"].number_format = "#,##0.00"
        other = wb.create_sheet("Notes")
        other.append(["nothing useful here"])
        hidden = wb.create_sheet("Hidden")
        hidden.sheet_state = "hidden"
        hidden.append(["secret"])
        p = os.path.join(d, "inv.xlsx")
        wb.save(p)
        return p

    def test_xlsx_read_as_cell_text_no_ocr(self):
        with tempfile.TemporaryDirectory() as d:
            res = ocr.extract_file(self._xlsx(d), include_text=True)
        self.assertEqual(res["total_pages"], 2)              # hidden sheet is not counted
        pg = res["pages"][0]
        self.assertEqual(pg["text_source"], "spreadsheet cell text (exact, no OCR)")
        self.assertEqual(pg["sheet_name"], "Invoice")
        det = {k: v["value"] for k, v in pg["detected"].items()}
        self.assertEqual(det["receipt_no"], "INV-2026-0042")
        self.assertEqual(det["date"], "2026-05-05")
        self.assertEqual(det["customer"], "Ali Bin Abu")
        self.assertEqual(det["total"], "15.00")
        self.assertEqual(det["subtotal"], "15.00")
        self.assertEqual([(i["code"], i["qty"], i["unit_price"], i["amount"]) for i in pg["items"]],
                         [("PEN01", "2", "1.50", "3.00"), ("KRT01", "1", "12.00", "12.00")])
        self.assertNotIn("secret", json.dumps(res))

    def test_csv_and_limits(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.csv")
            open(p, "w", encoding="utf-8").write("Invoice No;INV-7\nDate;05/05/2026\nTotal RM;9.50\n")
            det = ocr.extract_file(p)["pages"][0]["detected"]
            self.assertEqual((det["receipt_no"]["value"], det["total"]["value"]), ("INV-7", "9.50"))
            bad = os.path.join(d, "bad.xlsx")
            open(bad, "wb").write(b"not a zip")
            with self.assertRaises(ocr.OcrError):
                ocr.extract_file(bad)
        self.assertIn(".xlsx", ocr.ALLOWED)


@unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdftoppm") and shutil.which("tesseract"), "poppler/tesseract not installed")
class TestPdfTextLayer(unittest.TestCase):
    LINES = ["KEDAI CONTOH SDN BHD", "Invoice No: INV-0099", "Date: 05/05/2026", "Item one 3.00", "Item two 4.50",
             "TOTAL RM 7.50", "Thank you for shopping with us again soon and please come back"]

    def test_text_layer_used_without_ocr(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "digital.pdf")
            open(p, "wb").write(_pdf_with_text(self.LINES))
            self.assertGreaterEqual(len(ocr.pdf_page_text(p, 1).split()), ocr.MIN_TEXT_LAYER_WORDS)
            res = ocr.extract_file(p, dpi=150, max_pages=1)
            pg = res["pages"][0]
            self.assertEqual(pg["text_source"], "pdf text layer (exact, no OCR)")
            self.assertEqual(pg["detected"]["total"]["value"], "7.50")
            self.assertEqual(pg["detected"]["receipt_no"]["value"], "INV-0099")
            off = ocr.extract_file(p, dpi=150, max_pages=1, use_pdf_text=False)
            self.assertEqual(off["pages"][0]["text_source"], "OCR")


class TestSheetLayouts(unittest.TestCase):
    def test_label_and_value_far_apart_and_merged(self):
        import openpyxl
        from ocula_idp.core.detect import detect
        from ocula_idp.core.sheet import read_sheets
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "f.xlsx")
            wb = openpyxl.Workbook()
            ws = wb.active
            ws["A1"], ws["F1"] = "Invoice No", "INV-9001"          # empty cells in between
            ws["A2"], ws["C2"] = "Date", "05/05/2026"
            ws["A3"] = "Total RM"
            ws["D3"] = 99.5
            ws.merge_cells("D3:F3")                                  # value in a merged block
            wb.save(path)
            text = read_sheets(path, 5)[0][0][1]
            d = detect(text)["detected"]
            self.assertEqual(d["receipt_no"]["value"], "INV-9001")
            self.assertEqual(d["date"]["value"], "2026-05-05")
            self.assertEqual(d["total"]["value"], "99.50")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestSheetAmountColumn(unittest.TestCase):
    def test_whole_number_in_amount_column_keeps_its_row(self):
        import openpyxl
        from ocula_idp.core.extractors import extract_table
        from ocula_idp.core.sheet import read_sheets
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "t.xlsx")
            wb = openpyxl.Workbook()
            ws = wb.active
            for r in ([["PERINCIAN PERBELANJAAN"], ["NO", "ITEM", "TARIKH", "NO RESIT", "JUMLAH (RM)"],
                       [1, "Alat tulis", "03/11/2026", "R-001", 25.5], [2, "Pengangkutan", "05/11/2026", "R-002", 120],
                       [3, "Makanan", "07/11/2026", "R-003", 60.25], [None, "JUMLAH", None, None, 205.75]]):
                ws.append(r)
            wb.save(path)
            sheets, _ = read_sheets(path, 5)
            self.assertIn("120.00", sheets[0][1])
            self.assertTrue(sheets[0][1].splitlines()[2].startswith("1  Alat tulis"))  # NO column stays whole numbers
            t = extract_table(sheets[0][1])
            self.assertEqual([r["amount"] for r in t["rows"]], ["25.50", "120.00", "60.25"])
            self.assertTrue(t["sum_matches_total"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestCustomFields(unittest.TestCase):
    TEXT = ("ACME TRADING SDN BHD\nPO No.: PO-2026-118\nDelivery date   12/11/2026\nClaim amount\nRM 1,250.50\n"
            "Contact: 012-345 6789\nRef: AB-77x\nBatch 4471\nTOTAL RM 1,250.50\n")
    DEFS = ("# comment\nPO No.\nDelivery date | date\nClaim amount | amount\nContact | phone\nBatch | number\n"
            "Ref | regex | Ref[:\\s]+([A-Z0-9-]+)\nMissing thing\n")

    def test_parse_and_find(self):
        from ocula_idp.core.custom import extract_custom, parse_defs
        defs, problems = parse_defs(self.DEFS)
        self.assertEqual(problems, [])
        self.assertEqual(len(defs), 7)
        got = {d["label"]: extract_custom(self.TEXT, [d])[d["key"]] for d in defs}
        self.assertEqual(got["PO No."].value, "PO-2026-118")
        self.assertEqual(got["Delivery date"].value, "2026-11-12")
        self.assertEqual(got["Claim amount"].value, "1250.50")          # value on the next line
        self.assertLess(got["Claim amount"].confidence, got["PO No."].confidence)
        self.assertEqual(got["Contact"].value, "012-3456789")
        self.assertEqual(got["Batch"].value, "4471")
        self.assertEqual(got["Ref"].value, "AB-77x")
        self.assertEqual(got["Missing thing"].status, "not found")

    def test_bad_lines_are_reported_not_fatal(self):
        from ocula_idp.core.custom import parse_defs
        defs, problems = parse_defs("Good\nBad | nonsense\nRx | regex | (\nRx2 | regex\n | text\nGood\n")
        self.assertEqual([d["label"] for d in defs], ["Good"])
        self.assertEqual(len(problems), 5)

    def test_dangerous_regex_is_refused(self):
        from ocula_idp.core.custom import parse_defs
        defs, problems = parse_defs("Bad | regex | (a+)+$\nBad2 | regex | (a|aa)+$\nBad3 | regex | (x{2,})+\nOk | regex | Ref ([0-9]+)")
        self.assertEqual([d["label"] for d in defs], ["Ok"])
        self.assertEqual(len(problems), 3)

    def test_polynomial_regex_and_long_lines(self):
        import time
        from ocula_idp.core.custom import extract_custom, parse_defs
        defs, problems = parse_defs("A | regex | .*.*.*.*!\nB | regex | \\w+\\w+\\w+\\w+!\nC | regex | [a-z]*[a-z]*[a-z]*[a-z]*!\nOk | regex | Ref ([0-9]+)\nAmt | amount")
        self.assertEqual([d["label"] for d in defs], ["Ok", "Amt"])
        self.assertEqual(len(problems), 3)
        t0 = time.time()
        r = extract_custom("Amt " + "1" * 15000 + "\nRef 12", defs)
        self.assertLess(time.time() - t0, 1.0)
        self.assertEqual(r["custom_ok"].value, "12")

    def test_detect_adds_custom_fields(self):
        from ocula_idp.core.custom import parse_defs
        from ocula_idp.core.detect import detect
        defs, _ = parse_defs("PO No.\nMissing thing")
        r = detect(self.TEXT, custom=defs)
        self.assertEqual(r["detected"]["custom_po_no"]["value"], "PO-2026-118")
        self.assertTrue(r["detected"]["custom_po_no"]["custom"])
        self.assertIn("Missing thing", r["not_detected"])
        self.assertEqual(r["total_fields"], len(detect(self.TEXT)["detected"]) * 0 + detect(self.TEXT)["total_fields"] + 2)
        self.assertNotIn("custom_po_no", detect(self.TEXT)["detected"])   # no definitions, nothing added


class TestRealWorldFixes(unittest.TestCase):
    """Cases found by running the public SROIE sample receipts (made-up text with the same shape)."""

    def test_vendor_skips_a_lowercase_name_line_above_the_company(self):
        from ocula_idp.core.extractors import extract_vendor
        self.assertEqual(extract_vendor("tan woon yann\nMR D.I.Y. (JOHOR) SDN BHD\n(CO.REG :933109-X)\nLOT 1851-A\n").value,
                         "MR D.I.Y. (JOHOR) SDN BHD")
        self.assertEqual(extract_vendor("tan chay yee\nINDAH GIFT & HOME DECO\n27, JALAN DEDAP 13,\n").value, "INDAH GIFT & HOME DECO")

    def test_vendor_normal_cases_unchanged(self):
        from ocula_idp.core.extractors import extract_vendor
        self.assertEqual(extract_vendor("Family Farm\nSDN BHD\n").value, "Family Farm")
        self.assertEqual(extract_vendor("ASIA MART\nNO.23 BATU 10\n").value, "ASIA MART")

    def test_rounded_total_beats_plain_total(self):
        from ocula_idp.core.extractors import extract_total
        t = "TOTAL RM 33.92\nROUNDING ADJUSTMENT -RM 0.02\nTOTAL ROUNDED RM 33,90\nCASH RM 50.00\n"
        self.assertEqual(extract_total(t).value, "33.90")
        self.assertEqual(extract_total("Total : 9.00\nRounding Adjustment : 0.00\nRounded Total (RM): 9.00\n").value, "9.00")
        self.assertEqual(extract_total("Sub Total 10.00\nTotal 10.60\nCash 20.00\n").value, "10.60")

    def test_address_is_joined_over_its_lines(self):
        from ocula_idp.core.extractors import extract_address
        a = extract_address("BOOK STORE SDN BHD\nNO.53 55,57 & 59, JALAN SAGU 18,\nTAMAN DAYA,\n81100 JOHOR BAHRU,\nJOHOR.\nTel: 07-1234567\n")
        self.assertEqual(a.value, "NO.53 55,57 & 59, JALAN SAGU 18, TAMAN DAYA, 81100 JOHOR BAHRU, JOHOR.")
        b = extract_address("SHOP\nNo: 28, JALAN ASTANA 1C,\nBANDAR BUKIT RAJA, 41050\nKLANG SELANGOR D.E, MALAYSIA\nROC No. : (1072825-A)\n")
        self.assertTrue(b.value.endswith("MALAYSIA") and "ROC" not in b.value)
        c = extract_address("SHOP\nNO.23 BATU 10, TAMAN SENTOSA\nINVOICE NO 12\nTotal 5.00\n")
        self.assertEqual(c.value, "NO.23 BATU 10, TAMAN SENTOSA")   # stops before the invoice line

    def test_total_ignores_a_misread_rounded_line(self):
        from ocula_idp.core.extractors import extract_total
        self.assertEqual(extract_total("Total : 9.00\nRounding Adjustment : 0.00\nRound :d Total (RM): 9.60\n").value, "9.00")

    def test_company_line_with_ocr_slip_still_wins_and_is_not_the_address(self):
        from ocula_idp.core.extractors import extract_address, extract_vendor
        t = "tan woon yann\nBOOK TA -K (TAMAN DAYA) SDN 8HD\nNO.5 55,57 & 59, JALAN SAGU 18,\nTAMAN DAYA.\n81100 JOHOR BAHRU,\nJOHOR\n"
        self.assertTrue(extract_vendor(t).value.startswith("BOOK TA"))
        self.assertTrue(extract_address(t).value.startswith("NO.5 55,57"))

    def test_month_first_date(self):
        from ocula_idp.core.extractors import extract_date
        self.assertEqual(extract_date("DATE : 12/28/2017 10:17 PM\n").value, "2017-12-28")
        self.assertEqual(extract_date("DATE : 03/04/2017\n").value, "2017-04-03")  # DD/MM stays the rule


if __name__ == "__main__":
    unittest.main()


class TestAiUsage(unittest.TestCase):
    def _post(self, body):
        class R:
            status_code = 200
            def json(self_):
                return body
        return lambda *a, **k: R()

    def test_openai_usage_is_captured(self):
        from ocula_idp.core.ai import call_ai
        u = {}
        call_ai("OpenAI-compatible", "m", "k", "p", usage=u, post=self._post(
            {"choices": [{"message": {"content": "x"}}], "usage": {"prompt_tokens": 120, "completion_tokens": 30}}))
        self.assertEqual(u, {"input_tokens": 120, "output_tokens": 30})

    def test_anthropic_usage_is_captured(self):
        from ocula_idp.core.ai import call_ai
        u = {}
        call_ai("Anthropic", "m", "k", "p", usage=u, post=self._post(
            {"content": [{"text": "x"}], "usage": {"input_tokens": 7, "output_tokens": 3}}))
        self.assertEqual(u, {"input_tokens": 7, "output_tokens": 3})

    def test_missing_usage_is_zero_and_cost(self):
        from ocula_idp.core.ai import call_ai, estimate_cost
        u = {}
        call_ai("OpenAI-compatible", "m", "k", "p", usage=u, post=self._post({"choices": [{"message": {"content": "x"}}]}))
        self.assertEqual(u, {"input_tokens": 0, "output_tokens": 0})
        self.assertIsNone(estimate_cost(1000, 1000, 0, 0))
        self.assertAlmostEqual(estimate_cost(1_000_000, 500_000, 2.0, 4.0), 4.0)


class TestHardening(unittest.TestCase):
    def test_cli_csv_quotes_formulas(self):
        res = {"pages": [{"page": 1, "detected": {"shop": {"label": "Shop", "value": "=HYPERLINK(1)", "confidence_pct": 70, "status": "ok"}}}]}
        rows = cli.csv_rows("f.png", res)
        self.assertEqual(rows[0][3], "'=HYPERLINK(1)")

    def test_zip_bomb_with_forged_header_is_refused(self):
        import zipfile
        from ocula_idp.core import sheet
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "b.xlsx")
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("a.xml", b"0" * (3 * 1024 * 1024))
            old = sheet.MAX_UNPACKED
            sheet.MAX_UNPACKED = 1024 * 1024
            try:
                with self.assertRaises(sheet.SheetError):
                    sheet.read_sheets(path)
            finally:
                sheet.MAX_UNPACKED = old
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_huge_pdf_page_is_refused(self):
        from unittest import mock
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "h.pdf")
            open(path, "wb").write(b"%PDF-1.4\n")
            with mock.patch.object(ocr, "pdf_page_size", return_value=(14400.0, 14400.0)), \
                 mock.patch.object(ocr, "_need"):
                with self.assertRaises(ocr.OcrError):
                    ocr.file_to_images(path, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_empty_spreadsheet_gives_a_clear_error(self):
        import openpyxl
        tmp = tempfile.mkdtemp()
        try:
            path = os.path.join(tmp, "e.xlsx")
            wb = openpyxl.Workbook()
            wb.active["A1"] = None
            wb.save(path)
            with self.assertRaises(ocr.OcrError) as cm:
                ocr.extract_file(path)
            self.assertIn("no readable text", str(cm.exception))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestSecondEngine(unittest.TestCase):
    def test_merge_adds_only_missing_fields(self):
        from ocula_idp.core.rapid import merge_missing
        main = {"detected": {"total": {"label": "Total", "value": "5.00", "confidence_pct": 80, "status": "found"}},
                "not_detected": ["Shop"], "detected_count": 1, "remarks": []}
        extra = {"detected": {"total": {"label": "Total", "value": "9.99", "confidence_pct": 80, "status": "found"},
                              "vendor": {"label": "Shop", "value": "A SDN BHD", "confidence_pct": 70, "status": "found"}}}
        added = merge_missing(main, extra)
        self.assertEqual(added, ["Shop"])
        self.assertEqual(main["detected"]["total"]["value"], "5.00")
        self.assertEqual(main["detected"]["vendor"]["engine"], "RapidOCR")
        self.assertNotIn("Shop", main["not_detected"])

    def test_bad_python_path_is_ignored(self):
        from ocula_idp.core.rapid import rapid_text, usable
        self.assertFalse(usable("python"))
        self.assertFalse(usable("/nonexistent/python"))
        self.assertEqual(rapid_text("x.png", "/nonexistent/python"), "")


class TestDirectAiScan(unittest.TestCase):
    def test_prompt_without_ocr_text_has_no_ocr_block(self):
        from ocula_idp.core.ai import build_scan_prompt
        self.assertNotIn("OCR text (hint only)", build_scan_prompt(""))
        self.assertIn("OCR text (hint only)", build_scan_prompt("some text"))

    def test_scan_to_page_shape(self):
        from ocula_idp.core.ai import scan_to_page
        p = scan_to_page({"vendor": "ACME TRADING", "total": 13.5, "date": "2026-03-12", "phone": None,
                          "items": [{"name": "Pen", "qty": 2, "amount": 7}]}, 1)
        self.assertEqual(p["detected"]["total"]["value"], "13.50")
        self.assertIsNone(p["detected"]["total"]["confidence_pct"])
        self.assertEqual(p["detected"]["total"]["status"], "ai")
        self.assertIn("Phone", p["not_detected"])
        self.assertEqual(p["items"][0]["amount"], "7.00")
        self.assertEqual(p["page_kind"], "receipt/invoice")

    def test_empty_ai_answer_is_not_a_receipt(self):
        from ocula_idp.core.ai import scan_to_page
        self.assertEqual(scan_to_page({}, 1)["page_kind"], "unknown")

    def test_detected_fields_carry_their_source_line(self):
        from ocula_idp.core.detect import detect
        r = detect("ACME TRADING SDN BHD\nTOTAL 13.50\n")
        self.assertIn("TOTAL", r["detected"]["total"]["source"])

    def test_spreadsheet_refused_for_direct_scan(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "a.csv")
            open(p, "w").write("a,b\n")
            with self.assertRaises(ocr.OcrError):
                ocr.images_for_ai(p)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
