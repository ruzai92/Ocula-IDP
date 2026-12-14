import ast
import pathlib
import unittest
from datetime import date

from ocula_idp.core import extractors as ex
from ocula_idp.core import validators as va

FULL = """KEDAI RUNCIT AMIR SDN BHD
(SSM 201901234567)
No 12, Jalan Bunga Raya, 50000 Kuala Lumpur
Tel: 03-2345 6789
SST ID: W10-1808-32000123
Tarikh: 05/12/2026
Teh tarik 3.50
Nasi lemak 5.50
Subtotal 9.00
SST 6% 0.54
JUMLAH BESAR RM 9.54
Tunai 10.00
"""


class TestExtractors(unittest.TestCase):
    def test_all_found(self):
        r = ex.extract_all(FULL)
        self.assertEqual(r["vendor"].value, "KEDAI RUNCIT AMIR SDN BHD")
        self.assertEqual(r["date"].value, "2026-12-05")
        self.assertEqual(r["total"].value, "9.54")
        self.assertEqual(r["tax"].value, "0.54")
        self.assertEqual(r["reg_no"].value, "W10-1808-32000123")
        self.assertEqual(r["phone"].value, "03-23456789")
        self.assertIn("Jalan", r["address"].value)

    def test_date_formats(self):
        self.assertEqual(ex.extract_date("5 Dis 2026").value, "2026-12-05")
        self.assertEqual(ex.extract_date("05-12-26").value, "2026-12-05")
        self.assertEqual(ex.extract_date("12 March 2025").value, "2025-03-12")

    def test_invalid_date(self):
        self.assertEqual(ex.extract_date("31/02/2026").status, "not found")

    def test_garbage_and_empty(self):
        for t in ("", None, "@@## ~~ !!", "   \n  "):
            for name, r in ex.extract_all(t).items():
                self.assertEqual(r.status, "not found", name)

    def test_total_not_subtotal(self):
        self.assertEqual(ex.extract_total("Subtotal 9.00\nTotal 9.54").value, "9.54")
        self.assertEqual(ex.extract_total("Total 1,234.50").value, "1234.50")

    def test_ssm_formats(self):
        self.assertEqual(ex.extract_reg_no("No. SSM: 201901234567").value, "201901234567")
        self.assertEqual(ex.extract_reg_no("Co. Reg No 123456-X").value, "123456-X")
        self.assertEqual(ex.extract_reg_no("WHOLLY OWNED BY NORTHWIND NETWORK SDN BHD (123456-A)").value, "123456-A")
        self.assertEqual(ex.extract_reg_no("ABC SON BHD (123456-A)").value, "123456-A")
        self.assertEqual(ex.extract_reg_no("SHOP SDN BHD\n(201501006840)\nTIN: C23876686010").value, "201501006840")
        self.assertIn("LOT 5", ex.extract_address("SHOP\nTIN: C238 / MSIC: 47411\nLOT 5, BLOK 22").value)


class TestVendorByod(unittest.TestCase):
    def test_pc_image(self):
        txt = "ACME TRADING - (123456-A)\n(WHOLLY OWNED BY NORTHWIND NETWORK SDN BHD (123456-A))\nLOT 3.77, BLOCK C"
        self.assertEqual(ex.extract_vendor(txt).value, "ACME TRADING")
        self.assertEqual(ex.extract_parent_company(txt).value, "NORTHWIND NETWORK SDN BHD")

    def test_ocr_noise_and_son(self):
        txt = "\u2018 ACME TRADING - (123456-A)\n_. ae oe a (WHOLLY OWNED BY NORTHWIND NETWORK SON BHD (123456-A))"
        self.assertEqual(ex.extract_vendor(txt).value, "ACME TRADING")
        self.assertEqual(ex.extract_parent_company(txt).value, "NORTHWIND NETWORK SDN BHD")

    def test_wholly_alone_is_not_vendor(self):
        self.assertEqual(ex.extract_vendor("(WHOLLY OWNED BY ABC SDN BHD)").status, "not found")


class TestValidators(unittest.TestCase):
    def test_complete_100(self):
        rep = va.build_report(FULL, ex.extract_all(FULL), today=date(2026, 12, 6))
        self.assertEqual(rep["completeness_pct"], 100.0)
        self.assertTrue(rep["checks"]["date_valid"])
        self.assertTrue(rep["checks"]["item_sum_matches_total"])

    def test_partial(self):
        txt = "KEDAI AMIR ENTERPRISE\n05/12/2026\nJUMLAH 9.54"
        rep = va.build_report(txt, ex.extract_all(txt), today=date(2026, 12, 6))
        self.assertEqual(rep["completeness_pct"], 60.0)

    def test_zero(self):
        rep = va.build_report("", ex.extract_all(""))
        self.assertEqual(rep["completeness_pct"], 0.0)
        self.assertIsNone(rep["checks"]["date_valid"])

    def test_future_date(self):
        r = ex.extract_all("05/12/2030")
        self.assertFalse(va.check_date(r, today=date(2026, 12, 6)))

    def test_low_confidence(self):
        r = ex.extract_all("Mart Ali\n")
        va.apply_threshold(r, 0.99)
        self.assertEqual(r["vendor"].status, "low-confidence")
        self.assertEqual(va.completeness(r), 0.0)

    def test_item_sum_mismatch(self):
        txt = "A 3.00\nB 4.00\nJUMLAH 20.00"
        self.assertFalse(va.check_item_sum(txt, ex.extract_all(txt)))


class TestDetect(unittest.TestCase):
    def test_returns_what_is_found_no_mandatory(self):
        from ocula_idp.core.detect import detect
        r = detect("ACME TRADING - (123456-A)\n(WHOLLY OWNED BY NORTHWIND NETWORK SDN BHD (123456-A))\n19/05/2026\nJUMLAH 2,599.00")
        self.assertEqual(r["detected"]["vendor"]["value"], "ACME TRADING")
        self.assertEqual(r["detected"]["total"]["value"], "2599.00")
        self.assertTrue(0 <= r["detected"]["vendor"]["confidence_pct"] <= 100)
        self.assertIn("Tax (SST)", r["not_detected"])
        self.assertNotIn("completeness_pct", r)

    def test_empty_text(self):
        from ocula_idp.core.detect import detect
        r = detect("")
        self.assertEqual(r["detected_count"], 0)
        self.assertTrue(r["remarks"])

    def test_remarks_for_bad_checks(self):
        from ocula_idp.core.detect import detect
        r = detect("SHOP SDN BHD\n05/12/2099\nA 3.00\nB 4.00\nJUMLAH 20.00", today=date(2026, 12, 6))
        self.assertTrue(any("in the future" in x for x in r["remarks"]))
        self.assertTrue(any("do not add up" in x for x in r["remarks"]))


class TestOcrModule(unittest.TestCase):
    def test_unsupported_type(self):
        from ocula_idp.core import ocr
        with self.assertRaises(ocr.OcrError):
            ocr.file_to_images("x.docx", "/tmp")

    def test_page_kind(self):
        from ocula_idp.core import ocr
        from ocula_idp.core.detect import detect
        self.assertEqual(ocr.page_kind(detect("SHOP SDN BHD\n05/12/2026\nJUMLAH 9.50")), "receipt/invoice")
        self.assertNotEqual(ocr.page_kind(detect("DATA PENGGUNA NAMA PENUH")), "receipt/invoice")


SHOPS = [
    {"name": "ACME TRADING", "company_no": "123456-A", "parent_company": "NORTHWIND NETWORK SDN BHD", "aliases": "ACME TRD"},
    {"name": "PUSAT MULTIMEDIA CORNER SDN BHD", "company_no": "201501006840", "aliases": ""},
]


class TestShops(unittest.TestCase):
    def test_match_by_company_no(self):
        from ocula_idp.core.shops import match_shop
        r = match_shop(SHOPS, "totally different", "123456 - a")
        self.assertEqual((r["status"], r["shop"], r["match_pct"]), ("matched", "ACME TRADING", 100))

    def test_match_by_name_alias(self):
        from ocula_idp.core.shops import match_shop
        r = match_shop(SHOPS, "Acme Trd")
        self.assertEqual((r["status"], r["shop"]), ("matched", "ACME TRADING"))

    def test_new_and_unknown(self):
        from ocula_idp.core.shops import match_shop
        self.assertEqual(match_shop(SHOPS, "KEDAI RUNCIT AMIR", "999999-X")["status"], "new")
        self.assertEqual(match_shop(SHOPS)["status"], "unknown")
        self.assertEqual(match_shop([], "ABC")["status"], "new")


class _R:
    def __init__(self, code, data):
        self.status_code, self._d = code, data

    def json(self):
        return self._d


class TestAi(unittest.TestCase):
    def test_prompt_truncates_and_has_fields(self):
        from ocula_idp.core.ai import build_prompt
        p = build_prompt({"vendor": {"nilai": "X"}}, "a" * 100, style="check", max_chars=10)
        self.assertIn("Check for mistakes", p)
        self.assertNotIn("a" * 11, p)

    def test_anthropic_and_openai_shapes(self):
        from ocula_idp.core.ai import call_ai
        seen = {}

        def post_a(url, **kw):
            seen["a"] = (url, kw["headers"]["x-api-key"])
            return _R(200, {"content": [{"type": "text", "text": "jawapan A"}]})

        def post_o(url, **kw):
            seen["o"] = (url, kw["headers"].get("authorization"))
            return _R(200, {"choices": [{"message": {"content": "jawapan O"}}]})

        self.assertEqual(call_ai("Anthropic", "m", "k", "p", post=post_a), "jawapan A")
        self.assertTrue(seen["a"][0].endswith("/v1/messages"))
        self.assertEqual(call_ai("OpenAI-compatible", "m", "k", "p", base_url="http://localhost:11434/v1", post=post_o), "jawapan O")
        self.assertEqual(seen["o"], ("http://localhost:11434/v1/chat/completions", "Bearer k"))

    def test_image_payload_shapes(self):
        from ocula_idp.core.ai import call_ai
        seen = {}

        def post_a(url, **kw):
            seen["a"] = kw["json"]
            return _R(200, {"content": [{"type": "text", "text": "{}"}]})

        def post_o(url, **kw):
            seen["o"] = kw["json"]
            return _R(200, {"choices": [{"message": {"content": "{}"}}]})

        img = [("image/jpeg", "QUJD")]
        call_ai("Anthropic", "m", "k", "p", post=post_a, images=img, max_tokens=2500)
        call_ai("OpenAI-compatible", "m", "k", "p", post=post_o, images=img, max_tokens=2500)
        ca = seen["a"]["messages"][0]["content"]
        self.assertEqual((ca[0]["type"], ca[0]["source"]["data"], ca[1]["type"]), ("image", "QUJD", "text"))
        co = seen["o"]["messages"][0]["content"]
        self.assertEqual(co[1]["image_url"]["url"], "data:image/jpeg;base64,QUJD")
        self.assertEqual((seen["a"]["max_tokens"], seen["o"]["max_tokens"]), (2500, 2500))
        call_ai("OpenAI-compatible", "m", "k", "plain", post=post_o)  # text only stays a plain string
        self.assertEqual(seen["o"]["messages"][0]["content"], "plain")

    def test_ai_values_not_in_text_are_unverified(self):
        from ocula_idp.core.ai import compare_fields, build_scan_prompt
        # page 1 of 2: items only, no totals/payment printed (CASHSALE is only a title)
        text = "ACME TRADING\nCASHSALE\nNO : INV-1\nDATE : 04/05/2026 - 20:42\n1 BAG 1 2,500.00 2,500.00\n"
        ai = {"vendor": "ACME TRADING", "date": "2026-05-04", "time": "20:42", "total": 2500.0, "subtotal": 2500,
              "payment_method": "Cash", "currency": "MYR", "change": 0.0, "amount_paid": 2500}
        rows = {r["field"]: r for r in compare_fields({"vendor": {"value": "ACME TRADING"}}, ai, ocr_text=text)}
        self.assertEqual(rows["vendor"]["status"], "same")
        self.assertEqual(rows["date"]["status"], "AI only")        # printed in the text, OCR rules missed it
        self.assertEqual(rows["time"]["status"], "AI only")
        self.assertEqual(rows["total"]["ai"], "2500.00")           # formatted to 2 decimals
        # 2,500.00 is in the text, but only as an item amount: there is no total line, so it must not count as proof
        for k in ("total", "subtotal", "amount_paid", "payment_method", "currency", "change"):
            self.assertEqual(rows[k]["status"], "AI unverified", k)
        real = "TOTAL RM 2,599.00\nDISCOUNT RM 0.00\nChange RM: 0.00\nCard RM: 2599,00 Paying"
        r2 = {r["field"]: r["status"] for r in compare_fields({}, {"total": 2599, "discount": 0, "change": 0, "amount_paid": 2599, "currency": "MYR"}, ocr_text=real)}
        self.assertEqual(set(r2.values()), {"AI only"})            # all printed with their labels
        p = build_scan_prompt("x")
        self.assertIn("Never calculate", p)
        self.assertIn("NOT a payment method", p)

    def test_scan_parse_and_compare(self):
        from ocula_idp.core.ai import AiError, clean_ai_items, compare_fields, parse_scan_json
        ai = parse_scan_json('```json\n{"vendor": "A.C.M.E. TRADING", "total": "2,500.00", "date": "2026-05-04", '
                             '"phone": null, "tax": 6, "items": [{"name": "Bag", "qty": 1}, {"qty": 2}]}\n```')
        ocr = {"vendor": {"value": "ACME TRADING"}, "total": {"value": "2600.00"}, "date": {"value": "2026-05-04"},
               "phone": {"value": "088-000111"}}
        rows = {r["field"]: r["status"] for r in compare_fields(ocr, ai)}
        self.assertEqual(rows["total"], "different")      # AI sees 2,500.00, OCR read 2600.00
        self.assertEqual(rows["date"], "same")
        self.assertEqual(rows["vendor"], "same")           # punctuation ignored
        self.assertEqual(rows["phone"], "OCR only")
        self.assertEqual(rows["tax"], "AI only")
        self.assertEqual(clean_ai_items(ai["items"]), [{"no": "", "code": "", "name": "Bag", "qty": "1", "unit_price": "", "amount": ""}])
        with self.assertRaises(AiError):
            parse_scan_json("sorry, I cannot read this")

    def test_errors(self):
        from ocula_idp.core.ai import AiError, call_ai
        with self.assertRaises(AiError):
            call_ai("Anthropic", "", "k", "p")
        with self.assertRaises(AiError):
            call_ai("X", "m", "k", "p")
        with self.assertRaises(AiError):
            call_ai("Anthropic", "m", "k", "p", post=lambda u, **kw: _R(401, {"error": {"message": "bad key"}}))
        def boom(u, **kw):
            raise ConnectionError("x")
        with self.assertRaises(AiError):
            call_ai("Anthropic", "m", "k", "p", post=boom)


class TestPageKindAndPhone(unittest.TestCase):
    def test_notice_with_only_date_is_not_receipt(self):
        from ocula_idp.core import ocr
        from ocula_idp.core.detect import detect
        notice = "JABATAN BENDAHARI\nUniversiti Malaysia Sabah\nTarikh hebahan : 14 Mei 2026\nSijil Pematuhan Cukai"
        self.assertNotEqual(ocr.page_kind(detect(notice)), "receipt/invoice")

    def test_date_plus_company_no_is_receipt(self):
        from ocula_idp.core import ocr
        from ocula_idp.core.detect import detect
        self.assertEqual(ocr.page_kind(detect("SHOP SDN BHD (123456-A)\n05/12/2026")), "receipt/invoice")

    def test_phone_ocr_slip_has_lower_confidence(self):
        a = ex.extract_phone("Tel: +60-88-000111")
        b = ex.extract_phone("Tet +60-68-000111")
        self.assertEqual(a.confidence, 0.8)
        self.assertEqual(b.status, "found")
        self.assertLess(b.confidence, a.confidence)


GENERAL = """KEDAI RUNCIT AMIR SDN BHD
Invoice No: INV-2026-00123
Date: 05/12/2026 14:32:10
Customer: Ahmad Bin Ali
2 x Teh tarik 7.00
Nasi lemak 5.50
Subtotal 12.50
Discount 1.00
Service Charge 1.15
SST 6% 0.69
Rounding 0.01
Total RM 13.35
Visa Card 13.35
Cash 20.00
Change 6.65
"""


class TestGeneralFields(unittest.TestCase):
    def setUp(self):
        self.r = ex.extract_all(GENERAL)

    def test_values(self):
        v = {k: x.value for k, x in self.r.items()}
        self.assertEqual(v["receipt_no"], "INV-2026-00123")
        self.assertEqual(v["time"], "14:32:10")
        self.assertEqual(v["customer"], "Ahmad Bin Ali")
        self.assertEqual(v["subtotal"], "12.50")
        self.assertEqual(v["discount"], "1.00")
        self.assertEqual(v["service_charge"], "1.15")
        self.assertEqual(v["rounding"], "0.01")
        self.assertEqual(v["change"], "6.65")
        self.assertEqual(v["currency"], "MYR")
        self.assertEqual(v["payment_method"], "Card")

    def test_items_and_totals(self):
        items = ex.extract_item_lines(GENERAL)
        self.assertEqual([i["name"] for i in items], ["Teh tarik", "Nasi lemak"])
        self.assertEqual(items[0]["qty"], "2")
        self.assertEqual(ex.extract_total(GENERAL).value, "13.35")

    def test_table_rows_with_code_qty_and_wrapped_lines(self):
        txt = ("NO ITEM CODE DESCRIPTION QTY U.PRICE DIS. AMOUNT\n"
               "1 XY1001AB HP XY1001AB RYZEN5 16GB/512GB 1 2,500.00 2,500.00\n"
               "AMD Radeon graphics SN#ABC123\n"
               "2 HPBP HP PRELUDE 15.6 BACKPACK SN# 1 0.00 0.00\n"
               "3 SHPBAG BIG SHOPPING BAG 2 1.00 2.00\n"
               "TOTAL RM 2,502.00\n")
        items = ex.extract_item_lines(txt)
        self.assertEqual(len(items), 3)
        self.assertEqual((items[0]["code"], items[0]["qty"], items[0]["unit_price"], items[0]["amount"]),
                         ("XY1001AB", "1", "2500.00", "2500.00"))
        self.assertIn("Radeon", items[0]["detail"])
        self.assertEqual((items[2]["qty"], items[2]["amount"]), ("2", "2.00"))

    def test_purchase_receipt_rows_comma_decimals_and_multiword_code(self):
        txt = ("NO ITEM CODE DESCRIPTION QTY U.PRICE DIS. AMOUNT\n"
               "1 XY1002AB HP XY1002AB (Ryzen5-7530U(Copilot)/16GB/512GB PCle/ 1 2,500.00 2,500.00\n"
               "AMD Radeon graphics/OPI24+1Y M365/White/2YR/BP) SN#:SN0001A\n"
               "2 HP PRELUDE BP HP PRELUDE 15.6\" BACKPACK SN#: 1 0,00 0,00\n"
               "3 SHP08-GL ACME TRD BIG SHOPPING BAG SN#: 1 0.00 0.00\n"
               "4 E410 (FOC) CANON E410 INKJET - PRINT, SCAN & COPY (FOC FOR 1 0.00 0.00\n"
               "PURCHASE NOTEBOOK) SN#:SN0002B\n")
        it = ex.extract_item_lines(txt)
        self.assertEqual([i["no"] for i in it], ["1", "2", "3", "4"])
        self.assertEqual([i["code"] for i in it], ["XY1002AB", "HP PRELUDE BP", "SHP08-GL", "E410 (FOC)"])
        self.assertEqual([i["qty"] for i in it], ["1", "1", "1", "1"])
        self.assertTrue(it[1]["name"].startswith("HP PRELUDE 15.6"))
        self.assertIn("PURCHASE NOTEBOOK", it[3]["detail"])

    def test_cashsale_layout_invoice_no_customer_and_card_amount(self):
        txt = ("ACME TRADING - (123456-A)\nTel: +60-88-000111 Fax: +60-88-000222\nNAMA CONTOH BINTI ABU\n"
               "013-5550123 CASHSALE\nNO : ABC-PC-1000001/2000001\nDATE : 03/05/2026 - 17:28\nA/C NO. : 500\n"
               "TOTAL RM 2,599.00\nCard RM: 2599,00Paying RM: Merchant Type: MAYBANK QR DISCOUNT RM 0.00\nChange RM: 0.00\n")
        r = ex.extract_all(txt)
        self.assertEqual(r["receipt_no"].value, "ABC-PC-1000001/2000001")
        self.assertEqual(r["customer"].value, "NAMA CONTOH BINTI ABU")
        self.assertEqual(r["customer_phone"].value, "013-5550123")
        self.assertEqual(r["amount_paid"].value, "2599.00")   # not the DISCOUNT 0.00 further along the line
        self.assertEqual(r["payment_method"].value, "E-wallet")
        self.assertEqual(r["change"].value, "0.00")
        self.assertEqual(r["discount"].value, "0.00")

    def test_invoice_no_when_ocr_merges_tel_line(self):
        self.assertEqual(ex.extract_receipt_no("Tel: - NO : ABC-PCI-1000002/2000002").value, "ABC-PCI-1000002/2000002")
        self.assertEqual(ex.extract_receipt_no("Tel: 088-123456 Fax: 088-234567").status, "not found")

    def test_customer_on_cashsale_line_and_false_invoice_no(self):
        self.assertEqual(ex.extract_customer("ALEX TAN CASHSALE\nNO : 12-34").value, "ALEX TAN")
        self.assertEqual(ex.extract_receipt_no("NO ITEM CODE DESCRIPTION\nA/C NO. : 500123456").status, "not found")
        self.assertEqual(ex.extract_receipt_no("No. 12, Jalan Bunga").status, "not found")

    def test_ai_prompt_has_today(self):
        from ocula_idp.core.ai import build_prompt
        self.assertIn("2026-12-07", build_prompt({}, "x", today=date(2026, 12, 7)))

    def test_service_invoice_lines_with_unit_and_rm(self):
        txt = ("BIL PERKARA KUANTITI JUMLAH (RM)\n"
               "1. KAMBING GOLEK 1EKOR RM1,700.00\n"
               "2. AYAM GOLEK 20 EKOR RM 500.00\n"
               "JUMLAH KESELURUHAN RM2,200.00\n")
        items = ex.extract_item_lines(txt)
        self.assertEqual([(i["name"], i["qty"], i["amount"]) for i in items],
                         [("KAMBING GOLEK", "1", "1700.00"), ("AYAM GOLEK", "20", "500.00")])

    def test_qr_notice_is_not_a_payment_method(self):
        self.assertEqual(ex.extract_payment_method("Imbas kod QR berikut untuk rujukan").status, "not found")

    def test_date_is_not_receipt_no_and_no_false_customer(self):
        self.assertEqual(ex.extract_receipt_no("Invoice Date: 05/12/2026").status, "not found")
        self.assertEqual(ex.extract_customer("Name of shop\nTotal 5.00").status, "not found")

    def test_detect_exposes_items(self):
        from ocula_idp.core.detect import detect
        d = detect(GENERAL, today=date(2026, 12, 6))
        self.assertEqual(len(d["items"]), 2)
        self.assertIn("Items", [x["label"] for x in d["detected"].values()])


class TestNoFrappe(unittest.TestCase):
    def test_core_does_not_import_frappe(self):
        core = pathlib.Path(__file__).parent.parent / "ocula_idp" / "core"
        for f in core.glob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                for n in names:
                    self.assertFalse(n.split(".")[0] == "frappe", f"{f.name} imports frappe")


if __name__ == "__main__":
    unittest.main()


class TestSampleDrivenFixes(unittest.TestCase):
    def test_tax_summary_table_does_not_replace_total(self):
        from ocula_idp.core.extractors import extract_total
        text = "SHOP SDN BHD\nTOTAL 55.10\nCASH 60.00\nGST Summary Amount Tax\nTOTAL: 52.00 3.12\n"
        self.assertEqual(extract_total(text).value, "55.10")

    def test_total_excluding_gst_with_bracket_is_not_the_total(self):
        from ocula_idp.core.extractors import extract_total
        self.assertIsNone(extract_total("SHOP\nTotal (Excluding GST): 1.25\n").value)

    def test_total_from_cash_minus_change(self):
        from ocula_idp.core.extractors import extract_total
        r = extract_total("SHOP\nSUBTOTAL: 28.60\nCASH 100.00\nCASH CHANGE 71.40\n")
        self.assertEqual(r.value, "28.60")

    def test_address_line_is_never_the_shop(self):
        from ocula_idp.core.extractors import extract_vendor
        r = extract_vendor("NO. 53, JALAN BESAR, 45600 BATANG BERJUNTAI\nSELANGOR DARUL EHSAN\nTEL: 03-3271 9872\n")
        self.assertIsNone(r.value)

    def test_company_line_beats_noise_first_line(self):
        from ocula_idp.core.extractors import extract_vendor
        r = extract_vendor("HO No =\nAEON CO. (M) BHD (126928-H)\nJALAN JEJAKA, TAMAN MALURI\n")
        self.assertIn("AEON CO", r.value)


class TestCrossCheck(unittest.TestCase):
    def test_total_fixed_when_two_amounts_agree(self):
        from ocula_idp.core.detect import detect
        text = "SHOP SDN BHD\nSUBTOTAL 54.50\nTOTAL 64.50\nCASH 100.00\nCHANGE 45.50\n"
        r = detect(text)
        self.assertEqual(r["detected"]["total"]["value"], "54.50")

    def test_lone_mismatch_is_flagged_not_changed(self):
        from ocula_idp.core.detect import detect
        r = detect("SHOP SDN BHD\nSUBTOTAL 10.00\nTOTAL 12.00\nCASH 20.00\nCHANGE 5.00\n")
        self.assertIn("total does not match the other amounts", r["doubtful"])

    def test_missing_total_is_doubtful(self):
        from ocula_idp.core.detect import detect
        self.assertIn("no total found", detect("SHOP SDN BHD\nhello\n")["doubtful"])
