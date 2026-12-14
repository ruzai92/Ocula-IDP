# Ocula IDP (Intelligent Document Processing)

Ocula IDP reads documents (receipts, invoices, lists and statements, spreadsheets) and returns the fields it found,
each with a confidence percentage. It uses Tesseract OCR, an optional second OCR engine and plain rules; AI is optional and
off by default. The confidence is an estimate, **not** real accuracy (see "Measure real accuracy"). Ocula IDP is an
extractor only: other modules decide what to detect and where the result goes. No field is mandatory: only what was found
is returned.

**Poster:** open [`docs/poster.html`](docs/poster.html) in any browser (interactive, no internet needed). It shows the
screen as four glass cards (file card, options, output, attachment) and you can click through a demo with made-up data.

![Ocula IDP poster](docs/poster-preview.png)

At a glance:

| | |
|---|---|
| Input | PDF (text layer or scan), JPG, PNG, XLSX, XLSM, XLS, CSV. Not HEIC (send JPG) |
| Output | 21 fields with %, items, list/statement tables with sum checks, remarks, JSON/CSV |
| Engines | PDF text layer, Tesseract, optional RapidOCR (second look), optional AI image scan, or AI directly (no OCR) |
| Access | Desk page `/app/ocula-idp-extract` (System Manager), API `ocula_idp.api.*`, MCP server, command line |
| Measured | 79.0% of labelled fields correct on 50 public receipts with both engines (68.5% Tesseract alone) |
| Not yet | Letters / surat rasmi / invitations (planned, need their own field sets and real examples) |

## Names

Product name: **Ocula IDP**. Technical name everywhere: `ocula_idp` (app folder, Python package, module "Ocula IDP",
API `ocula_idp.api.*`, doctypes "Ocula IDP Settings" and "Ocula IDP AI Usage", Desk page `/app/ocula-idp-extract`,
MCP tools `ocula_idp_*`, env vars `OCULA_IDP_*`). It was called `ocula` in earlier drafts: nothing outside this app should use that name now.

Install: `bench get-app <repo-or-path>/ocula_idp`, then `bench --site <site> install-app ocula_idp` and `bench --site <site> migrate`.
Install the system packages listed under "Requirements and tests" first.

## The screen

`/app/ocula-idp-extract` has a step strip on top (Upload, Read, Fields and %, Check) and four parts:

1. **File card:** choose a PDF, image, Excel or CSV file.
2. **Options:** language, scan quality, page reading mode, max pages, auto-rotate. Two buttons: **Extract** (OCR and rules) and, when the AI image scan is set up, **Scan with AI (no OCR)**.
3. **Output:** one card per field with a confidence bar, plus items or tables, "Not detected", "Doubtful" and remarks. Click a field to see the line it was read from.
4. **Attachment:** the uploaded page (image or PDF) shown beside the fields. Spreadsheets have no preview.

## What it detects

Shop, company no., parent company, address, phone, invoice/receipt no., date, time, customer (only when
printed with a label), currency, items (no., code, description, qty, unit price, amount), subtotal, discount,
service charge, tax, rounding, total, payment method, amount paid, change.
Items are a draft: OCR can split columns badly, so check them.

**Custom fields (no AI).** In Ocula IDP Settings > Custom fields, list extra fields to look for, one per line:
`Label | type | pattern`. Types: `text` (default), `amount`, `date`, `phone`, `number`, `regex` (pattern needed; the first
group is the value). Ocula finds the label and reads the value after it, or on the next line (lower confidence).
Examples: `PO No.`, `Delivery date | date`, `Claim amount | amount`, `Ref | regex | Ref[:\s]+([A-Z0-9-]+)`. Results come
back in `detected` under `custom_<label>` with `"custom": true`, and a field that is not found is listed in
`not_detected`. Lines that are not valid are skipped and the settings form says which. Up to 30 fields.

**Spreadsheets** (`.xlsx`, `.xlsm`, `.xls`, `.csv`) need no OCR: each visible sheet is read as exact cell text and
goes through the same detector (a sheet is returned as a "page", with `sheet_name`). Put label and value in
neighbouring cells (`Invoice No | INV-1`) and item tables with a header row. Dates and 2-decimal amounts are
kept as formatted. Limits: 15 MB, 2000 rows, 30 columns, the "Max pages per file" setting caps the sheets. The AI
image scan is not offered for spreadsheets (there is no image).

**Lists and statements (title + table).** When a page is a title followed by rows that each have a date and an
amount, Ocula returns a `table` instead of a single receipt: `title`, `rows` (no., item, date as `YYYY-MM-DD`,
receipt no., amount, `group`), `total` and a sum check (`sum_of_rows`, `sum_matches_total`). Two layouts are read:
numbered rows under a header (NO / ITEM / TARIKH / NO RESIT / JUMLAH) and grouped rows without numbers, where an
UPPERCASE heading plus an English subtitle starts a group and a `JUMLAH (A)` line is that group's subtotal
(`groups[]` with its own sum check). A mismatch becomes a remark ("a row may be missing or misread"). For such
pages the single shop, date, receipt no. and items are left out on purpose. The result is a draft: check it.

**iPhone photos.** HEIC/HEIF is not read (Apple's default photo format; it needs an extra library and most phones/browsers convert to JPG on upload). Send the photo as JPG.

**Second OCR engine (optional).** Set `Python of the RapidOCR environment` in Ocula IDP Settings to the full path of the python
of a separate virtualenv that has `rapidocr-onnxruntime` installed (kept outside the bench env because it needs numpy 2,
onnxruntime and opencv-headless). Tesseract still reads first. Only when a field is missing or the result is doubtful is the
picture read a second time by RapidOCR, which fills the missing fields and, for shop, date and total, replaces the Tesseract
value only when its own confidence is higher. Those fields are marked and listed in the remarks. Measured on 50 public
receipts: 68.5% with Tesseract alone, 79.0% with both (about 7-9 s more per receipt that needs the second reading).
Command line: `--rapid-python /path/to/venv/bin/python`.

**Doubtful results.** Each page has a `doubtful` list (no total, a total that the other amounts do not support, no shop).
The page shows it as a "Doubtful:" line. The amount cross-checks (cash minus change, subtotal plus tax) fix a total only
when two independent amounts agree against it. In Ocula IDP Settings, "Run the image scan by itself on doubtful results" (off by
default, needs the image consent) lets the page start the AI image scan for such pages; each scan costs tokens.

**Small images.** Pictures narrower than 1100 px are enlarged and cleaned automatically before OCR (a remark says
so), because low-resolution digits are easily misread (for example `63.00` as `68.00`).

If a PDF has its own text (exported from software, not a scan), Ocula uses that text instead of OCR: exact and
fast. Each page reports `text_source` (`OCR` or `pdf text layer`). Scans and photos are read with OCR, with
optional auto-rotate for sideways photos.

## Integration (API)

Other modules integrate through the API. They do not read Ocula internals. Authenticate as a Frappe user
(session, or `Authorization: token <api_key>:<api_secret>`).

`POST /api/method/ocula_idp.api.extract_file`

| Parameter | Meaning |
|---|---|
| `file_url` | URL of a File already uploaded in Frappe (required). A caller with an API role but no write access to Ocula IDP Settings uploads with `POST /api/method/ocula_idp.api.upload_file` (multipart field `file`; allowed types only, max 20 MB; it returns `file_url`) |
| `lang` | OCR languages, e.g. `msa+eng` (default from Ocula IDP Settings) |
| `dpi`, `psm`, `preprocess` | optional OCR options (defaults from Ocula IDP Settings) |
| `max_pages` | read at most N PDF pages. The setting "Max pages per file" is the ceiling (default 5, max 20); the caller can only ask for fewer |
| `auto_rotate` | `Images only` (default), `All pages` or `Off` |
| `include_text` | `1` to return raw OCR text per page |
| `progress_id` | optional id the caller makes up; poll `ocula_idp.api.get_progress` with it, stop with `ocula_idp.api.cancel_extract` |
| `watchlist` | optional JSON list `[{"name": "...", "company_no": "...", "aliases": "..."}]`. Ocula keeps no list of its own. The caller supplies it, e.g. BYOD supplies the companies an admin wants to count |

Returns `result_id`, `pages[]` and, when a PDF was cut by the page limit, `warning`. Each page has `page_kind`,
`text_source`, `detected` (each field has `label`, `value`, `confidence_pct`, `status`, and `source`, the text line it came from), `items` (list), `not_detected`,
`remarks`, `table` (title + table pages, otherwise null), and `shop_match` when a `watchlist` was given. The caller picks the fields it needs, e.g. Expense Claim
may only use `total`, `date` and `vendor`.

Other whitelisted methods (same access rules):

| Method | Use |
|---|---|
| `ocula_idp.api.get_progress(progress_id)` | `{percent, message, state}` while a long extraction runs |
| `ocula_idp.api.cancel_extract(progress_id)` | stops it at the next checkpoint (not in the middle of one page) |
| `ocula_idp.api.explain(result_id, page, style)` | AI explanation, `style` is `brief`, `detailed` or `check`. Sends OCR text and fields only |
| `ocula_idp.api.ai_scan_direct(file_url, max_pages)` | AI reads the page **image** with no OCR first (max 3 pages, not for spreadsheets). Fields have no % and are marked `status: "ai"` (`confidence_pct` is null). Needs the image consent; costs about 37,000 tokens in per page; usage is logged |
| `ocula_idp.api.ai_scan(result_id, page)` | AI reads the page **image** and the result is compared with OCR field by field (`same`, `different`, `AI only`, `OCR only`). Needs the separate image consent |

Access: System Manager always; other roles via Ocula IDP Settings > "Roles allowed to call the API".

## AI (optional, off by default)

Set in `/app/ocula-idp-settings`: provider (`Anthropic` or `OpenAI-compatible`, which also covers OpenAI, DeepSeek and
local models such as Ollama through a Base URL), model name, API key, consents and extra instructions.

- **Explain** sends OCR text and detected fields. Needs the text consent.
- **Scan with AI (no OCR)** is a second button next to Extract (shown only when the AI image scan is set up). It skips OCR: the page image (max 3 pages) goes straight to the model, and each field is marked "AI-read, check" because there is no % to show. It asks first, since a picture is about 37,000 tokens in. API: `ocula_idp.api.ai_scan_direct`. Not available for spreadsheets.
- The result screen shows the uploaded page beside the fields. Click a field to see the line it was read from.
- **Scan image with AI** also sends the whole page image (resized to at most 1600 px), which may show names, IC or
  phone numbers. It needs its own consent box and a model that supports images. The OCR result is never replaced:
  the AI reading is shown next to it. AI can also misread, so check values that matter.
- Tokens are used only when someone clicks one of these buttons.
- **Token usage and cost.** Every AI click is logged in the list `Ocula IDP AI Usage` (user, action, model, tokens in/out,
  estimated cost) and the page shows the same figures under the answer. `ocula_idp.api.ai_usage_summary(days)` gives totals.
  The cost needs the two price fields in Ocula IDP Settings (price per 1M input / output tokens, copied from your provider's
  price list; nothing is hard-coded). Without prices only tokens are shown. It is an estimate, not the provider's bill.
  Measured once on `dev` with gpt-4o-mini: an explain click used about 320 tokens in; a scan of one 1400x700 test image
  used about 37,000 tokens in (images cost many tokens, so scan is much more expensive than explain).

## MCP server (tools for AI agents)

`python -m ocula_idp.mcp_server` runs an MCP server on stdio with three tools: `ocula_idp_extract_file` (local `path` or
`file_url`), `ocula_idp_ai_scan` and `ocula_idp_ai_explain`. It calls the API above on your site, so roles, settings and consents
still apply. Set `OCULA_IDP_URL`, `OCULA_IDP_API_KEY` and `OCULA_IDP_API_SECRET` (a Frappe user's API key and secret) in the MCP
client's environment. Example client entry:

```json
{"command": "python", "args": ["-m", "ocula_idp.mcp_server"], "env": {"OCULA_IDP_URL": "http://localhost:8001", "OCULA_IDP_API_KEY": "...", "OCULA_IDP_API_SECRET": "..."}}
```

Run it from `apps/ocula_idp` with the bench environment, or give `command` the bench env's python. Uploaded files are
attached to Ocula IDP Settings, so the hourly clean-up deletes them after "Keep uploaded files (hours)".

## Command line and batch (no site needed)

```
cd apps/ocula_idp
python -m ocula_idp.cli FILE_OR_FOLDER [...] --csv out.csv --json out.json [--lang msa+eng] [--dpi 300] [--max-pages 5] [--rotate images] [--rapid-python PATH] [-r]
```

Reads every pdf/jpg/png/spreadsheet, prints what was found, and writes one CSV row per detected value and item row.

## Measure real accuracy

The % on a result is only an estimate. To measure real accuracy, write the correct answers in a `labels.json`
(only the fields you list are scored; field names are the result keys such as `vendor`, `date`, `total`, `reg_no`):

```json
{
  "Sample.pdf": {"vendor": "ACME TRADING", "date": "2026-05-04", "total": "2599.00",
               "items": [{"name": "HP XY1002AB", "qty": "1", "amount": "2500.00"}]},
  "two_pages.pdf": {"pages": {"1": {"vendor": "..."}, "2": {"total": "..."}}}
}
```

```
python -m ocula_idp.cli ocula_idp/sample/invoices --labels labels.json
```

Each labelled field is `correct`, `wrong` (detected but different) or `missed` (not detected), followed by a summary
with the accuracy %. Keep `labels.json` out of git if it holds real data.

**Measured accuracy (public SROIE receipts, local test only, not shipped).** Labelled fields are shop, date, total and
address, 200 in all over 50 receipts:

| Setup | Correct |
|---|---|
| Tesseract alone | 68.5% (137 of 200) |
| + RapidOCR fills fields Tesseract missed | 73.0% |
| + the higher-confidence reading wins for shop, date, total | **79.0%** (158 of 200) |

The first 20 receipts were used to tune the rules (78.8%); 30 were not (79.2%). Remaining errors are mostly logo shop names
and misread digits. The % shown on a result is an estimate; accuracy on your own receipts is unknown until you measure it
with `--labels`.

**Security note.** File content is never run as code (no eval/shell; macros are not executed) and uploads are limited by
type, signature, size and pixels. The files are still opened by system parsers (poppler, tesseract, Pillow, openpyxl,
xlrd). For production, keep those packages updated and consider an antivirus scan (for example ClamAV) and running OCR
as a low-privilege user; Ocula does not include an antivirus.

## Settings

`/app/ocula-idp-settings`: OCR defaults (language, DPI, reading mode, auto-rotate, max pages, how long uploads are kept),
AI, and API roles. The admin page is `/app/ocula-idp-extract`.

## Requirements and tests

System: `tesseract-ocr` (+ `tesseract-ocr-msa`, `tesseract-ocr-eng`), `poppler-utils` (`pdftoppm`, `pdftotext`).
No extra pip packages in the bench environment. Not supported: HEIC photos (send as JPG).
Optional second engine, in its own virtualenv (not the bench env):

```
python3 -m venv ~/ocr_venv && ~/ocr_venv/bin/pip install rapidocr-onnxruntime opencv-python-headless
```

then put `~/ocr_venv/bin/python` (full path) in Ocula IDP Settings. Tested with rapidocr-onnxruntime 1.4.4 and onnxruntime 1.23.2.
Without it Ocula IDP uses Tesseract only.
Run tests from the bench env: `cd apps/ocula_idp && python -m unittest` (99 tests at the last run).
Core logic is in `ocula_idp/core/` and must not import frappe. `ocula_idp/cli.py` and `ocula_idp/mcp_server.py` do not need a site either.

## License

MIT, Copyright (c) 2026 Ahmad Ruzaini. See `license.txt`.
