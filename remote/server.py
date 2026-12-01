#!/usr/bin/env python3
"""ZERO TV local phone remote. Standard-library only; no shell execution."""
from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

VERSION = "0.1.0"
STATE = Path.home() / ".local" / "state" / "zero-tv"
TOKEN_FILE = STATE / "remote-token"
PAIR_FILE = STATE / "pairing-code"
ALLOWED_ACTIONS = {
    "up", "down", "left", "right", "ok", "back", "home",
    "play_pause", "seek_back", "seek_forward", "volume_up",
    "volume_down", "mute", "open_app", "search",
}
ACTIONS: list[dict] = []
ACTION_CONDITION = threading.Condition()
MAX_ACTIONS = 100
PAIR_CODE: str | None = None
PAIR_LOCK = threading.Lock()


def private_write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(value + "\n")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def initialise_pairing() -> None:
    global PAIR_CODE
    STATE.mkdir(parents=True, exist_ok=True)
    try:
        STATE.chmod(0o700)
    except OSError:
        pass
    if TOKEN_FILE.exists():
        PAIR_CODE = None
        return
    PAIR_CODE = f"{secrets.randbelow(1_000_000):06d}"
    private_write(PAIR_FILE, PAIR_CODE)


def token_value() -> str | None:
    try:
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def local_ip_hint() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        return sock.getsockname()[0]
    except OSError:
        return "CARDPUTER-IP"
    finally:
        sock.close()


class Handler(BaseHTTPRequestHandler):
    server_version = "ZERO-TV-Remote/" + VERSION
    sys_version = ""

    def log_message(self, fmt: str, *args: object) -> None:
        print("[remote] " + (fmt % args))

    def send_json(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def send_html(self, raw: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self' 'unsafe-inline'; connect-src 'self'; "
                         "img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def read_json(self, limit: int = 4096) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > limit:
                return None
            value = json.loads(self.rfile.read(length))
            return value if isinstance(value, dict) else None
        except (ValueError, json.JSONDecodeError):
            return None

    def authorised(self) -> bool:
        expected = token_value()
        supplied = self.headers.get("Authorization", "")
        if not expected or not supplied.startswith("Bearer "):
            return False
        return hmac.compare_digest(supplied[7:], expected)

    def same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        parsed = urlparse(origin)
        host = self.headers.get("Host", "")
        return parsed.netloc == host and parsed.scheme in ("http", "https")

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            self.send_html(INDEX_HTML.encode())
        elif path == "/api/status":
            self.send_json(200, {
                "name": "ZERO TV", "version": VERSION,
                "paired": token_value() is not None,
                "device": socket.gethostname(),
                "queue_depth": len(ACTIONS),
                "state": "remote-prototype",
            })
        elif path == "/api/actions/next":
            if not self.authorised():
                self.send_json(401, {"error": "pairing_required"})
                return
            deadline = time.monotonic() + 20
            with ACTION_CONDITION:
                while not ACTIONS and time.monotonic() < deadline:
                    ACTION_CONDITION.wait(timeout=max(0, deadline - time.monotonic()))
                action = ACTIONS.pop(0) if ACTIONS else None
            self.send_json(200, {"action": action})
        else:
            self.send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self.same_origin():
            self.send_json(403, {"error": "origin_rejected"})
            return
        if path == "/api/pair":
            data = self.read_json()
            code = str(data.get("code", "")) if data else ""
            with PAIR_LOCK:
                if PAIR_CODE is None or not hmac.compare_digest(code, PAIR_CODE):
                    self.send_json(403, {"error": "invalid_or_expired_code"})
                    return
                token = secrets.token_urlsafe(32)
                private_write(TOKEN_FILE, token)
                try:
                    PAIR_FILE.unlink(missing_ok=True)
                except OSError:
                    pass
                globals()["PAIR_CODE"] = None
            self.send_json(200, {"token": token, "paired": True})
            print("[remote] A phone has paired successfully.")
            return

        if path == "/api/actions":
            if not self.authorised():
                self.send_json(401, {"error": "pairing_required"})
                return
            data = self.read_json()
            action = str(data.get("action", "")) if data else ""
            if action not in ALLOWED_ACTIONS:
                self.send_json(400, {"error": "action_not_allowed"})
                return
            item = {"id": secrets.token_hex(6), "action": action, "created": int(time.time())}
            if action in ("open_app", "search"):
                value = str(data.get("value", ""))[:120]
                if not value.strip():
                    self.send_json(400, {"error": "value_required"})
                    return
                item["value"] = value
            with ACTION_CONDITION:
                if len(ACTIONS) >= MAX_ACTIONS:
                    ACTIONS.pop(0)
                ACTIONS.append(item)
                ACTION_CONDITION.notify()
            self.send_json(202, {"accepted": True, "id": item["id"]})
            return
        self.send_json(404, {"error": "not_found"})


INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#090a0d"><title>ZERO TV Remote</title>
<style>
:root{color-scheme:dark;--bg:#090a0d;--panel:#13151b;--panel2:#1b1e26;--line:#292d37;--muted:#9299a8;--text:#f4f5f8;--accent:#b9a2ff;--accent2:#8d79d9}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 50% -20%,#252238 0,transparent 55%),var(--bg);color:var(--text);font:15px/1.45 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;min-height:100svh}
main{width:min(100%,480px);margin:auto;padding:26px 20px calc(28px + env(safe-area-inset-bottom))}
header{display:flex;align-items:center;justify-content:space-between;margin-bottom:28px}.brand{display:flex;align-items:center;gap:11px}.mark{width:37px;height:37px;border:1px solid #49425f;border-radius:12px;display:grid;place-items:center;background:linear-gradient(145deg,#282238,#12131a);font-weight:800;letter-spacing:-1px;color:#d9ceff}.brand strong{display:block;font-size:14px;letter-spacing:.16em}.brand small{color:var(--muted);font-size:11px;letter-spacing:.12em}.status{display:flex;align-items:center;gap:7px;color:#aab2bf;font-size:11px}.dot{width:7px;height:7px;border-radius:50%;background:#c59cff;box-shadow:0 0 12px #a88aff}
h1{font-size:30px;letter-spacing:-.045em;line-height:1.08;margin:0 0 8px;font-weight:650}.sub{color:var(--muted);margin:0 0 23px;font-size:13px}
.panel{background:linear-gradient(145deg,rgba(28,30,39,.96),rgba(17,19,25,.96));border:1px solid var(--line);border-radius:22px;padding:18px;box-shadow:0 18px 48px #0005;margin-bottom:15px}
.panel-title{display:flex;align-items:center;justify-content:space-between;margin-bottom:15px;font-size:12px;color:#c5c9d2;letter-spacing:.1em;text-transform:uppercase}.hint{font-size:11px;color:var(--muted);letter-spacing:0;text-transform:none}
.dpad{width:222px;height:222px;margin:4px auto 2px;display:grid;grid-template:repeat(3,1fr)/repeat(3,1fr);gap:7px}
button{border:1px solid #343844;color:var(--text);background:linear-gradient(145deg,#242732,#171a21);border-radius:16px;min-height:54px;font:inherit;font-weight:600;box-shadow:0 5px 13px #0004;touch-action:manipulation;cursor:pointer;transition:transform .12s,border-color .12s,background .12s}
button:active{transform:scale(.96);border-color:#9c88d8;background:#302a42}
.dpad button{font-size:21px}.dpad .center{background:linear-gradient(145deg,#b9a2ff,#8e79d5);color:#17131f;border:0;border-radius:19px;font-size:13px;letter-spacing:.08em}
.spacer{visibility:hidden}.controls{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;margin-top:16px}.controls button{font-size:12px;min-height:48px}
.transport{display:grid;grid-template-columns:repeat(3,1fr);gap:9px}.transport button{min-height:49px}.transport .play{background:linear-gradient(145deg,#c7b5ff,#907bdc);color:#17131f;border:0}
.row{display:flex;gap:9px}.row button{flex:1}.volume{display:grid;grid-template-columns:1fr 1fr 1fr;gap:9px}
input{width:100%;background:#0d0f14;border:1px solid #343844;border-radius:12px;padding:14px;color:var(--text);font:inherit;outline:none}input:focus{border-color:var(--accent)}
.primary{background:linear-gradient(135deg,#c7b5ff,#907bdc);color:#17131f;border:0}.wide{width:100%;min-height:48px;margin-top:10px}
#pair{display:none}.error{color:#ffaaa9;font-size:12px;min-height:18px;margin-top:8px}.fine{color:var(--muted);font-size:11px;text-align:center;margin:19px 8px 0}
.toast{position:fixed;left:50%;bottom:22px;transform:translate(-50%,20px);opacity:0;background:#292536;border:1px solid #5b4d7b;border-radius:30px;padding:10px 16px;font-size:12px;transition:.2s;pointer-events:none}.toast.show{opacity:1;transform:translate(-50%,0)}
@media(min-height:850px){main{padding-top:38px}.dpad{width:240px;height:240px}}
</style></head>
<body><main>
<header><div class="brand"><div class="mark">Z</div><div><strong>ZERO TV</strong><small>PERSONAL REMOTE</small></div></div><div class="status"><i class="dot"></i><span id="state">CONNECTING</span></div></header>
<section><h1>Your screen,<br>under control.</h1><p class="sub">A quiet, precise remote for your ZERO TV.</p></section>
<section id="pair" class="panel"><div class="panel-title">Pair this phone</div><p class="sub">Enter the one-time code shown in the Cardputer terminal.</p><input id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6-digit pairing code"><button class="primary wide" id="pairBtn">Pair device</button><div class="error" id="pairError"></div></section>
<div id="remote" style="display:none">
<section class="panel"><div class="panel-title"><span>Navigation</span><span class="hint">Touch controls</span></div>
<div class="dpad">
<div class="spacer"></div><button data-action="up" aria-label="Up">⌃</button><div class="spacer"></div>
<button data-action="left" aria-label="Left">‹</button><button class="center" data-action="ok">OK</button><button data-action="right" aria-label="Right">›</button>
<div class="spacer"></div><button data-action="down" aria-label="Down">⌄</button><div class="spacer"></div>
</div><div class="controls"><button data-action="back">↶ &nbsp; Back</button><button data-action="home">⌂ &nbsp; Home</button><button data-action="mute">◖ &nbsp; Mute</button></div></section>
<section class="panel"><div class="panel-title">Playback <span class="hint">Media controls</span></div><div class="transport"><button data-action="seek_back">−10 sec</button><button class="play" data-action="play_pause">Ⅱ / ▶</button><button data-action="seek_forward">+10 sec</button></div></section>
<section class="panel"><div class="panel-title">Volume</div><div class="volume"><button data-action="volume_down">−</button><button data-action="mute">Mute</button><button data-action="volume_up">+</button></div></section>
<section class="panel"><div class="panel-title">Quick launch</div><div class="row"><button data-open="YouTube">YouTube</button><button data-open="Media">Media</button><button data-open="Apps">Apps</button></div></section>
</div>
<p class="fine">ZERO TV · LOCAL NETWORK ONLY<br>Playback controls become active when the media backend is connected.</p>
</main><div class="toast" id="toast"></div>
<script>
const $=s=>document.querySelector(s);let token=localStorage.getItem("zero-tv-token");
function toast(t){const n=$("#toast");n.textContent=t;n.classList.add("show");setTimeout(()=>n.classList.remove("show"),1800)}
async function api(path,opts={}){const headers={"Content-Type":"application/json",...(opts.headers||{})};if(token)headers.Authorization="Bearer "+token;const r=await fetch(path,{...opts,headers});const data=await r.json().catch(()=>({}));if(!r.ok)throw Error(data.error||"Request failed");return data}
async function refresh(){try{const s=await api("/api/status");$("#state").textContent=s.paired?"PAIRED":"PAIRING";if(token&&s.paired){$("#remote").style.display="block";$("#pair").style.display="none"}else{$("#remote").style.display="none";$("#pair").style.display="block"}}catch(e){$("#state").textContent="OFFLINE"}}
$("#pairBtn").addEventListener("click",async()=>{try{const r=await api("/api/pair",{method:"POST",body:JSON.stringify({code:$("#code").value.trim()})});token=r.token;localStorage.setItem("zero-tv-token",token);$("#pairError").textContent="";toast("Phone paired");refresh()}catch(e){$("#pairError").textContent="Could not pair. Check the code and try again."}});
document.querySelectorAll("[data-action]").forEach(b=>b.addEventListener("click",async()=>{try{await api("/api/actions",{method:"POST",body:JSON.stringify({action:b.dataset.action})});if(["play_pause","seek_back","seek_forward","volume_down","volume_up","mute"].includes(b.dataset.action))toast("Queued — media backend pending")}catch(e){toast("Connection error")}}));
document.querySelectorAll("[data-open]").forEach(b=>b.addEventListener("click",async()=>{try{await api("/api/actions",{method:"POST",body:JSON.stringify({action:"open_app",value:b.dataset.open})});toast(b.dataset.open+" queued")}catch(e){toast("Connection error")}}));
refresh();
</script></body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description="ZERO TV phone remote")
    parser.add_argument("--listen", default="127.0.0.1",
                        help="Listen address (default: 127.0.0.1; use 0.0.0.0 for trusted LAN)")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    initialise_pairing()
    if PAIR_CODE:
        print("\nZERO TV first-run pairing code: " + PAIR_CODE)
        print("Enter this code on the phone remote. It is one-time use.\n")
    elif token_value():
        print("ZERO TV remote: an existing phone pairing is active.")
    if args.listen not in ("127.0.0.1", "0.0.0.0", "::1", "::"):
        raise SystemExit("Refusing non-local listen address. Use 127.0.0.1 or 0.0.0.0.")
    server = ThreadingHTTPServer((args.listen, args.port), Handler)
    print(f"Listening on http://{args.listen}:{args.port}")
    if args.listen == "0.0.0.0":
        print(f"On the phone, open http://{local_ip_hint()}:{args.port}")
        print("Use only on a trusted private Wi-Fi network; HTTP is not encrypted.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping ZERO TV remote...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
