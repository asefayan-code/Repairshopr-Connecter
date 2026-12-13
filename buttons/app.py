"""Tek Media Group button page: one screen of big buttons, on its own address.

Environment variables on Render:
  STAFF_KEY   secret that opens the page (same value as UPLOAD_KEY on the RepairShopr connector)
  STAFF_BASE  address of the staff pages, e.g. https://repairshopr-connecter.onrender.com

Open https://<this site>/<STAFF_KEY> once on a computer; after that the plain address works on that browser.
"""
import html
import os
import secrets
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ.get("STAFF_KEY", "").strip()
BASE = os.environ.get("STAFF_BASE", "https://repairshopr-connecter.onrender.com").strip().rstrip("/")


def buttons():
    return [  # (label, note, url, color)
        ("Start service ticket", "In-house intake", f"{BASE}/intake/{KEY}", "#111111"),
        ("Pickups and deliveries", "By date and city", f"{BASE}/staff/{KEY}/schedule", "#15803d"),
        ("Technicians", "Work done and open", f"{BASE}/staff/{KEY}/techs", "#4338ca"),
        ("Check inventory", "Parts and stock", f"{BASE}/staff/{KEY}/inventory", "#c2410c"),
        ("Add photos to a ticket", "Existing work order", f"{BASE}/upload/{KEY}", "#0369a1"),
        ("Shop dashboard", "Calls and customers today", "https://shop-dashboard-gnjl.onrender.com", "#1d4ed8"),
        ("RepairShopr", "Full ticket system", "https://techmediagroup.repairshopr.com", "#0f766e"),
        ("Intake station", "Tek-Intek", "https://tek-intek.onrender.com", "#7c3aed"),
        ("Customer ticket form", "What customers fill out", "https://tekmediagroup.com/start-ticket", "#b45309"),
        ("Ticket status", "Customer status lookup", "https://tekmediagroup.com/ticket-status", "#be123c"),
        ("RingCentral", "Calls and texts", "https://app.ringcentral.com", "#ea580c"),
        ("Gmail", "Company email", "https://mail.google.com", "#b91c1c"),
        ("Google Drive", "Shared files", "https://drive.google.com", "#047857"),
        ("eBay", "Seller hub", "https://www.ebay.com/sh/ovw", "#1e40af"),
        ("Amazon", "Parts and supplies", "https://www.amazon.com", "#92400e"),
        ("tekmg.com", "Main website", "https://tekmg.com", "#374151"),
        ("Fujinon lens repair", "fujinonlensrepair.com", "https://fujinonlensrepair.com", "#0e7490"),
        ("Canon lens repair", "canonlensrepair.com", "https://canonlensrepair.com", "#a21caf"),
    ]


CSS = """*{box-sizing:border-box}
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#eef0f2;color:#111}
header{background:#111;color:#fff;padding:14px 20px;font-size:20px;font-weight:700}
main{max-width:1180px;margin:0 auto;padding:22px 16px 60px}
.apps{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:16px}
.app{display:flex;flex-direction:column;justify-content:flex-end;aspect-ratio:1/1;padding:18px;border-radius:24px;color:#fff;text-decoration:none;box-shadow:0 2px 6px rgba(0,0,0,.18)}
.app b{font-size:21px;line-height:1.15}.app span{margin-top:6px;font-size:13px;opacity:.85}
.app:hover{filter:brightness(1.12)}.app:focus-visible{outline:4px solid #111;outline-offset:3px}"""


def page():
    e = html.escape
    tiles = "".join(f'<a class="app" href="{e(u, quote=True)}" style="background:{c}"><b>{e(n)}</b><span>{e(t)}</span></a>'
                    for n, t, u, c in buttons())
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow">'
            f'<title>Tek Media Group</title><style>{CSS}</style></head><body><header>Tek Media Group</header>'
            f'<main><div class="apps">{tiles}</div></main></body></html>').encode()


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body=b"", ctype="text/html; charset=utf-8", extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _allowed_cookie(self):
        jar = SimpleCookie(self.headers.get("Cookie", ""))
        return "tekkey" in jar and secrets.compare_digest(jar["tekkey"].value, KEY)

    def do_GET(self):
        path = self.path.split("?", 1)[0].strip("/")
        if path == "healthz":
            return self._send(200, b"ok", "text/plain")
        if not KEY:
            return self._send(503, b"Not set up", "text/plain")
        if path and secrets.compare_digest(path, KEY):
            cookie = f"tekkey={KEY}; Path=/; Max-Age=31536000; HttpOnly; Secure; SameSite=Lax"
            return self._send(200, page(), extra=[("Set-Cookie", cookie)])
        if path == "" and self._allowed_cookie():
            return self._send(200, page())
        return self._send(404, b"Not found", "text/plain")

    do_HEAD = do_GET

    def log_message(self, fmt, *args):  # keep the secret path out of the logs
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), Handler).serve_forever()
