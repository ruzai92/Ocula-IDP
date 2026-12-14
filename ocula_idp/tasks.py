"""Scheduled cleanup. Deletes only files uploaded through the Ocula Extract page."""
import frappe
from frappe.utils import add_to_date, cint, now_datetime

UPLOAD_DOCTYPE = "Ocula IDP Settings"


def keep_hours():
    """Hours to keep page uploads. Not set yet -> 24. An explicit 0 -> delete right after extraction."""
    row = frappe.db.sql(
        "select value from `tabSingles` where doctype=%s and field=%s", (UPLOAD_DOCTYPE, "keep_files_hours"))
    if not row or row[0][0] in (None, ""):
        return 24
    return max(cint(row[0][0]), 0)


def delete_old_uploads():
    hours = keep_hours()
    # never delete a file younger than 10 minutes: it may still be read (keep hours 0 = delete soon, not mid-extract)
    cutoff = add_to_date(now_datetime(), hours=-hours, minutes=-10) if hours else add_to_date(now_datetime(), minutes=-10)
    names = frappe.get_all("File", filters={"attached_to_doctype": UPLOAD_DOCTYPE, "creation": ["<", cutoff]}, pluck="name")
    for n in names:
        frappe.delete_doc("File", n, ignore_permissions=True, force=True)
    if names:
        frappe.db.commit()
    return len(names)
