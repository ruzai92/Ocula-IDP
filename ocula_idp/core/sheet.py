"""Spreadsheets (xlsx, xlsm, xls, csv) -> plain text, one text per sheet. Plain Python, no frappe, no OCR.
Cell values are exact, so the same detector that reads OCR text can read them. Each row becomes one line and the
cells are separated by two spaces, e.g. 'Invoice No  INV-0001' or '1  PEN01  PEN BIRU  2  1.50  3.00'."""
import csv
import datetime
import os

SHEET_EXT = {".xlsx", ".xlsm", ".xls", ".csv"}
MAX_BYTES = 15 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLS = 30


MAX_UNPACKED = 100 * 1024 * 1024


class SheetError(Exception):
    pass


def _fmt(v, number_format=""):
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, datetime.datetime):
        return v.strftime("%d/%m/%Y") + (v.strftime(" %H:%M") if (v.hour or v.minute) else "")
    if isinstance(v, datetime.date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, datetime.time):
        return v.strftime("%H:%M")
    if isinstance(v, (int, float)):
        money = ".00" in (number_format or "")
        if isinstance(v, float) and (not v.is_integer() or money):
            return f"{v:.2f}"
        return str(int(v)) if float(v).is_integer() and not money else f"{v:.2f}"
    return " ".join(str(v).split())


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _format_rows(raw):
    """raw: rows of (value, number_format). A column holding any fractional amount is an amount column: whole numbers
    in it (120 typed as 120.00) are shown with two decimals too, or the table reader would skip that row."""
    ncols = max((len(r) for r in raw), default=0)
    money = set()
    for c in range(ncols):
        for r in raw:
            if c < len(r) and _is_num(r[c][0]) and (".00" in (r[c][1] or "") or float(r[c][0]) != int(float(r[c][0]))):
                money.add(c)
                break
    out = []
    for r in raw:
        out.append([f"{float(v):.2f}" if (i in money and _is_num(v)) else _fmt(v, nf) for i, (v, nf) in enumerate(r)])
    return out


def _rows_to_text(rows):
    lines = []
    for row in rows:
        cells = [c for c in row if c != ""]
        if cells:
            lines.append("  ".join(cells))
    return "\n".join(lines)


def read_sheets(path, max_sheets=5):
    """Return (sheets, total_sheets): sheets is a list of (sheet_name, text). Hidden/empty sheets are skipped."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in SHEET_EXT:
        raise SheetError(f"File type '{ext}' is not a supported spreadsheet.")
    if os.path.getsize(path) > MAX_BYTES:
        raise SheetError("The spreadsheet is larger than 15 MB.")
    out = []
    try:
        if ext == ".csv":
            with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
                sample = f.read(4096)
                f.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                except csv.Error:
                    dialect = csv.excel
                rows = []
                for i, r in enumerate(csv.reader(f, dialect)):
                    if i >= MAX_ROWS:
                        break
                    rows.append([" ".join(c.split()) for c in r[:MAX_COLS]])
            return [(os.path.basename(path), _rows_to_text(rows))], 1
        if ext == ".xls":
            import xlrd
            book = xlrd.open_workbook(path, on_demand=True)
            names = [n for n in book.sheet_names()]
            for name in names[:max_sheets]:
                sh = book.sheet_by_name(name)
                raw = []
                for r in range(min(sh.nrows, MAX_ROWS)):
                    cells = []
                    for c in range(min(sh.ncols, MAX_COLS)):
                        cell = sh.cell(r, c)
                        if cell.ctype == xlrd.XL_CELL_DATE:
                            v = xlrd.xldate_as_datetime(cell.value, book.datemode)
                        elif cell.ctype == xlrd.XL_CELL_NUMBER:
                            v = float(cell.value)
                        else:
                            v = cell.value
                        cells.append((v, ""))
                    raw.append(cells)
                out.append((name, _rows_to_text(_format_rows(raw))))
            return [s for s in out if s[1].strip()], len(names)
        import zipfile
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                # count the bytes really produced: the sizes written in the zip header can be forged
                total = 0
                for info in z.infolist():
                    with z.open(info) as member:
                        while True:
                            chunk = member.read(1024 * 1024)
                            if not chunk:
                                break
                            total += len(chunk)
                            if total > MAX_UNPACKED:
                                raise SheetError("The spreadsheet is too large when unpacked (over 100 MB).")
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        sheets = [ws for ws in wb.worksheets if getattr(ws, "sheet_state", "visible") == "visible"]
        for ws in sheets[:max_sheets]:
            raw = []
            for r_i, row in enumerate(ws.iter_rows(max_col=MAX_COLS)):
                if r_i >= MAX_ROWS:
                    break
                raw.append([(c.value, getattr(c, "number_format", "")) for c in row])
            out.append((ws.title, _rows_to_text(_format_rows(raw))))
        wb.close()
        return [s for s in out if s[1].strip()], len(sheets)
    except SheetError:
        raise
    except Exception as e:  # corrupt file, wrong format, password protected
        raise SheetError(f"Could not read the spreadsheet ({type(e).__name__}). It may be damaged or password protected.") from e
