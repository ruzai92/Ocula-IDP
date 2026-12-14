"""Ocula MCP server (stdio). Lets an AI agent use Ocula as tools. Needs no extra packages (uses `requests`).

It does not read files with OCR itself: it calls the Ocula API on your Frappe site (ocula_idp.api.*), so all access rules,
settings and consents on the site still apply. Configure with environment variables:

  OCULA_IDP_URL          site address, e.g. http://localhost:8001
  OCULA_IDP_API_KEY      API key of a Frappe user allowed to call Ocula (System Manager or a role listed in Ocula IDP Settings)
  OCULA_IDP_API_SECRET   the matching API secret
  OCULA_IDP_UPLOAD_DIR   the one folder files may be uploaded from (required; files elsewhere are refused)
  Use an https:// OCULA_IDP_URL: the key and secret are sent in a header on every call.

Run:  python -m ocula_idp.mcp_server
Example MCP client entry (command + env):
  {"command": "python", "args": ["-m", "ocula_idp.mcp_server"], "env": {"OCULA_IDP_URL": "...", "OCULA_IDP_API_KEY": "...", "OCULA_IDP_API_SECRET": "..."}}
"""
import json
import os
import sys

PROTOCOL = "2024-11-05"
ALLOWED_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".xlsx", ".xlsm", ".xls", ".csv")
MAX_BYTES = 20 * 1024 * 1024

TOOLS = [
    {
        "name": "ocula_idp_extract_file",
        "description": ("Read a receipt/invoice (PDF, JPG, PNG) and return what was detected: shop, company no., date, total, "
                        "tax, phone, address, invoice no., time, customer, currency, subtotal, discount, payment method, "
                        "amount paid, change and the item rows, each with a confidence % (an estimate, not true accuracy). "
                        "Nothing is mandatory: only what was found is returned. Give a local file `path` or an existing Frappe `file_url`."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Local path of a pdf/jpg/png file (uploaded to the site first)."},
                "file_url": {"type": "string", "description": "file_url of a File that already exists on the site."},
                "lang": {"type": "string", "description": "OCR language, e.g. msa+eng (default from site settings)."},
                "max_pages": {"type": "integer", "description": "Read at most this many PDF pages (site setting is the ceiling)."},
                "include_text": {"type": "boolean", "description": "Also return the raw OCR text."},
                "watchlist": {"type": "array", "description": "Optional shops to match: [{name, company_no, aliases}]. Supplied by the caller; Ocula keeps no list.",
                              "items": {"type": "object"}},
            },
        },
    },
    {
        "name": "ocula_idp_ai_scan",
        "description": ("Let the site's configured AI model read the page IMAGE of a previous extraction and compare it with the OCR "
                        "result field by field (same / differs / AI only / OCR only). Needs AI and the image consent enabled in Ocula IDP Settings. "
                        "The whole page image is sent to the AI provider."),
        "inputSchema": {"type": "object", "required": ["result_id"],
                        "properties": {"result_id": {"type": "string"}, "page": {"type": "integer", "default": 1}}},
    },
    {
        "name": "ocula_idp_ai_explain",
        "description": "Ask the site's configured AI to explain or check a previous extraction (sends OCR text and fields only, no image).",
        "inputSchema": {"type": "object", "required": ["result_id"],
                        "properties": {"result_id": {"type": "string"}, "page": {"type": "integer", "default": 1},
                                       "style": {"type": "string", "enum": ["brief", "detailed", "check"], "default": "brief"}}},
    },
]


class ToolError(Exception):
    pass


class OculaIDPClient:
    """Thin HTTP client for the Ocula API. `session` is injectable for tests."""

    def __init__(self, url, key, secret, session=None, upload_dir=None):
        if not (url and key and secret):
            raise ToolError("Set OCULA_IDP_URL, OCULA_IDP_API_KEY and OCULA_IDP_API_SECRET.")
        import requests
        self.base = url.rstrip("/")
        self.upload_dir = upload_dir
        self.session = session or requests.Session()
        self.headers = {"Authorization": f"token {key}:{secret}", "Accept": "application/json"}

    def post(self, endpoint, data=None, files=None):
        r = self.session.post(self.base + endpoint, data=data, files=files, headers=self.headers, timeout=300)
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code >= 400:
            msg = ""
            if isinstance(body, dict):
                msg = body.get("exception") or body.get("message") or body.get("_server_messages") or ""
            raise ToolError(f"Site returned {r.status_code}: {str(msg)[:300]}")
        return body.get("message", body)

    def upload(self, path):
        ext = os.path.splitext(path)[1].lower()
        if not self.upload_dir:
            raise ToolError("Set OCULA_IDP_UPLOAD_DIR to the one folder this tool may upload files from.")
        root = os.path.realpath(self.upload_dir)
        real = os.path.realpath(path)
        try:
            inside = os.path.commonpath([root, real]) == root
        except ValueError:  # different drives
            inside = False
        if not inside:
            raise ToolError("That file is outside the folder allowed by OCULA_IDP_UPLOAD_DIR.")
        if ext not in ALLOWED_EXT or not os.path.isfile(real):
            raise ToolError("path must be an existing .pdf, .jpg, .jpeg, .png, .xlsx, .xls or .csv file.")
        path = real
        if os.path.getsize(path) > MAX_BYTES:
            raise ToolError("File is larger than 20 MB.")
        with open(path, "rb") as f:
            content = f.read()
        # attached to Ocula IDP Settings so the site's scheduled clean-up can delete it later
        files = {"file": (os.path.basename(path), content)}
        msg = self.post("/api/method/ocula_idp.api.upload_file", files=files)
        url = msg.get("file_url") if isinstance(msg, dict) else None
        if not url:
            raise ToolError("Upload failed.")
        return url


def _compact(result, include_text=False):
    pages = []
    for p in result.get("pages", []):
        page = {
            "page": p["page"], "kind": p["page_kind"],
            "detected": {k: {"label": v["label"], "value": v["value"], "confidence_pct": v["confidence_pct"]}
                         for k, v in p["detected"].items() if k != "items"},
            "items": p.get("items") or [], "table": p.get("table"), "not_detected": p.get("not_detected", []), "remarks": p.get("remarks", []),
        }
        if p.get("shop_match"):
            page["shop_match"] = p["shop_match"]
        if include_text and p.get("text"):
            page["text"] = p["text"]
        pages.append(page)
    out = {"result_id": result.get("result_id"), "pages": pages, "total_pages": result.get("total_pages"),
           "ai_scan_ready": result.get("ai_scan_ready"), "note": "% is an estimate, not real accuracy."}
    if result.get("warning"):
        out["warning"] = result["warning"]
    return out


def call_tool(client, name, args):
    args = args or {}
    if name == "ocula_idp_extract_file":
        url = args.get("file_url") or (client.upload(args["path"]) if args.get("path") else None)
        if not url:
            raise ToolError("Give `path` or `file_url`.")
        data = {"file_url": url, "include_text": 1}
        for k in ("lang", "max_pages"):
            if args.get(k):
                data[k] = args[k]
        if args.get("watchlist"):
            data["watchlist"] = json.dumps(args["watchlist"])
        res = client.post("/api/method/ocula_idp.api.extract_file", data=data)
        return _compact(res, include_text=bool(args.get("include_text")))
    if name == "ocula_idp_ai_scan":
        return client.post("/api/method/ocula_idp.api.ai_scan", data={"result_id": args["result_id"], "page": args.get("page", 1)})
    if name == "ocula_idp_ai_explain":
        return client.post("/api/method/ocula_idp.api.explain",
                           data={"result_id": args["result_id"], "page": args.get("page", 1), "style": args.get("style", "brief")})
    raise ToolError(f"Unknown tool: {name}")


def handle(msg, client_factory):
    """One JSON-RPC message in, one response dict out (None for notifications)."""
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:  # notification, e.g. notifications/initialized
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code, text):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}

    if method == "initialize":
        return ok({"protocolVersion": (msg.get("params") or {}).get("protocolVersion") or PROTOCOL,
                   "capabilities": {"tools": {}}, "serverInfo": {"name": "ocula_idp", "version": "0.1.0"}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        p = msg.get("params") or {}
        try:
            result = call_tool(client_factory(), p.get("name"), p.get("arguments"))
            return ok({"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]})
        except (ToolError, KeyError) as e:
            text = str(e) if isinstance(e, ToolError) else f"Missing argument: {e}"
            return ok({"content": [{"type": "text", "text": text}], "isError": True})
        except Exception as e:  # network etc.
            return ok({"content": [{"type": "text", "text": f"Call failed: {type(e).__name__}"}], "isError": True})
    return err(-32601, f"Method not found: {method}")


def main():
    client = {}

    def factory():
        if "c" not in client:
            client["c"] = OculaIDPClient(os.environ.get("OCULA_IDP_URL"), os.environ.get("OCULA_IDP_API_KEY"), os.environ.get("OCULA_IDP_API_SECRET"),
                                     upload_dir=os.environ.get("OCULA_IDP_UPLOAD_DIR"))
        return client["c"]

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        resp = handle(msg, factory)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
