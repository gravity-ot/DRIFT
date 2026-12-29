"""Explicitly enabled remote for an isolated private LAN. No stream credentials or file access."""

import http.server, secrets, queue, threading
import broadcast as bc

COMMANDS = {
    "replay": "Replay / live",
    "save": "Save last 30 s",
    "record": "Record / stop",
    "intro": "Play intro",
    "drone": "Goggles",
    "cam": "Camera B",
    "center": "Recenter",
    "hold": "Standby / back",
}
HTML = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>DRIFT remote</title>
<style>body{font:16px system-ui;background:#0c1014;color:#edeff3;margin:auto;max-width:480px;padding:24px}h1{letter-spacing:5px;color:#6cebc1}section{display:grid;grid-template-columns:1fr 1fr;gap:12px}button{background:#1d242c;color:white;border:1px solid #353c46;border-radius:14px;padding:25px 5px;font:bold 16px system-ui}button:active{background:#176650}p{color:#64dfbc;min-height:44px}</style>
<h1>DRIFT</h1><p id="state">Connecting…</p><section>BUTTONS</section><p id="note"></p>
<script>
async function send(cmd){try{let r=await fetch(location.pathname,{method:'POST',headers:{'X-Drift':'control'},body:cmd});if(!r.ok)throw Error();document.querySelector('#note').textContent='Command sent'}catch{document.querySelector('#note').textContent='Command failed'}}
async function update(){try{let r=await fetch(location.pathname+'status');if(!r.ok)throw Error();document.querySelector('#state').textContent=await r.text()}catch{document.querySelector('#state').textContent='Offline'}}
update();setInterval(update,1200)</script>""".replace(
    "BUTTONS",
    "".join(
        f"<button onclick=\"send('{k}')\">{v}</button>" for k, v in COMMANDS.items()
    ),
).encode()


class Remote:
    def __init__(self, ip):
        if not bc.private(ip):
            raise ValueError("Choose a private Wi-Fi or Ethernet adapter under Output.")
        path = "/" + secrets.token_urlsafe(24) + "/"
        self.commands = queue.Queue(8)
        self.state = "Standby"
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def setup(self):
                super().setup()
                self.connection.settimeout(4)

            def respond(self, code, body=b"", typ="text/plain"):
                self.send_response(code)
                self.send_header("Content-Type", typ + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(body)

            def valid(self):
                try:
                    return self.headers.get("Host") == owner.host and bc.private(
                        self.client_address[0]
                    )
                except ValueError:
                    return False

            def do_GET(self):
                if self.valid() and self.path == path:
                    self.respond(200, HTML, "text/html")
                elif self.valid() and self.path == path + "status":
                    self.respond(200, owner.state.encode())
                else:
                    self.respond(404)

            def do_POST(self):
                if (
                    not self.valid()
                    or self.path != path
                    or self.headers.get("X-Drift") != "control"
                ):
                    return self.respond(403)
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    return self.respond(400)
                if not 0 < n <= 16:
                    return self.respond(400)
                action = self.rfile.read(n).decode("ascii", "replace")
                if action not in COMMANDS:
                    return self.respond(400)
                try:
                    owner.commands.put_nowait(action)
                except queue.Full:
                    return self.respond(429)
                self.respond(204)

        self.server = http.server.ThreadingHTTPServer((ip, 0), Handler)
        self.host = f"{ip}:{self.server.server_port}"
        self.url = "http://" + self.host + path
        bc.thread(self.server.serve_forever, 0.1)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
