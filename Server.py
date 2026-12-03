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
