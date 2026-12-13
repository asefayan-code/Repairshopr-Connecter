import asyncio
import base64
import binascii
import html
import mimetypes
import os
import re
import secrets
import tempfile
import time
from datetime import date, timedelta

import httpx
from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response

API_KEY = os.environ["REPAIRSHOPR_API_KEY"].strip()
SECRET = os.environ["MCP_SECRET_PATH"]
BASE = "https://techmediagroup.repairshopr.com/api/v1"
HEADERS = {"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"}
QUEUE_NUMBER = "+17473333743"  # RingCentral queue: rings Andy, Jasmine, Mike

mcp = FastMCP("repairshopr", host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
mcp.settings.streamable_http_path = f"/{SECRET}"


def get(path, params=None):
    r = httpx.get(f"{BASE}{path}", headers=HEADERS, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def post(path, data):
    r = httpx.post(f"{BASE}{path}", headers=HEADERS, json=data, timeout=30)
    r.raise_for_status()
    return r.json()


def put(path, data):
    r = httpx.put(f"{BASE}{path}", headers=HEADERS, json=data, timeout=30)
    r.raise_for_status()
    return r.json()


def ticket_id_from_number(number):
    data = get("/tickets", {"number": number})
    for t in data.get("tickets", []):
        if str(t.get("number")) == str(number):
            return t["id"]
    raise ValueError(f"Ticket {number} not found")


@mcp.tool()
def search_customers(query: str) -> dict:
    """Search customers by name, phone, or email."""
    return get("/customers", {"query": query})


@mcp.tool()
def search_tickets(query: str, page: int = 1) -> dict:
    """Search tickets by number, customer name, or keyword. 50 per page; use page for more."""
    return get("/tickets", {"query": query, "page": page})


@mcp.tool()
def list_technicians() -> dict:
    """List all technicians (RepairShopr users) with their names and user IDs."""
    return get("/users")


@mcp.tool()
def technician_tickets(user_id: int, status: str = "", created_after: str = "", page: int = 1) -> dict:
    """Tickets assigned to one technician. Get user_id from list_technicians. status examples: 'Not Closed', 'New', 'In Progress', 'Waiting for Parts', 'Resolved'. created_after format: YYYY-MM-DD. 50 per page; use page for more."""
    params = {"user_id": user_id, "page": page}
    if status:
        params["status"] = status
    if created_after:
        params["created_after"] = created_after
    return get("/tickets", params)


@mcp.tool()
def create_customer(firstname: str, lastname: str, phone: str, address: str, city: str, state: str, zip: str, referred_by: str = "") -> dict:
    """Create a customer. Address is required by RepairShopr."""
    return post("/customers", {
        "firstname": firstname,
        "lastname": lastname,
        "phone": phone,
        "address": address,
        "city": city,
        "state": state,
        "zip": zip,
        "referred_by": referred_by,
    })


@mcp.tool()
def create_ticket(customer_id: int, subject: str, problem: str, private_note: str = "", public_note: str = "") -> dict:
    """Create a repair ticket. Subject = make/model/serial, problem = the issue."""
    comments = []
    if public_note:
        comments.append({"subject": "Intake", "body": public_note, "hidden": False})
    if private_note:
        comments.append({"subject": "Intake (private)", "body": private_note, "hidden": True})
    return post("/tickets", {
        "customer_id": customer_id,
        "subject": subject,
        "problem_type": "Other",
        "description": problem,
        "comments_attributes": comments,
    })


@mcp.tool()
def add_ticket_note(ticket_number: str, note: str, private: bool = True, subject: str = "Update") -> dict:
    """Add a note to a ticket by its work order number (e.g. 59589). private=True (default) hides it from the customer and sends no email. private=False makes it a public note the customer can see."""
    tid = ticket_id_from_number(ticket_number)
    return post(f"/tickets/{tid}/comment", {
        "subject": subject,
        "body": note,
        "hidden": private,
        "do_not_email": private,
    })


@mcp.tool()
def delete_ticket_note(ticket_number: str, comment_id: int) -> dict:
    """Delete a note from a ticket by work order number and comment id. Only use when Andy explicitly says to delete a specific note."""
    tid = ticket_id_from_number(ticket_number)
    r = httpx.delete(f"{BASE}/tickets/{tid}/comments/{comment_id}", headers=HEADERS, timeout=30)
    return {"status": r.status_code, "body": r.text}


@mcp.tool()
def update_ticket_status(ticket_number: str, status: str) -> dict:
    """Change a ticket's status by work order number. Use the exact status names from RepairShopr, e.g. 'New', 'In Progress', 'Waiting for Parts', 'Customer Reply', 'Resolved'."""
    tid = ticket_id_from_number(ticket_number)
    return put(f"/tickets/{tid}", {"status": status})


@mcp.tool()
def get_ticket_comments(ticket_number: str) -> dict:
    """Show all comments on a ticket by work order number, newest first, with dates. Use to check for new customer activity on a ticket."""
    tid = ticket_id_from_number(ticket_number)
    t = get(f"/tickets/{tid}").get("ticket", {})
    comments = sorted(t.get("comments", []), key=lambda c: c.get("created_at") or "", reverse=True)
    return {
        "ticket": ticket_number,
        "status": t.get("status"),
        "comments": [
            {
                "id": c.get("id"),
                "date": (c.get("created_at") or "")[:10],
                "from": c.get("tech") or "",
                "subject": c.get("subject") or "",
                "hidden": c.get("hidden"),
                "body": (c.get("body") or "")[:500],
            }
            for c in comments
        ],
    }


@mcp.tool()
def list_invoices(since_date: str = "", unpaid_only: bool = False, page: int = 1) -> dict:
    """List invoices. since_date format YYYY-MM-DD. Shows totals, paid status, ticket link."""
    params = {"page": page}
    if since_date:
        params["since_updated_at"] = since_date
    if unpaid_only:
        params["unpaid"] = "true"
    return get("/invoices", params)


@mcp.tool()
def get_invoice(invoice_id: int) -> dict:
    """Full details of one invoice, including line items."""
    return get(f"/invoices/{invoice_id}")


@mcp.tool()
def list_payments(page: int = 1) -> dict:
    """List customer payments received."""
    return get("/payments", {"page": page})


@mcp.tool()
def list_estimates(page: int = 1) -> dict:
    """List estimates with amounts and status."""
    return get("/estimates", {"page": page})


@mcp.tool()
def technician_revenue(user_id: int, start_date: str, end_date: str = "") -> dict:
    """Total invoiced money for one technician's tickets in a date range (YYYY-MM-DD)."""
    ticket_ids, page = set(), 1
    while True:
        data = get("/tickets", {"user_id": user_id, "created_after": start_date, "page": page})
        for t in data.get("tickets", []):
            ticket_ids.add(t["id"])
        if page >= data.get("meta", {}).get("total_pages", 1):
            break
        page += 1

    invoices, page = [], 1
    while True:
        data = get("/invoices", {"since_updated_at": start_date, "page": page})
        for inv in data.get("invoices", []):
            d = (inv.get("date") or "")[:10]
            if inv.get("ticket_id") in ticket_ids and (not end_date or d <= end_date):
                invoices.append({
                    "number": inv.get("number"),
                    "customer": inv.get("customer_business_then_name"),
                    "date": d,
                    "total": float(inv.get("total") or 0),
                    "paid": inv.get("is_paid"),
                })
        if page >= data.get("meta", {}).get("total_pages", 1):
            break
        page += 1

    return {
        "invoice_count": len(invoices),
        "total_invoiced": round(sum(i["total"] for i in invoices), 2),
        "invoices": invoices,
    }


# ---------- Ticket attachments (photos / files on a work order) ----------

PUBLIC_URL = os.environ.get("RENDER_EXTERNAL_URL", "https://repairshopr-connecter.onrender.com").rstrip("/")
UPLOAD_KEY = os.environ.get("UPLOAD_KEY", "").strip()   # secret in the staff upload page link
HUB_URL = os.environ.get("HUB_URL", "").strip().rstrip("/")   # the separate button-page site, if there is one


def _home_url():
    return f"{HUB_URL}/{UPLOAD_KEY}" if HUB_URL else f"/staff/{UPLOAD_KEY}"
UPLOAD_DIR = tempfile.mkdtemp(prefix="rs_uploads_")
UPLOADS = {}                       # token -> {"name", "mime", "path", "size", "expires", "hits"}
UPLOAD_TTL = 6 * 3600              # keep a file available for RepairShopr to pick up
MAX_FILE = 150 * 1024 * 1024       # 150 MB per file
MAX_HELD = 600 * 1024 * 1024       # 600 MB held on disk at once


def _drop_upload(token):
    item = UPLOADS.pop(token, None)
    if item:
        try:
            os.remove(item["path"])
        except OSError:
            pass


def _purge_uploads():
    now = time.time()
    for k in [k for k, v in UPLOADS.items() if v["expires"] < now]:
        _drop_upload(k)
    while UPLOADS and sum(v["size"] for v in UPLOADS.values()) > MAX_HELD:
        _drop_upload(min(UPLOADS, key=lambda k: UPLOADS[k]["expires"]))


def _clean_filename(name):
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[^A-Za-z0-9._ -]", "", name).strip(" .")
    return name or "photo.jpg"


def _new_upload(filename, mime=""):
    """Reserve a slot for a file; returns (token, path, public url)."""
    _purge_uploads()
    token = secrets.token_urlsafe(32)
    path = os.path.join(UPLOAD_DIR, token)
    UPLOADS[token] = {
        "name": filename,
        "mime": mime or mimetypes.guess_type(filename)[0] or "application/octet-stream",
        "path": path, "size": 0, "expires": time.time() + UPLOAD_TTL, "hits": 0,
    }
    return token, path, f"{PUBLIC_URL}/files/{token}/{filename.replace(' ', '_')}"


def _attachment_list(ticket):
    out = []
    for a in ticket.get("attachments") or []:
        f = a.get("file") or {}
        out.append({
            "id": a.get("id"),
            "file_name": a.get("file_name") or (f.get("filename") if isinstance(f, dict) else None),
            "url": f.get("url") if isinstance(f, dict) else f,
            "created_at": a.get("created_at"),
        })
    return out


async def _attach_urls(tid, files, tokens=(), wait=10):
    """files = [{"url", "filename"}]. Tells RepairShopr to pull them onto the ticket, then reads the ticket back."""
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(f"{BASE}/tickets/{tid}/attach_file_url", headers=HEADERS, json={"files": files})
        if r.status_code >= 300:
            for t in tokens:
                _drop_upload(t)
            return {"attached": False, "status": r.status_code, "body": r.text[:500]}
        for _ in range(wait):
            if all(UPLOADS.get(t, {}).get("hits") for t in tokens):
                break
            await asyncio.sleep(1)
        t = (await client.get(f"{BASE}/tickets/{tid}", headers=HEADERS)).json().get("ticket", {})
    return {
        "attached": True,
        "files": [f["filename"] for f in files],
        "picked_up_by_repairshopr": [bool(UPLOADS.get(t, {}).get("hits")) for t in tokens],
        "attachments_on_ticket": _attachment_list(t),
    }


@mcp.custom_route("/files/{token}/{filename}", methods=["GET", "HEAD"])
async def serve_upload(request: Request):
    _purge_uploads()
    item = UPLOADS.get(request.path_params["token"])
    if not item or not os.path.exists(item["path"]):
        return Response("Not found", status_code=404)
    if request.method == "GET":
        item["hits"] += 1
    return FileResponse(item["path"], media_type=item["mime"], filename=item["name"],
                        content_disposition_type="inline")


@mcp.tool()
async def attach_ticket_file(ticket_number: str, filename: str, base64Content: str = "", file_url: str = "", contentMimeType: str = "") -> dict:
    """Attach a photo or file to a ticket's Attachments section in RepairShopr, by work order number (e.g. 59879). Give the file one of two ways: base64Content = the file's actual bytes, base64 encoded, or file_url = a public https link RepairShopr can download. filename is the name shown on the ticket, e.g. '59879 Ray Raap packed.jpg'. One file per call. For photos and clips on a phone, staff can use the upload page instead (see upload_page_link)."""
    filename = _clean_filename(filename)
    tid = await asyncio.to_thread(ticket_id_from_number, ticket_number)
    tokens = []

    if base64Content:
        b64 = base64Content.strip()
        if b64.startswith("sha256:"):
            raise ValueError("The file reference was not filled in with the file's content. Send the real base64 bytes or use file_url.")
        if b64.startswith("data:") and "," in b64:
            b64 = b64.split(",", 1)[1]
        try:
            data = base64.b64decode(re.sub(r"\s+", "", b64), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("base64Content is not valid base64")
        if not data:
            raise ValueError("The file is empty")
        if len(data) > MAX_FILE:
            raise ValueError("File is over the size limit")
        token, path, url = _new_upload(filename, contentMimeType)
        with open(path, "wb") as fh:
            fh.write(data)
        UPLOADS[token]["size"] = len(data)
        tokens.append(token)
    elif file_url:
        if not file_url.lower().startswith("https://"):
            raise ValueError("file_url must start with https://")
        url = file_url
    else:
        raise ValueError("Give base64Content or file_url")

    out = await _attach_urls(tid, [{"url": url, "filename": filename}], tokens)
    out["ticket"] = ticket_number
    return out


@mcp.tool()
def list_ticket_attachments(ticket_number: str) -> dict:
    """List the photos and files attached to a ticket by work order number."""
    tid = ticket_id_from_number(ticket_number)
    t = get(f"/tickets/{tid}").get("ticket", {})
    return {"ticket": ticket_number, "attachments": _attachment_list(t)}


@mcp.tool()
def upload_page_link(ticket_number: str = "") -> dict:
    """Link to the staff upload page: open it on a phone or computer, pick photos or video clips, and they go onto the ticket's Attachments. Pass a work order number to pre-fill it. The link is private to Tek Media Group staff; do not give it to customers."""
    if not UPLOAD_KEY:
        return {"error": "Upload page is not turned on (UPLOAD_KEY is not set on the server)."}
    url = f"{PUBLIC_URL}/upload/{UPLOAD_KEY}"
    if ticket_number:
        url += f"?ticket={re.sub(r'[^0-9]', '', ticket_number)}"
    return {"url": url}


# ---------- Staff upload page (phone/computer -> ticket attachments) ----------

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>Ticket photos</title>
<style>
body{font-family:system-ui,-apple-system,sans-serif;margin:0;background:#f3f4f6;color:#111}
main{max-width:520px;margin:0 auto;padding:20px 16px}
h1{font-size:22px;margin:8px 0 16px}
label{display:block;font-weight:600;margin:16px 0 6px}
input[type=text],input[type=file]{width:100%;box-sizing:border-box;font-size:20px;padding:14px;border:1px solid #9ca3af;border-radius:10px;background:#fff}
button{width:100%;margin-top:22px;font-size:20px;font-weight:700;padding:16px;border:0;border-radius:10px;background:#111;color:#fff}
button[disabled]{background:#6b7280}
.box{padding:14px;border-radius:10px;margin:0 0 16px;font-size:17px;line-height:1.4}
.ok{background:#dcfce7;border:1px solid #16a34a}.bad{background:#fee2e2;border:1px solid #dc2626}
small{color:#4b5563}ul{margin:8px 0 0;padding-left:20px}
</style></head><body><main>
<h1>Add photos or clips to a ticket</h1>
__MESSAGE__
<form method="post" enctype="multipart/form-data" onsubmit="var b=document.getElementById('go');b.disabled=true;b.textContent='Uploading, keep this page open...';">
<label for="t">Work order number</label>
<input id="t" type="text" name="ticket" inputmode="numeric" pattern="[0-9]+" required value="__TICKET__">
<label for="f">Photos or video clips</label>
<input id="f" type="file" name="files" accept="image/*,video/*,application/pdf" multiple required>
<small>You can pick several at once. Up to 150 MB each.</small>
<button id="go" type="submit">Add to ticket</button>
</form></main></body></html>"""


def _page(message="", ticket="", status=200):
    body = PAGE.replace("__MESSAGE__", message).replace("__TICKET__", html.escape(ticket or "", quote=True))
    return HTMLResponse(body, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _upload_key_ok(request):
    return bool(UPLOAD_KEY) and secrets.compare_digest(request.path_params.get("key", ""), UPLOAD_KEY)


@mcp.custom_route("/upload/{key}", methods=["GET", "POST"])
async def upload_page(request: Request):
    if not _upload_key_ok(request):
        return Response("Not found", status_code=404)
    if request.method == "GET":
        return _page(ticket=re.sub(r"[^0-9]", "", request.query_params.get("ticket", "")))

    tokens = []
    try:
        form = await request.form(max_files=30)
        number = re.sub(r"[^0-9]", "", str(form.get("ticket") or ""))
        uploads = [f for f in form.getlist("files") if getattr(f, "filename", "")]
        if not number:
            return _page('<div class="box bad">Enter the work order number.</div>', status=400)
        if not uploads:
            return _page('<div class="box bad">Pick at least one photo or clip.</div>', number, 400)

        try:
            data = await asyncio.to_thread(get, "/tickets", {"number": number})
        except Exception:
            return _page('<div class="box bad">Could not reach RepairShopr. Try again.</div>', number, 502)
        ticket = next((t for t in data.get("tickets", []) if str(t.get("number")) == number), None)
        if not ticket:
            return _page(f'<div class="box bad">Ticket {html.escape(number)} was not found.</div>', number, 404)
        customer = _clean_filename(ticket.get("customer_business_then_name") or "")
        if customer == "photo.jpg":
            customer = ""

        files = []
        for up in uploads:
            original = _clean_filename(up.filename)
            name = original if original.startswith(number) else " ".join(x for x in (number, customer, original) if x)
            token, path, url = _new_upload(name, up.content_type or "")
            tokens.append(token)
            size = 0
            with open(path, "wb") as fh:
                while True:
                    chunk = await up.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_FILE:
                        raise ValueError(f"{original} is over 150 MB. Trim or shrink it and try again.")
                    fh.write(chunk)
            if not size:
                raise ValueError(f"{original} came through empty. Try again.")
            UPLOADS[token]["size"] = size
            files.append({"url": url, "filename": name})

        result = await _attach_urls(ticket["id"], files, tokens, wait=25)
    except ValueError as e:
        for t in tokens:
            _drop_upload(t)
        return _page(f'<div class="box bad">{html.escape(str(e))}</div>', status=400)
    except Exception as e:
        for t in tokens:
            _drop_upload(t)
        print(f"upload page error: {type(e).__name__}: {e}")
        return _page('<div class="box bad">Something went wrong. Nothing was added. Try again.</div>', status=500)

    who = html.escape(ticket.get("customer_business_then_name") or "")
    what = html.escape(ticket.get("subject") or "")
    if not result.get("attached"):
        print(f"attach_file_url failed: {result}")
        msg = (f'<div class="box bad">RepairShopr refused the files for ticket {html.escape(number)} '
               f'(error {result.get("status")}). Nothing was added.</div>')
        return _page(msg, number, 502)
    names = "".join(f"<li>{html.escape(f['filename'])}</li>" for f in files)
    msg = (f'<div class="box ok"><b>Sent {len(files)} file{"s" if len(files) != 1 else ""} to ticket {html.escape(number)}</b>'
           f'<br>{who}<br><small>{what}</small><ul>{names}</ul></div>')
    return _page(msg, number)


# ---------- Staff intake form (one page -> customer, ticket, technician, photos) ----------

INTAKE_ISSUES = ["NO POWER", "PHYSICAL DAMAGE", "DROPPED", "OUT OF FOCUS", "WON'T PLAY",
                 "CD NOT READING/PLAYING", "LCD HAS LINES", "GENERAL SERVICE", "OTHER"]
INTAKE_SERVICES = ["Walk-in", "Shipping", "Pickup", "Delivery", "Delivery and setup"]
INTAKE_ITEMS = ["Blanket", "Remote", "Power cord", "Cables", "Box or case", "Lens cap",
                "Cover or lid", "Stand or mount", "Manual", "Media (tape, disc)"]
INTAKE_STATUSES = ["New", "In Progress", "Waiting for Parts", "Waiting on Customer"]

INTAKE_PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>Staff intake</title>
<style>
*{box-sizing:border-box}
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#eef0f2;color:#111}
header{background:#111;color:#fff;padding:14px 20px;font-size:20px;font-weight:700}
header small{font-weight:400;color:#bbb;margin-left:10px;font-size:14px}
main{max-width:1080px;margin:0 auto;padding:18px 16px 60px}
section{background:#fff;border:1px solid #d1d5db;border-radius:12px;padding:16px 18px;margin:0 0 16px}
h2{font-size:17px;margin:0 0 12px;text-transform:uppercase;letter-spacing:.04em;color:#374151}
.grid{display:grid;grid-template-columns:repeat(12,1fr);gap:10px 12px}
.c2{grid-column:span 2}.c3{grid-column:span 3}.c4{grid-column:span 4}.c6{grid-column:span 6}.c8{grid-column:span 8}.c12{grid-column:span 12}
@media(max-width:760px){.c2,.c3,.c4,.c6,.c8{grid-column:span 12}}
label{display:block;font-size:13px;font-weight:600;color:#374151;margin:0 0 4px}
input[type=text],input[type=tel],input[type=email],input[type=date],select,textarea{width:100%;font:inherit;font-size:16px;padding:10px;border:1px solid #9ca3af;border-radius:8px;background:#fff}
textarea{min-height:74px;resize:vertical}
input:focus,select:focus,textarea:focus{outline:2px solid #111;outline-offset:1px}
.req:after{content:" *";color:#b91c1c}
.seg{display:flex;flex-wrap:wrap;gap:8px}
.seg label{margin:0;font-size:16px;font-weight:600;color:#111;border:1px solid #9ca3af;border-radius:8px;padding:10px 14px;cursor:pointer;background:#fff}
.seg input{position:absolute;opacity:0}
.seg input:checked+span{font-weight:800}
.seg label:has(input:checked){background:#111;color:#fff;border-color:#111}
.seg label:has(input:focus-visible){outline:2px solid #2563eb;outline-offset:2px}
.btn{font:inherit;font-size:16px;font-weight:700;padding:10px 16px;border-radius:8px;border:1px solid #111;background:#fff;color:#111;cursor:pointer}
.btn.dark{background:#111;color:#fff}.btn[disabled]{opacity:.5;cursor:default}
#save{width:100%;font-size:20px;padding:16px}
#results{border:1px solid #d1d5db;border-radius:8px;margin-top:6px;max-height:230px;overflow:auto;display:none}
#results button{display:block;width:100%;text-align:left;font:inherit;padding:9px 12px;border:0;border-bottom:1px solid #e5e7eb;background:#fff;cursor:pointer}
#results button:hover,#results button:focus{background:#f3f4f6}
#picked{display:none;background:#f3f4f6;border:1px solid #9ca3af;border-radius:8px;padding:10px 12px;margin-top:8px;font-size:16px}
#picked b{font-size:17px}
.cam{display:grid;grid-template-columns:minmax(0,420px) 1fr;gap:14px}
@media(max-width:760px){.cam{grid-template-columns:1fr}}
video{width:100%;background:#000;border-radius:8px;aspect-ratio:4/3;display:block}
#thumbs{display:flex;flex-wrap:wrap;gap:8px;align-content:flex-start}
.th{position:relative;width:132px}
.th img{width:132px;height:99px;object-fit:cover;border-radius:6px;border:1px solid #9ca3af;display:block}
.th button{position:absolute;top:4px;right:4px;border:0;border-radius:50%;width:26px;height:26px;background:#111;color:#fff;font-weight:700;cursor:pointer}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px}
.note{font-size:13px;color:#4b5563}
#err{display:none;background:#fee2e2;border:1px solid #dc2626;border-radius:10px;padding:12px;margin:0 0 14px;font-size:16px}
</style></head><body>
<header><a href="__HOME__" style="color:#fff;text-decoration:none">Tek Media Group</a> <small>Start service ticket (in-house)</small></header>
<main>
<div id="err" role="alert"></div>
<form id="f" autocomplete="off">

<section><h2>Service</h2>
<div class="grid">
 <div class="c12"><div class="seg" role="radiogroup" aria-label="Service type">__SERVICES__</div></div>
 <div class="c4"><label for="svc_city">City</label><input id="svc_city" name="svc_city" type="text"></div>
 <div class="c3"><label for="svc_date">Pickup / delivery date</label><input id="svc_date" name="svc_date" type="date"></div>
 <div class="c12"><label for="svc_notes">Special instructions</label><textarea id="svc_notes" name="svc_notes"></textarea></div>
</div></section>

<section><h2>Customer</h2>
<label for="q">Find existing customer (name, phone or email)</label>
<input id="q" type="text" placeholder="Start typing...">
<div id="results"></div>
<div id="picked"></div>
<input type="hidden" name="customer_id" id="customer_id">
<div id="newcust">
<p class="note">Not found? Fill in a new customer below.</p>
<div class="grid">
 <div class="c4"><label class="req" for="firstname">First name</label><input id="firstname" name="firstname" type="text"></div>
 <div class="c4"><label class="req" for="lastname">Last name</label><input id="lastname" name="lastname" type="text"></div>
 <div class="c4"><label for="business_name">Business name</label><input id="business_name" name="business_name" type="text"></div>
 <div class="c4"><label class="req" for="phone">Phone</label><input id="phone" name="phone" type="tel"></div>
 <div class="c4"><label for="mobile">Mobile</label><input id="mobile" name="mobile" type="tel"></div>
 <div class="c4"><label for="email">Email</label><input id="email" name="email" type="email"></div>
 <div class="c6"><label for="address">Address</label><input id="address" name="address" type="text"></div>
 <div class="c3"><label for="city">City</label><input id="city" name="city" type="text"></div>
 <div class="c2"><label for="state">State</label><input id="state" name="state" type="text" maxlength="2" value="CA"></div>
 <div class="c2"><label for="zip">Zip</label><input id="zip" name="zip" type="text"></div>
 <div class="c4"><label for="referred_by">Referred by</label><input id="referred_by" name="referred_by" type="text"></div>
</div></div></section>

<section><h2>Equipment</h2>
<div class="grid">
 <div class="c3"><label for="eq_type">Type</label><input id="eq_type" name="eq_type" type="text" placeholder="Projector, turntable, lens..."></div>
 <div class="c3"><label class="req" for="brand">Brand</label><input id="brand" name="brand" type="text" required></div>
 <div class="c3"><label class="req" for="model">Model</label><input id="model" name="model" type="text" required></div>
 <div class="c3"><label for="serial">Serial number</label><input id="serial" name="serial" type="text"></div>
 <div class="c4"><label for="issue_type">Issue type</label><select id="issue_type" name="issue_type">__ISSUES__</select></div>
 <div class="c8"><label class="req" for="problem">Problem (customer's words)</label><textarea id="problem" name="problem" required></textarea></div>
</div></section>

<section><h2>Record the customer</h2>
<label style="font-size:16px;font-weight:600;color:#111;display:flex;gap:10px;align-items:center;margin:0 0 10px">
 <input type="checkbox" id="rec_ok" name="rec_ok" value="yes" style="width:22px;height:22px"> Customer agrees to be recorded</label>
<div class="row" style="margin-top:0">
 <button type="button" class="btn dark" id="rec" disabled>Start recording</button>
 <span id="rectime" class="note" aria-live="polite"></span>
</div>
<p class="note" id="recnote">Tick the box first. Then start recording, ask "Can I record you?" and get the customer's yes on the recording.</p>
<div id="clips"></div>
</section>

<section><h2>Came in with the unit</h2>
<div class="seg">__ITEMS__</div>
<div class="grid" style="margin-top:10px">
 <div class="c8"><label for="items_other">Anything else (separate with commas)</label><input id="items_other" name="items_other" type="text" placeholder="Gray moving blanket, 2 HDMI cables..."></div>
</div>
<p class="note">Everything listed here prints on the intake slip and gets checked off when the unit goes back.</p>
</section>

<section><h2>Photos</h2>
<div class="cam">
 <div>
  <video id="v" autoplay playsinline muted></video>
  <div class="row">
   <button type="button" class="btn dark" id="snap" disabled>Take picture</button>
   <select id="camsel" aria-label="Camera" style="width:auto;max-width:220px"></select>
  </div>
  <p class="note" id="camnote">Starting camera...</p>
  <div class="row"><label for="files" style="margin:0">Or add files:</label>
   <input id="files" type="file" accept="image/*,video/*" multiple></div>
 </div>
 <div id="thumbs" aria-live="polite"></div>
</div></section>

<section><h2>Assignment</h2>
<div class="grid">
 <div class="c4"><label for="user_id">Assign technician</label><select id="user_id" name="user_id"><option value="">Not assigned</option>__TECHS__</select></div>
 <div class="c4"><label for="taken_by">Taken in by</label><select id="taken_by" name="taken_by"><option value=""></option>__STAFF__</select></div>
 <div class="c2"><label for="status">Status</label><select id="status" name="status">__STATUSES__</select></div>
 <div class="c2"><label for="due_date">Due date</label><input id="due_date" name="due_date" type="date"></div>
 <div class="c12"><label for="private_note">Private note (staff only)</label><textarea id="private_note" name="private_note"></textarea></div>
</div></section>

<button class="btn dark" id="save" type="submit">Create work order</button>
</form></main>
<script>
(function(){
var $=function(id){return document.getElementById(id)};
var base=location.pathname.replace(/\/$/,'');
var shots=[];           // {blob,name,url}
var err=$('err');
function showErr(m){err.textContent=m;err.style.display='block';window.scrollTo(0,0)}

// ---- customer search
var timer,seq=0;
$('q').addEventListener('input',function(){
  clearTimeout(timer);var q=this.value.trim();var box=$('results');
  if(q.length<3){box.style.display='none';return}
  timer=setTimeout(function(){
    var mine=++seq;
    fetch(base+'/customers?q='+encodeURIComponent(q)).then(function(r){return r.json()}).then(function(d){
      if(mine!==seq)return;box.textContent='';
      (d.customers||[]).forEach(function(c){
        var b=document.createElement('button');b.type='button';
        b.textContent=c.name+'  |  '+(c.phone||'no phone')+(c.city?'  |  '+c.city:'')+(c.email?'  |  '+c.email:'');
        b.onclick=function(){pick(c)};box.appendChild(b)});
      if(!box.children.length){var p=document.createElement('div');p.style.padding='9px 12px';p.textContent='No match. Fill in a new customer below.';box.appendChild(p)}
      box.style.display='block'}).catch(function(){})
  },300)});
function pick(c){
  $('customer_id').value=c.id;$('results').style.display='none';$('q').value='';
  var p=$('picked');p.textContent='';
  var b=document.createElement('b');b.textContent=c.name;p.appendChild(b);
  p.appendChild(document.createTextNode('  '+[c.phone,c.email,c.address,c.city].filter(Boolean).join('  |  ')+'  '));
  var x=document.createElement('button');x.type='button';x.className='btn';x.textContent='Change';
  x.onclick=function(){$('customer_id').value='';p.style.display='none';$('newcust').style.display='block'};
  p.appendChild(x);p.style.display='block';$('newcust').style.display='none';
  if(c.city&&!$('svc_city').value)$('svc_city').value=c.city}
$('city').addEventListener('change',function(){if(!$('svc_city').value)$('svc_city').value=this.value});

// ---- camera
var v=$('v'),stream=null;
function startCam(id){
  if(!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia){$('camnote').textContent='This browser has no camera access. Use "add files".';return}
  if(stream)stream.getTracks().forEach(function(t){t.stop()});
  var want={video:id?{deviceId:{exact:id},width:{ideal:1920},height:{ideal:1080}}:{width:{ideal:1920},height:{ideal:1080}}};
  navigator.mediaDevices.getUserMedia(want).then(function(s){
    stream=s;v.srcObject=s;$('snap').disabled=false;$('camnote').textContent='Click "Take picture" for each photo.';
    return navigator.mediaDevices.enumerateDevices()}).then(function(list){
    if(!list)return;var sel=$('camsel'),cur=stream.getVideoTracks()[0].getSettings().deviceId;sel.textContent='';
    list.filter(function(d){return d.kind==='videoinput'}).forEach(function(d,i){
      var o=document.createElement('option');o.value=d.deviceId;o.textContent=d.label||('Camera '+(i+1));
      if(d.deviceId===cur)o.selected=true;sel.appendChild(o)})
  }).catch(function(){$('snap').disabled=true;$('camnote').textContent='No camera found or camera blocked. Plug in the webcam and allow camera access, or use "add files".'})}
$('camsel').addEventListener('change',function(){startCam(this.value)});
$('snap').addEventListener('click',function(){
  if(!v.videoWidth)return;var c=document.createElement('canvas');c.width=v.videoWidth;c.height=v.videoHeight;
  c.getContext('2d').drawImage(v,0,0);
  c.toBlob(function(b){if(b)addShot(b,'photo '+(shots.length+1)+'.jpg')},'image/jpeg',0.9)});
$('files').addEventListener('change',function(){
  for(var i=0;i<this.files.length;i++)addShot(this.files[i],this.files[i].name);this.value=''});
function addShot(blob,name){
  var s={blob:blob,name:name,url:URL.createObjectURL(blob)};shots.push(s);draw()}
function draw(){
  var t=$('thumbs');t.textContent='';
  shots.forEach(function(s,i){
    var d=document.createElement('div');d.className='th';
    var im=document.createElement('img');im.alt='Photo '+(i+1);
    if((s.blob.type||'').indexOf('video')===0){im.alt='Video clip '+s.name}else{im.src=s.url}
    var x=document.createElement('button');x.type='button';x.textContent='X';x.setAttribute('aria-label','Remove photo '+(i+1));
    x.onclick=function(){URL.revokeObjectURL(s.url);shots.splice(i,1);draw()};
    d.appendChild(im);d.appendChild(x);t.appendChild(d)})}
startCam();

// ---- microphone
var clips=[],mr=null,mstream=null,chunks=[],t0=0,tick=null;
function fmt(n){n=Math.floor(n);return Math.floor(n/60)+':'+('0'+(n%60)).slice(-2)}
$('rec_ok').addEventListener('change',function(){
  if(!this.checked&&mr&&mr.state==='recording')mr.stop();
  $('rec').disabled=!this.checked});
$('rec').addEventListener('click',function(){
  var b=this;
  if(mr&&mr.state==='recording'){mr.stop();return}
  if(!$('rec_ok').checked)return;
  if(!navigator.mediaDevices||!window.MediaRecorder){$('recnote').textContent='This browser cannot record audio.';return}
  navigator.mediaDevices.getUserMedia({audio:true}).then(function(st){
    mstream=st;chunks=[];mr=new MediaRecorder(st);
    mr.ondataavailable=function(e){if(e.data&&e.data.size)chunks.push(e.data)};
    mr.onstop=function(){
      clearInterval(tick);st.getTracks().forEach(function(t){t.stop()});
      var type=mr.mimeType||'audio/webm';var blob=new Blob(chunks,{type:type});
      var ext=type.indexOf('mp4')>=0?'.m4a':(type.indexOf('ogg')>=0?'.ogg':'.webm');
      if(blob.size)clips.push({blob:blob,name:'customer recording '+(clips.length+1)+ext,url:URL.createObjectURL(blob),secs:(Date.now()-t0)/1000});
      b.textContent='Start recording';b.style.background='';b.style.borderColor='';$('rectime').textContent='';drawClips()};
    mr.start(1000);t0=Date.now();b.textContent='Stop recording';b.style.background='#b91c1c';b.style.borderColor='#b91c1c';
    $('rectime').textContent='Recording 0:00';
    tick=setInterval(function(){$('rectime').textContent='Recording '+fmt((Date.now()-t0)/1000)},1000)
  }).catch(function(){$('recnote').textContent='No microphone found or microphone blocked. Plug one in and allow microphone access.'})});
function drawClips(){
  var c=$('clips');c.textContent='';
  clips.forEach(function(k,i){
    var d=document.createElement('div');d.className='row';
    var a=document.createElement('audio');a.controls=true;a.src=k.url;
    var l=document.createElement('span');l.className='note';l.textContent='Recording '+(i+1)+' ('+fmt(k.secs)+')';
    var x=document.createElement('button');x.type='button';x.className='btn';x.textContent='Delete';
    x.onclick=function(){URL.revokeObjectURL(k.url);clips.splice(i,1);drawClips()};
    d.appendChild(a);d.appendChild(l);d.appendChild(x);c.appendChild(d)})}

// ---- submit
$('f').addEventListener('submit',function(e){
  e.preventDefault();err.style.display='none';
  if(!$('customer_id').value){
    if(!$('firstname').value.trim()||!$('lastname').value.trim()||!$('phone').value.trim()){
      showErr('Pick an existing customer, or fill in first name, last name and phone.');return}}
  if(mr&&mr.state==='recording'){showErr('Stop the recording first.');return}
  var fd=new FormData($('f'));
  shots.forEach(function(s){fd.append('photos',s.blob,s.name)});
  if($('rec_ok').checked)clips.forEach(function(k){fd.append('audio',k.blob,k.name)});
  var b=$('save');b.disabled=true;b.textContent='Saving, keep this page open...';
  fetch(base,{method:'POST',body:fd}).then(function(r){
    if(r.ok)return r.text().then(function(h){if(stream)stream.getTracks().forEach(function(t){t.stop()});document.open();document.write(h);document.close()});
    return r.json().then(function(d){throw new Error(d.error||'Could not save.')})
  }).catch(function(x){b.disabled=false;b.textContent='Create work order';showErr(x.message||'Could not save. Try again.')})});
})();
</script></body></html>"""

INTAKE_SLIP = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>Work order __NUMBER__</title>
<style>
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#eef0f2;color:#111}
main{max-width:760px;margin:0 auto;padding:20px 16px 50px}
.card{background:#fff;border:1px solid #d1d5db;border-radius:12px;padding:22px}
h1{font-size:30px;margin:0 0 2px}.sub{color:#4b5563;margin:0 0 14px}
table{width:100%;border-collapse:collapse;margin:10px 0}
td,th{border:1px solid #9ca3af;padding:8px 10px;text-align:left;vertical-align:top;font-size:16px}
th{background:#f3f4f6;width:32%}
.chk th{width:auto}.chk td.b{width:110px;text-align:center;font-size:20px}
.warn{background:#fef3c7;border:1px solid #d97706;border-radius:8px;padding:10px;margin:10px 0}
.bar{display:flex;gap:10px;flex-wrap:wrap;margin:0 0 14px}
.btn{font:inherit;font-size:17px;font-weight:700;padding:12px 18px;border-radius:8px;border:1px solid #111;background:#111;color:#fff;text-decoration:none;cursor:pointer}
.btn.l{background:#fff;color:#111}
.sig{margin-top:26px;display:flex;gap:30px}.sig div{flex:1;border-top:1px solid #111;padding-top:4px;font-size:13px}
@media print{body{background:#fff}.bar,.warn{display:none}.card{border:0;padding:0}main{padding:0}}
</style></head><body><main>
<div class="bar"><button class="btn" onclick="window.print()">Print intake slip</button>
<a class="btn l" href="__FORM__">New ticket</a><a class="btn l" href="__RS__" target="_blank" rel="noopener">Open in RepairShopr</a></div>
__WARN__
<div class="card">
<h1>Work order __NUMBER__</h1>
<p class="sub">Tek Media Group &middot; 711 S Victory Blvd, Burbank, CA 91502 &middot; (818) 244-4440 &middot; __DATE__</p>
<table>__ROWS__</table>
__ITEMS__
<div class="sig"><div>Customer signature, drop-off</div><div>Customer signature, everything returned</div></div>
</div></main></body></html>"""


def _opts(values, selected=""):
    return "".join(f'<option{" selected" if v == selected else ""}>{html.escape(v)}</option>' for v in values)


def _seg(name, values, kind, checked=""):
    return "".join(
        f'<label><input type="{kind}" name="{name}" value="{html.escape(v, quote=True)}"'
        f'{" checked" if v == checked else ""}><span>{html.escape(v)}</span></label>' for v in values)


def _intake_users():
    try:
        return [(u[0], u[1]) for u in get("/users").get("users", []) if isinstance(u, (list, tuple)) and len(u) >= 2]
    except Exception:
        return []


def _customer_brief(c):
    name = c.get("business_and_full_name") or c.get("business_then_name") or \
        " ".join(x for x in (c.get("firstname"), c.get("lastname")) if x) or c.get("business_name") or ""
    return {"id": c.get("id"), "name": name.strip(), "phone": c.get("phone") or c.get("mobile") or "",
            "email": c.get("email") or "", "address": c.get("address") or "", "city": c.get("city") or ""}


def _intake_error(message, status=400):
    return JSONResponse({"error": message}, status_code=status)


@mcp.custom_route("/intake/{key}/customers", methods=["GET"])
async def intake_customers(request: Request):
    if not _upload_key_ok(request):
        return Response("Not found", status_code=404)
    q = request.query_params.get("q", "").strip()[:80]
    if len(q) < 3:
        return JSONResponse({"customers": []})
    try:
        data = await asyncio.to_thread(get, "/customers", {"query": q})
    except Exception:
        return JSONResponse({"customers": []}, status_code=502)
    return JSONResponse({"customers": [_customer_brief(c) for c in data.get("customers", [])[:12]]},
                        headers={"Cache-Control": "no-store"})


def _intake_create_ticket(body):
    """Create the ticket; if RepairShopr rejects the extra fields, retry with the basics only."""
    try:
        return post("/tickets", body)["ticket"]
    except httpx.HTTPStatusError as e:
        if e.response.status_code not in (400, 422):
            raise
        slim = {k: v for k, v in body.items() if k not in ("properties", "due_date", "user_id")}
        ticket = post("/tickets", slim)["ticket"]
        ticket["_slim"] = True
        return ticket


@mcp.custom_route("/intake/{key}", methods=["GET", "POST"])
async def intake_page(request: Request):
    if not _upload_key_ok(request):
        return Response("Not found", status_code=404)
    form_url = f"/intake/{UPLOAD_KEY}"

    if request.method == "GET":
        users = await asyncio.to_thread(_intake_users)
        people = "".join(f'<option value="{int(i)}">{html.escape(str(n))}</option>' for i, n in users)
        staff = "".join(f"<option>{html.escape(str(n))}</option>" for _, n in users)
        page = (INTAKE_PAGE
                .replace("__SERVICES__", _seg("service", INTAKE_SERVICES, "radio", "Walk-in"))
                .replace("__ITEMS__", _seg("items", INTAKE_ITEMS, "checkbox"))
                .replace("__ISSUES__", _opts(INTAKE_ISSUES, "GENERAL SERVICE"))
                .replace("__STATUSES__", _opts(INTAKE_STATUSES, "New"))
                .replace("__TECHS__", people).replace("__STAFF__", staff)
                .replace("__HOME__", _home_url()))
        return HTMLResponse(page, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    tokens = []
    try:
        form = await request.form(max_files=40)

        def val(name, limit=300):
            return str(form.get(name) or "").strip()[:limit]

        brand, model, serial = val("brand", 80), val("model", 80), val("serial", 80)
        problem = val("problem", 4000)
        if not brand or not model or not problem:
            return _intake_error("Brand, model and problem are required.")
        service = val("service") if val("service") in INTAKE_SERVICES else "Walk-in"
        svc_city, svc_date, svc_notes = val("svc_city", 80), val("svc_date", 10), val("svc_notes", 2000)
        if svc_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", svc_date):
            svc_date = ""
        due = val("due_date", 10)
        if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
            due = ""
        if service in ("Pickup", "Delivery", "Delivery and setup") and not svc_city:
            return _intake_error(f"Enter the city for the {service.lower()}.")
        items = [str(i).strip()[:60] for i in form.getlist("items") if str(i).strip() in INTAKE_ITEMS]
        items += [x.strip()[:60] for x in val("items_other", 600).split(",") if x.strip()]
        issue = val("issue_type") if val("issue_type") in INTAKE_ISSUES else "OTHER"
        status = val("status") if val("status") in INTAKE_STATUSES else "New"
        user_id = int(val("user_id")) if val("user_id").isdigit() else None
        taken_by = val("taken_by", 80)

        # customer: picked from search, matched by phone, or new
        cid = int(val("customer_id")) if val("customer_id").isdigit() else None
        try:
            if cid:
                cust = (await asyncio.to_thread(get, f"/customers/{cid}")).get("customer", {})
            else:
                first, last, phone = val("firstname", 80), val("lastname", 80), val("phone", 40)
                if not first or not last or not phone:
                    return _intake_error("Pick an existing customer, or fill in first name, last name and phone.")
                cust = await asyncio.to_thread(find_customer_by_phone, phone)
                if not cust:
                    cust = (await asyncio.to_thread(post, "/customers", {
                        "firstname": first, "lastname": last, "business_name": val("business_name", 120),
                        "phone": phone, "mobile": val("mobile", 40), "email": val("email", 120),
                        "address": val("address", 200), "city": val("city", 80), "state": val("state", 2).upper(),
                        "zip": val("zip", 10), "referred_by": val("referred_by", 80),
                    }))["customer"]
                cid = cust["id"]
        except httpx.HTTPStatusError as e:
            print(f"intake customer error: {e.response.status_code} {e.response.text[:300]}")
            return _intake_error("RepairShopr would not save the customer. Check the name, phone and email.", 502)

        who = _customer_brief(cust)
        subject = " ".join(x for x in (brand, model) if x) + (f" SN {serial}" if serial else "")
        svc_line = " - ".join(x for x in (service, svc_city, svc_date) if x)
        note = [f"STAFF INTAKE{' by ' + taken_by if taken_by else ''}",
                f"Service: {svc_line}"]
        if svc_notes:
            note.append(f"Special instructions: {svc_notes}")
        note.append("Came in with: " + (", ".join(items) if items else "nothing besides the unit"))
        rec_ok = val("rec_ok") == "yes"
        audio = [f for f in form.getlist("audio") if getattr(f, "filename", "")] if rec_ok else []
        if audio:
            note.append(f"Customer recording: {len(audio)} attached. Staff ticked 'Customer agrees to be recorded' before recording.")
        if val("eq_type", 80):
            note.append(f"Equipment type: {val('eq_type', 80)}")
        if val("private_note", 4000):
            note.append("")
            note.append(val("private_note", 4000))

        body = {
            "customer_id": cid, "subject": subject[:120], "problem_type": issue, "status": status,
            "properties": {"Service Type": service, "City": svc_city, "Service Date": svc_date,
                           "Special Instructions": svc_notes, "Came In With": ", ".join(items)},
            "comments_attributes": [
                {"subject": "Problem", "body": problem, "hidden": True, "do_not_email": True},
                {"subject": "Intake", "body": "\n".join(note), "hidden": True, "do_not_email": True},
            ],
        }
        if user_id:
            body["user_id"] = user_id
        if due:
            body["due_date"] = due
        try:
            ticket = await asyncio.to_thread(_intake_create_ticket, body)
        except httpx.HTTPStatusError as e:
            print(f"intake ticket error: {e.response.status_code} {e.response.text[:300]}")
            return _intake_error("RepairShopr would not create the work order. Nothing was saved. Try again.", 502)
        number = str(ticket.get("number") or "")
        warnings = []
        if ticket.get("_slim"):
            warnings.append("The work order was created, but RepairShopr did not take the technician or due date. Set them on the ticket.")

        # photos
        photos = [f for f in form.getlist("photos") if getattr(f, "filename", "")]
        uploads = [(p, f"intake {n}") for n, p in enumerate(photos, 1)] + \
                  [(a, f"customer recording {n}") for n, a in enumerate(audio, 1)]
        files = []
        cname = _clean_filename(who["name"])
        cname = "" if cname == "photo.jpg" else cname
        try:
            for up, kind in uploads:
                ext = os.path.splitext(_clean_filename(up.filename))[1] or ".jpg"
                name = " ".join(x for x in (number, cname, f"{kind}{ext}") if x)
                token, path, url = _new_upload(name, up.content_type or "")
                tokens.append(token)
                size = 0
                with open(path, "wb") as fh:
                    while True:
                        chunk = await up.read(1024 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > MAX_FILE:
                            raise ValueError("too big")
                        fh.write(chunk)
                UPLOADS[token]["size"] = size
                if size:
                    files.append({"url": url, "filename": name})
            if files:
                result = await _attach_urls(ticket["id"], files, tokens, wait=25)
                if not result.get("attached"):
                    print(f"intake attach failed: {result}")
                    warnings.append("The work order was created, but the photos or recording did not attach. Add them from the upload page.")
        except Exception as e:
            print(f"intake photo error: {type(e).__name__}: {e}")
            warnings.append("The work order was created, but the photos or recording did not attach. Add them from the upload page.")
    except Exception as e:
        for t in tokens:
            _drop_upload(t)
        print(f"intake error: {type(e).__name__}: {e}")
        return _intake_error("Something went wrong. Check RepairShopr before trying again.", 500)

    e = html.escape
    tech = ""
    if user_id:
        tech = next((n for i, n in await asyncio.to_thread(_intake_users) if i == user_id), "")
    rows = [("Customer", who["name"]), ("Phone", who["phone"]),
            ("Equipment", subject), ("Problem", problem),
            ("Service", svc_line), ("Special instructions", svc_notes),
            ("Technician", tech), ("Taken in by", taken_by),
            ("Photos", f"{len(photos)} attached" if photos and files else ""),
            ("Customer recording", f"{len(audio)} attached, customer agreed" if audio and files else "")]
    rows_html = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in rows if v)
    if items:
        items_html = ('<table class="chk"><tr><th>Came in with the unit</th><th>In</th><th>Returned</th></tr>'
                      + "".join(f'<tr><td>{e(i)}</td><td class="b">&#9745;</td><td class="b">&#9744;</td></tr>' for i in items)
                      + "</table>")
    else:
        items_html = "<p>Came in with the unit: nothing besides the unit.</p>"
    slip = (INTAKE_SLIP.replace("__NUMBER__", e(number)).replace("__DATE__", date.today().strftime("%b %d, %Y"))
            .replace("__FORM__", form_url).replace("__RS__", f"https://techmediagroup.repairshopr.com/tickets/{int(ticket['id'])}")
            .replace("__WARN__", "".join(f'<div class="warn">{e(w)}</div>' for w in warnings))
            .replace("__ROWS__", rows_html).replace("__ITEMS__", items_html))
    return HTMLResponse(slip, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@mcp.tool()
def intake_page_link() -> dict:
    """Link to the staff intake form: one page that creates the customer and work order, assigns a technician, records pickup/delivery and what came in with the unit, and takes webcam photos. Private to Tek Media Group staff; do not give it to customers."""
    if not UPLOAD_KEY:
        return {"error": "Intake page is not turned on (UPLOAD_KEY is not set on the server)."}
    return {"url": f"{PUBLIC_URL}/intake/{UPLOAD_KEY}"}


# ---------- Staff home (big buttons) and inventory check ----------

STAFF_CSS = """*{box-sizing:border-box}
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#eef0f2;color:#111}
header{background:#111;color:#fff;padding:14px 20px;font-size:20px;font-weight:700}
header a{color:#fff;text-decoration:none}header small{font-weight:400;color:#bbb;margin-left:10px;font-size:14px}
main{max-width:1080px;margin:0 auto;padding:22px 16px 60px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:18px}
.tile{display:flex;flex-direction:column;justify-content:center;min-height:190px;padding:26px;border-radius:16px;background:#111;color:#fff;text-decoration:none;border:2px solid #111}
.tile b{font-size:28px;line-height:1.15}.tile span{margin-top:10px;font-size:16px;color:#d1d5db}
.tile.l{background:#fff;color:#111}.tile.l span{color:#4b5563}
.apps{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:18px}
.app{display:flex;flex-direction:column;justify-content:flex-end;aspect-ratio:1/1;padding:20px;border-radius:26px;color:#fff;text-decoration:none;box-shadow:0 2px 6px rgba(0,0,0,.18)}
.app b{font-size:24px;line-height:1.15}.app span{margin-top:6px;font-size:14px;opacity:.85}
.app:hover{filter:brightness(1.12)}.app:focus-visible{outline:4px solid #111;outline-offset:3px}
small{color:#4b5563}td a{color:#111;font-weight:700}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin:0 0 18px}
.stats div{background:#fff;border:1px solid #d1d5db;border-radius:14px;padding:18px}
.stats b{display:block;font-size:38px;line-height:1}.stats span{display:block;margin-top:8px;color:#4b5563;font-size:15px}
h2.h{font-size:17px;margin:0 0 10px;text-transform:uppercase;letter-spacing:.04em;color:#374151}
form.s{display:flex;gap:10px;margin:0 0 16px}
form.s input{flex:1;font:inherit;font-size:20px;padding:14px;border:1px solid #9ca3af;border-radius:10px}
form.s button{font:inherit;font-size:20px;font-weight:700;padding:14px 22px;border:0;border-radius:10px;background:#111;color:#fff;cursor:pointer}
.wrap{overflow-x:auto;background:#fff;border:1px solid #d1d5db;border-radius:12px}
table{width:100%;border-collapse:collapse}th,td{padding:10px 12px;text-align:left;border-bottom:1px solid #e5e7eb;font-size:16px;vertical-align:top}
th{background:#f3f4f6;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#374151}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}td.q{font-weight:800;font-size:18px}
.zero{color:#b91c1c}.msg{padding:16px;font-size:17px}"""


def _staff_shell(title, sub, body):
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow">'
            f'<title>{html.escape(title)}</title><style>{STAFF_CSS}</style></head><body>'
            f'<header><a href="{_home_url()}">Tek Media Group</a> <small>{html.escape(sub)}</small></header>'
            f'<main>{body}</main></body></html>')
    return HTMLResponse(page, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


HUB_LINKS = [  # (label, note, url, color) - the other Tek Media Group tools, each on its own address
    ("Shop dashboard", "Calls and customers today", "https://shop-dashboard-gnjl.onrender.com", "#1d4ed8"),
    ("RepairShopr", "Full ticket system", "https://techmediagroup.repairshopr.com", "#0f766e"),
    ("Intake station", "Tek-Intek", "https://tek-intek.onrender.com", "#7c3aed"),
    ("Customer ticket form", "What customers fill out", "https://tekmediagroup.com/start-ticket", "#b45309"),
    ("Ticket status", "Customer status lookup", "https://tekmediagroup.com/ticket-status", "#be123c"),
    ("Website", "tekmg.com", "https://tekmg.com", "#374151"),
    ("Amazon", "Order parts and supplies", "https://www.amazon.com", "#92400e"),
]


@mcp.custom_route("/staff/{key}", methods=["GET"])
async def staff_home(request: Request):
    if not _upload_key_ok(request):
        return Response("Not found", status_code=404)
    if HUB_URL:  # the button page has its own site
        return Response(status_code=302, headers={"Location": _home_url()})
    k, e = UPLOAD_KEY, html.escape
    own = [
        ("Start service ticket", "In-house intake", f"/intake/{k}", "#111111"),
        ("Pickups and deliveries", "By date and city", f"/staff/{k}/schedule", "#15803d"),
        ("Technicians", "Work done and open", f"/staff/{k}/techs", "#4338ca"),
        ("Check inventory", "Parts and stock", f"/staff/{k}/inventory", "#c2410c"),
        ("Add photos to a ticket", "Existing work order", f"/upload/{k}", "#0369a1"),
    ]
    tiles = "".join(f'<a class="app" href="{e(u, quote=True)}" style="background:{c}"><b>{e(n)}</b><span>{e(t)}</span></a>'
                    for n, t, u, c in own)
    tiles += "".join(f'<a class="app" href="{e(u, quote=True)}" target="_blank" rel="noopener" style="background:{c}">'
                     f'<b>{e(n)}</b><span>{e(t)}</span></a>' for n, t, u, c in HUB_LINKS)
    return _staff_shell("Tek Media Group staff", "Staff home", f'<div class="apps">{tiles}</div>')


SCHEDULE_TYPES = ("Pickup", "Delivery", "Delivery and setup")


def _ticket_service(t):
    """Pickup/delivery details of a ticket: from its custom fields, else from the intake note."""
    props = t.get("properties") or {}
    info = {"type": str(props.get("Service Type") or "").strip(), "city": str(props.get("City") or "").strip(),
            "date": str(props.get("Service Date") or "").strip(), "notes": str(props.get("Special Instructions") or "").strip()}
    if info["type"] not in SCHEDULE_TYPES:
        for c in t.get("comments") or []:
            body = c.get("body") or ""
            m = re.search(r"^Service: (.+)$", body, re.M)
            if not m:
                continue
            parts = [x.strip() for x in m.group(1).split(" - ")]
            info["type"] = parts[0]
            info["date"] = next((x for x in parts[1:] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x)), "")
            info["city"] = next((x for x in parts[1:] if x != info["date"]), "")
            n = re.search(r"^Special instructions: (.+)$", body, re.M)
            info["notes"] = n.group(1).strip() if n else ""
            break
    return info if info["type"] in SCHEDULE_TYPES else None


def _schedule_rows():
    rows, page = [], 1
    while page <= 8:
        data = get("/tickets", {"status": "Not Closed", "page": page})
        for t in data.get("tickets", []):
            info = _ticket_service(t)
            if info:
                rows.append(dict(info, number=str(t.get("number") or ""), id=t.get("id"),
                                 customer=t.get("customer_business_then_name") or "", subject=t.get("subject") or ""))
        if page >= data.get("meta", {}).get("total_pages", 1):
            break
        page += 1
    rows.sort(key=lambda r: (r["date"] or "9999", r["city"].lower()))
    return rows


@mcp.custom_route("/staff/{key}/schedule", methods=["GET"])
async def staff_schedule(request: Request):
    if not _upload_key_ok(request):
        return Response("Not found", status_code=404)
    e = html.escape
    try:
        rows = await asyncio.to_thread(_schedule_rows)
    except Exception as x:
        print(f"schedule error: {type(x).__name__}: {x}")
        return _staff_shell("Pickups and deliveries", "Pickups and deliveries",
                            '<div class="wrap"><div class="msg">Could not reach RepairShopr. Try again.</div></div>')
    if not rows:
        body = '<div class="wrap"><div class="msg">No open pickups or deliveries.</div></div>'
    else:
        trs = ""
        for r in rows:
            try:
                d = date.fromisoformat(r["date"]).strftime("%a %b %d")
            except ValueError:
                d = "No date"
            trs += (f'<tr><td class="q">{e(d)}</td><td><b>{e(r["type"])}</b></td><td class="q">{e(r["city"])}</td>'
                    f'<td>{e(r["customer"])}<br><small>{e(r["subject"])}</small></td><td>{e(r["notes"])}</td>'
                    f'<td class="n"><a href="https://techmediagroup.repairshopr.com/tickets/{int(r["id"])}" target="_blank" rel="noopener">{e(r["number"])}</a></td></tr>')
        body = ('<div class="wrap"><table><tr><th>Date</th><th>Type</th><th>City</th><th>Customer</th>'
                f'<th>Special instructions</th><th style="text-align:right">Work order</th></tr>{trs}</table></div>')
    return _staff_shell("Pickups and deliveries", "Pickups and deliveries", body)


@mcp.custom_route("/staff/{key}/techs", methods=["GET"])
async def staff_techs(request: Request):
    if not _upload_key_ok(request):
        return Response("Not found", status_code=404)
    users = await asyncio.to_thread(_intake_users)
    if not users:
        return _staff_shell("Technicians", "Technicians", '<div class="wrap"><div class="msg">Could not reach RepairShopr. Try again.</div></div>')
    tiles = "".join(f'<a class="app" href="/staff/{UPLOAD_KEY}/techs/{int(i)}" style="background:#4338ca"><b>{html.escape(str(n))}</b>'
                    f'<span>Open work and this month</span></a>' for i, n in users)
    return _staff_shell("Technicians", "Technicians", f'<div class="apps">{tiles}</div>')


def _tech_stats(user_id):
    month_start = date.today().replace(day=1).isoformat()
    open_list, page = [], 1
    while page <= 6:
        data = get("/tickets", {"user_id": user_id, "status": "Not Closed", "page": page})
        open_list += data.get("tickets", [])
        if page >= data.get("meta", {}).get("total_pages", 1):
            break
        page += 1
    month, page = [], 1
    while page <= 6:
        data = get("/tickets", {"user_id": user_id, "created_after": month_start, "page": page})
        month += data.get("tickets", [])
        if page >= data.get("meta", {}).get("total_pages", 1):
            break
        page += 1
    done = [t for t in month if (t.get("status") or "").lower() in ("resolved", "invoiced", "closed")]
    try:
        rev = technician_revenue(user_id, month_start)
    except Exception:
        rev = None
    return {"open": open_list, "month": month, "done": done, "rev": rev}


@mcp.custom_route("/staff/{key}/techs/{uid:int}", methods=["GET"])
async def staff_tech(request: Request):
    if not _upload_key_ok(request):
        return Response("Not found", status_code=404)
    e, uid = html.escape, request.path_params["uid"]
    users = dict(await asyncio.to_thread(_intake_users))
    if uid not in users:
        return Response("Not found", status_code=404)
    name = str(users[uid])
    try:
        st = await asyncio.to_thread(_tech_stats, uid)
    except Exception as x:
        print(f"tech page error: {type(x).__name__}: {x}")
        return _staff_shell(name, name, '<div class="wrap"><div class="msg">Could not reach RepairShopr. Try again.</div></div>')
    month_name = date.today().strftime("%B")
    rev = st["rev"]
    cards = [(str(len(st["open"])), "Open now"),
             (str(len(st["month"])), f"Assigned in {month_name}"),
             (str(len(st["done"])), f"Finished of those"),
             (_money(rev["total_invoiced"]) if rev else "n/a", f"Invoiced in {month_name}")]
    body = '<div class="stats">' + "".join(f'<div><b>{e(v)}</b><span>{e(l)}</span></div>' for v, l in cards) + "</div>"
    today, trs = date.today(), ""
    rows = sorted(st["open"], key=lambda t: t.get("created_at") or "")
    for t in rows[:150]:
        try:
            age = (today - date.fromisoformat((t.get("created_at") or "")[:10])).days
        except ValueError:
            age = None
        age_s = "" if age is None else f"{age} d"
        trs += (f'<tr><td class="n"><a href="https://techmediagroup.repairshopr.com/tickets/{int(t.get("id") or 0)}" target="_blank" rel="noopener">{e(str(t.get("number") or ""))}</a></td>'
                f'<td>{e(t.get("customer_business_then_name") or "")}</td><td>{e(t.get("subject") or "")}</td>'
                f'<td>{e(t.get("status") or "")}</td><td class="n{" zero" if age is not None and age >= 60 else ""}">{age_s}</td></tr>')
    if trs:
        body += ('<h2 class="h">Open work, oldest first</h2><div class="wrap"><table><tr><th style="text-align:right">Work order</th>'
                 f'<th>Customer</th><th>Equipment</th><th>Status</th><th style="text-align:right">Age</th></tr>{trs}</table></div>')
    else:
        body += '<div class="wrap"><div class="msg">No open work.</div></div>'
    return _staff_shell(name, f"Technicians / {name}", body)


def _money(v):
    try:
        return f"${float(v):,.2f}"
    except (TypeError, ValueError):
        return ""


@mcp.custom_route("/staff/{key}/inventory", methods=["GET"])
async def staff_inventory(request: Request):
    if not _upload_key_ok(request):
        return Response("Not found", status_code=404)
    e = html.escape
    q = request.query_params.get("q", "").strip()[:80]
    body = (f'<form class="s" method="get"><label for="q" style="position:absolute;left:-9999px">Search inventory</label>'
            f'<input id="q" name="q" type="text" value="{e(q, quote=True)}" placeholder="Part name, SKU or barcode" autofocus>'
            f'<button type="submit">Search</button></form>')
    if q:
        try:
            data = await asyncio.to_thread(get, "/products", {"query": q})
        except Exception:
            return _staff_shell("Check inventory", "Check inventory",
                                body + '<div class="wrap"><div class="msg">Could not reach RepairShopr. Try again.</div></div>')
        rows = ""
        for p in data.get("products", [])[:100]:
            if p.get("disabled"):
                continue
            try:
                qty = float(p.get("quantity") or 0)
            except (TypeError, ValueError):
                qty = 0
            qty_s = str(int(qty)) if qty == int(qty) else str(qty)
            rows += (f'<tr><td>{e(str(p.get("name") or ""))}</td>'
                     f'<td class="n q{" zero" if qty <= 0 else ""}">{qty_s}</td>'
                     f'<td>{e(str(p.get("physical_location") or ""))}</td>'
                     f'<td>{e(str(p.get("upc_code") or ""))}</td>'
                     f'<td class="n">{_money(p.get("price_retail"))}</td></tr>')
        if rows:
            body += ('<div class="wrap"><table><tr><th>Item</th><th style="text-align:right">In stock</th><th>Location</th>'
                     f'<th>Barcode</th><th style="text-align:right">Price</th></tr>{rows}</table></div>')
        else:
            body += f'<div class="wrap"><div class="msg">Nothing in inventory matches "{e(q)}".</div></div>'
    return _staff_shell("Check inventory", "Check inventory", body)


@mcp.tool()
def staff_home_link() -> dict:
    """Link to the staff home page with the big buttons: Start service ticket (in-house intake form), Check inventory, Add photos to a ticket. Private to Tek Media Group staff; do not give it to customers."""
    if not UPLOAD_KEY:
        return {"error": "Staff pages are not turned on (UPLOAD_KEY is not set on the server)."}
    return {"url": _home_url() if HUB_URL else f"{PUBLIC_URL}/staff/{UPLOAD_KEY}"}


# ---------- Inventory (add items from a photo) ----------

@mcp.tool()
def search_products(query: str, page: int = 1) -> dict:
    """Search inventory products by name, SKU, or UPC barcode. Use before create_product to avoid duplicates."""
    return get("/products", {"query": query, "page": page})


@mcp.tool()
def create_product(name: str, description: str = "", upc_code: str = "", price_cost: float = 0, price_retail: float = 0, quantity: int = 1, physical_location: str = "", notes: str = "") -> dict:
    """Add an item to RepairShopr inventory. Usually filled in from a photo of the item or its label: name = make/model, upc_code = barcode number."""
    return post("/products", {
        "name": name,
        "description": description or name,
        "upc_code": upc_code,
        "price_cost": price_cost,
        "price_retail": price_retail,
        "maintain_stock": True,
        "quantity": quantity,
        "physical_location": physical_location,
        "notes": notes,
    })


@mcp.tool()
def update_product(product_id: int, name: str = None, description: str = None, upc_code: str = None, price_cost: float = None, price_retail: float = None, quantity: int = None, physical_location: str = None, notes: str = None) -> dict:
    """Edit an inventory item. Get product_id from search_products. Only the fields you pass are changed; everything else stays the same."""
    fields = {
        "name": name,
        "description": description,
        "upc_code": upc_code,
        "price_cost": price_cost,
        "price_retail": price_retail,
        "quantity": quantity,
        "physical_location": physical_location,
        "notes": notes,
    }
    data = {k: v for k, v in fields.items() if v is not None}
    if not data:
        raise ValueError("Nothing to update")
    return put(f"/products/{product_id}", data)


@mcp.tool()
def delete_product(product_id: int) -> dict:
    """Delete an inventory item. Get product_id from search_products. Only use when Andy explicitly says to delete a specific item. If RepairShopr won't allow a hard delete, the item is disabled instead."""
    r = httpx.delete(f"{BASE}/products/{product_id}", headers=HEADERS, timeout=30)
    if r.status_code < 300:
        return {"result": "deleted", "status": r.status_code}
    d = httpx.put(f"{BASE}/products/{product_id}", headers=HEADERS, json={"disabled": True}, timeout=30)
    return {"result": "disabled" if d.status_code < 300 else "failed",
            "delete_status": r.status_code, "disable_status": d.status_code, "body": d.text}


@mcp.tool()
def zero_out_old_inventory(months: int = 6, dry_run: bool = True, max_items: int = 200) -> dict:
    """Bulk clean-up: set quantity to 0 and put 'DELETED' in front of the name for every product not updated in `months` months. Run with dry_run=True first to see the count. max_items caps how many are changed per run; run again until remaining is 0."""
    cutoff = (date.today() - timedelta(days=30 * months)).isoformat()
    old, page = [], 1
    while True:
        res = get("/products", {"page": page})
        for p in res.get("products", []):
            name = (p.get("name") or "").strip()
            if name.startswith("DELETED"):
                continue
            updated = (p.get("since_updated_at") or "")[:10]
            if updated and updated < cutoff:
                old.append((p["id"], name))
        if page >= res.get("meta", {}).get("total_pages", 1):
            break
        page += 1
        time.sleep(0.35)  # stay under RepairShopr's rate limit

    if dry_run:
        return {"cutoff": cutoff, "would_change": len(old), "sample": [n for _, n in old[:10]]}

    done, failed = 0, []
    for pid, name in old[:max_items]:
        try:
            put(f"/products/{pid}", {"quantity": 0, "name": f"DELETED {name}"})
            done += 1
        except Exception as e:
            failed.append({"id": pid, "error": str(e)})
        time.sleep(0.35)
    return {"changed": done, "failed": len(failed),
            "remaining": max(0, len(old) - max_items), "errors": failed[:5]}


# ---------- Vapi caller greeting (looks up caller before the AI answers) ----------

RECORDED = "thank you for calling Tek Media Group, this call may be recorded for quality purposes."


def find_customer_by_phone(number):
    digits = "".join(ch for ch in number if ch.isdigit())[-10:]
    if len(digits) != 10:
        return None
    tries = (digits, f"{digits[:3]}-{digits[3:6]}-{digits[6:]}", f"({digits[:3]}) {digits[3:6]}-{digits[6:]}")
    for q in tries:
        try:
            data = get("/customers", {"query": q})
        except Exception:
            continue
        for c in data.get("customers", []):
            for p in (c.get("phone") or "", c.get("mobile") or ""):
                if "".join(ch for ch in p if ch.isdigit())[-10:] == digits:
                    return c
    return None


def open_tickets(customer_id):
    try:
        data = get("/tickets", {"customer_id": customer_id, "status": "Not Closed"})
    except Exception:
        return []
    out = []
    for t in data.get("tickets", []):
        out.append({
            "number": str(t.get("number") or ""),
            "equipment": (t.get("subject") or "").split(" SN")[0].strip(" ,-"),
            "status": t.get("status") or "",
        })
    return out


def join_items(items):
    items = [f"your {i}" for i in items]
    if len(items) <= 2:
        return " or ".join(items)
    return ", ".join(items[:-1]) + ", or " + items[-1]


@mcp.custom_route(f"/{SECRET}/vapi", methods=["POST"])
async def vapi_assistant_request(request: Request):
    body = await request.json()
    msg = body.get("message", {})
    number = ((msg.get("call") or {}).get("customer") or {}).get("number", "")
    c = find_customer_by_phone(number) if number else None

    if c:
        name = c.get("business_name") or (c.get("firstname") or "").strip()
        tickets = open_tickets(c.get("id"))
        gear = [t["equipment"] for t in tickets if t["equipment"]][:3]
        if len(gear) == 1:
            ask = f"Are you calling about your {gear[0]}?"
        elif len(gear) > 1:
            ask = f"Are you calling about one of your repairs, {join_items(gear)}?"
        else:
            ask = "Would you like a repair status, or should I put you through to someone?"
        first = f"Hello {name}, {RECORDED} {ask}"
        summary = "; ".join(f"WO {t['number']}: {t['equipment']} - {t['status']}" for t in tickets)
        values = {
            "customer_name": name,
            "customer_id": str(c.get("id")),
            "customer_lastname": c.get("lastname") or "",
            "open_tickets": summary,
        }
    else:
        # New caller: say the greeting, then transfer straight to the three phones
        return JSONResponse({
            "assistant": {
                "name": "New caller greeter",
                "firstMessageMode": "assistant-speaks-first-with-model-generated-message",
                "model": {
                    "provider": "anthropic",
                    "model": "claude-haiku-4-5-20251001",
                    "messages": [{
                        "role": "system",
                        "content": "Do not speak. Immediately call the transferCall tool to the queue number. Nothing else.",
                    }],
                    "tools": [{
                        "type": "transferCall",
                        "destinations": [{"type": "number", "number": QUEUE_NUMBER}],
                        "messages": [{
                            "type": "request-start",
                            "content": "Thank you for calling Tek Media Group, this call may be recorded for quality purposes. Please hold while I connect you.",
                        }],
                    }],
                },
                "voice": {"provider": "vapi", "voiceId": "Elliot"},
            },
        })

    return JSONResponse({
        "assistantId": os.environ["VAPI_ASSISTANT_ID"],
        "assistantOverrides": {
            "firstMessage": first,
            "firstMessageMode": "assistant-speaks-first",
            "variableValues": values,
        },
    })


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
