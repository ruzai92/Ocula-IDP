import frappe
from frappe.model.document import Document


class OculaIDPSettings(Document):
    def validate(self):
        from ocula_idp.core.custom import parse_defs
        _defs, problems = parse_defs(self.get("custom_fields"))
        if problems:
            frappe.msgprint("<br>".join(problems), title="Custom fields: some lines are skipped", indicator="orange")
        rp = (self.get("rapidocr_python") or "").strip()
        if rp:
            from ocula_idp.core.rapid import usable
            if not usable(rp):
                frappe.throw("The RapidOCR python path must be a full path to an existing executable file.")
        from urllib.parse import urlparse
        url = (self.get("ai_base_url") or "").strip()
        if url:
            u = urlparse(url)
            local = u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1") and "@" not in u.netloc
            if u.username or u.password or "@" in u.netloc or not ((u.scheme == "https" and u.hostname) or local):
                frappe.throw("The AI base URL must be an https:// address (http:// is allowed only for localhost).")
        if self.ai_enabled:
            if not self.ai_provider or not self.ai_model:
                frappe.throw("Choose an AI provider and enter a model when AI is enabled.")
            if not self.ai_send_text_consent:
                frappe.throw("Tick the consent to send OCR text to the AI provider.")
