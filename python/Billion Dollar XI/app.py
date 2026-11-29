"""
Billion Dollar XI — Hardened Python Web Server & Browser Launcher

Runs the game completely in Python and opens your default browser.
Security features:
- Binds strictly to loopback (127.0.0.1)
- Strict CSRF & Origin validation (blocks cross-origin / missing-origin forgery on POSTs)
- Self-hosted local assets only (no third-party CDN scripts, prevents supply-chain attacks)
- Directory traversal & source disclosure protection (strict route whitelist)
- Request payload size limits (DoS protection)
- Defensive security headers (CSP, X-Frame-Options, X-Content-Type-Options, Cache-Control)
- Background tab-throttling resilient watchdog with safe tab-closure shutdown
"""

import http.server
import socketserver
import json
import webbrowser
import os
import sys
import time
import threading
from urllib.parse import urlparse, parse_qs
from pathlib import Path
from game import BillionDollarGame

BASE_DIR = Path(__file__).resolve().parent
game = BillionDollarGame()
game_lock = threading.Lock()

last_ping = time.time()
server_active = True
httpd_ref = None

MAX_PAYLOAD_SIZE = 64 * 1024  # 64 KB limit

def schedule_shutdown():
    global server_active
    if not server_active:
        return
    server_active = False

    def _shutdown():
        time.sleep(0.3)
        if httpd_ref:
            try:
                httpd_ref.shutdown()
                httpd_ref.server_close()
            except Exception:
                pass
        os._exit(0)

    threading.Thread(target=_shutdown, daemon=True).start()

class GameServerHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def log_message(self, format, *args):
        try:
            msg = format % args
            if "/api/ping" in msg or "favicon.ico" in msg:
                return
            sys.stderr.write("%s - - [%s] %s\n" % (self.address_string(), self.log_date_time_string(), msg))
        except Exception:
            pass

    def _is_safe_origin(self, require_origin=False):
        origin = self.headers.get("Origin")
        referer = self.headers.get("Referer")
        sec_fetch = self.headers.get("Sec-Fetch-Site")

        if sec_fetch and sec_fetch not in ("same-origin", "none"):
            return False

        if not origin and not referer:
            # For state-modifying POST requests, require an explicit local origin/referer
            return not require_origin

        for header_val in (origin, referer):
            if header_val:
                parsed = urlparse(header_val)
                if parsed.hostname not in ("localhost", "127.0.0.1"):
                    return False

        return True

    def _send_security_headers(self, is_api=False):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        # Self-contained: scripts only from 'self' (no CDN dependencies), WebRTC connect-src for PeerJS signaling
        self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; connect-src 'self' https://*.peerjs.com wss://*.peerjs.com;")
        if is_api:
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Pragma", "no-cache")

    def do_HEAD(self):
        # Deny default SimpleHTTPRequestHandler directory scanning on HEAD requests
        self.do_GET()

    def do_GET(self):
        global last_ping

        if not self._is_safe_origin(require_origin=False):
            self.send_response(403)
            self.end_headers()
            return

        parsed_url = urlparse(self.path)
        path = parsed_url.path

        if path == "/favicon.ico":
            self.send_response(204)
            self._send_security_headers()
            self.end_headers()
            return

        if path == "/api/ping":
            last_ping = time.time()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._send_security_headers(is_api=True)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            return

        if path == "/api/shutdown":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._send_security_headers(is_api=True)
            self.end_headers()
            self.wfile.write(b'{"status":"shutting_down"}')
            schedule_shutdown()
            return

        if path in ("/", "/index.html"):
            last_ping = time.time()
            with open(BASE_DIR / "index.html", "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(content)
            return

        if path == "/styles.css":
            with open(BASE_DIR / "styles.css", "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(content)
            return

        if path == "/peerjs.min.js":
            peer_file = BASE_DIR / "peerjs.min.js"
            if peer_file.exists():
                with open(peer_file, "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self._send_security_headers()
                self.end_headers()
                self.wfile.write(content)
                return

        if path == "/api/state":
            last_ping = time.time()
            query = parse_qs(parsed_url.query)
            try:
                seat = int(query.get("seat", ["0"])[0])
            except (ValueError, TypeError):
                seat = 0
            with game_lock:
                all_states = game.render_all_states()
                single_state = game.render_state(seat)
            payload = json.dumps({"state": single_state, "states": all_states}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self._send_security_headers(is_api=True)
            self.end_headers()
            self.wfile.write(payload)
            return

        # Deny all other routes to prevent file disclosure
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        global last_ping

        # Require strict local origin on all state-modifying POST requests
        if not self._is_safe_origin(require_origin=True):
            self.send_response(403)
            self.end_headers()
            return

        if self.path == "/api/shutdown":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self._send_security_headers(is_api=True)
            self.end_headers()
            self.wfile.write(b'{"status":"shutting_down"}')
            schedule_shutdown()
            return

        try:
            content_length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            self.send_response(400)
            self.end_headers()
            return

        if content_length < 0 or content_length > MAX_PAYLOAD_SIZE:
            self.send_response(413)
            self.end_headers()
            return

        body = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else "{}"
        try:
            data = json.loads(body)
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}

        last_ping = time.time()

        if self.path == "/api/action":
            act = str(data.get("act", ""))
            arg = data.get("arg", "")
            try:
                seat = int(data.get("seat", 0))
            except (ValueError, TypeError):
                seat = 0
            with game_lock:
                game.handle_action(act, arg, seat=seat)
                all_states = game.render_all_states()
                single_state = game.render_state(0)
            payload = json.dumps({"state": single_state, "states": all_states}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self._send_security_headers(is_api=True)
            self.end_headers()
            self.wfile.write(payload)
            return

        if self.path == "/api/new_game":
            mode = str(data.get("mode", "timer"))
            rows = data.get("rows", [])
            with game_lock:
                game.new_game(rows, mode)
                all_states = game.render_all_states()
                single_state = game.render_state(0)
            payload = json.dumps({"state": single_state, "states": all_states}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self._send_security_headers(is_api=True)
            self.end_headers()
            self.wfile.write(payload)
            return

        self.send_response(404)
        self.end_headers()

def watchdog():
    # Allow 20 seconds initial grace period for browser to open and load
    time.sleep(20)
    while server_active:
        time.sleep(3)
        # 90 seconds inactivity threshold (prevents false shutdown when user switches tabs or is in background)
        if time.time() - last_ping > 90:
            print("\nBrowser closed or inactive. Safely shutting down...")
            schedule_shutdown()
            break

def main():
    global httpd_ref, last_ping
    os.chdir(BASE_DIR)
    socketserver.TCPServer.allow_reuse_address = True
    port = 8000
    httpd = None
    # Bind strictly to loopback (127.0.0.1) so server is never exposed to the network
    while port < 8050:
        try:
            httpd = socketserver.TCPServer(("127.0.0.1", port), GameServerHandler)
            break
        except OSError:
            port += 1

    if not httpd:
        print("Error: Could not bind to an available port on 127.0.0.1.")
        sys.exit(1)

    httpd_ref = httpd
    last_ping = time.time()

    url = f"http://localhost:{port}/"
    print("\n" + "=" * 50)
    print("  ⚽  Billion Dollar XI (Python Engine + Online Multiplayer)")
    print(f"  URL: {url}")
    print("=" * 50)
    print("Opening in your default browser...")
    print("The window will close automatically when you close the browser tab.\n")

    threading.Thread(target=watchdog, daemon=True).start()
    webbrowser.open(url)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        httpd.server_close()

if __name__ == "__main__":
    main()
