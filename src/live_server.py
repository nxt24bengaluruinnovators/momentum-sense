"""Live-sources console and CLI: a local server that works without AWS.

  .venv/bin/python src/live_server.py serve [--port 8600]     console at http://127.0.0.1:8600
  .venv/bin/python src/live_server.py poll [--no-decide]      poll every enabled source once
  .venv/bin/python src/live_server.py status                  source health as JSON
  .venv/bin/python src/live_server.py build-overlay           rebuild the hybrid and live data overlays
  .venv/bin/python src/live_server.py run-agent --mode live [OFFER_ID ...]

`serve` starts one unchanged `inbox_api.py --serve` child per mode (replay on port+1, hybrid on port+2,
live on port+3; MS_TABLE stripped so all state is local JSON) and proxies /api/inbox/* to the child for the
effective mode. Replay mode reads data/ exactly as before. Hybrid and live read the overlay (see sources.overlay).
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sources.config import MODES, ROOT, LiveConfig  # noqa: E402
from sources.service import BANNER, LiveService  # noqa: E402

WEB = ROOT / "web/live"
DEV_HEADERS = ("X-Dev-Approver", "X-Dev-Role", "Content-Type")


class Console:
    def __init__(self, cfg, port):
        self.cfg, self.port = cfg, port
        self.svc = LiveService(cfg)
        self.requested = cfg.sensing_mode
        self.children = {}
        self.ports = {"replay": port + 1, "hybrid": port + 2, "live": port + 3}
        self.job = None            # {"kind", "mode", "started"} while a poll or agent run is going
        self.last_job = None
        self.job_lock = threading.Lock()
        self.stop = threading.Event()

    # ---------- children ----------
    def start_children(self):
        self.svc.build_overlays()
        for mode, p in self.ports.items():
            cmd = [sys.executable, str(ROOT / "src/inbox_api.py"), "--serve", str(p)]
            self.children[mode] = subprocess.Popen(cmd, cwd=str(ROOT), env=self.svc.child_env(mode),
                                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for mode, p in self.ports.items():
            deadline = time.time() + 15
            while time.time() < deadline:
                try:
                    socket.create_connection(("127.0.0.1", p), timeout=0.5).close()
                    break
                except OSError:
                    time.sleep(0.2)
            else:
                print(f"warning: {mode} inbox child did not start on port {p}", file=sys.stderr)

    def stop_children(self):
        for c in self.children.values():
            if c.poll() is None:
                c.terminate()
        for c in self.children.values():
            try:
                c.wait(timeout=5)
            except subprocess.TimeoutExpired:
                c.kill()

    # ---------- mode ----------
    def mode(self):
        eff, reason = self.svc.effective_mode(self.requested)
        return {"requested": self.requested, "effective": eff, "reason": reason,
                "banner": f"{BANNER} ({reason})" if reason else None, "modes": list(MODES),
                "live_enabled": self.cfg.live_enabled, "busy": self.job, "last_job": self.last_job}

    # ---------- background jobs ----------
    def run_job(self, kind, mode, fn):
        with self.job_lock:
            if self.job:
                return False
            self.job = {"kind": kind, "mode": mode, "started": time.strftime("%H:%M:%S")}

        def go():
            result = None
            try:
                result = fn()
            except Exception as e:  # noqa: BLE001
                result = {"error": f"{type(e).__name__}: {e}"}
            finally:
                self.last_job = {**(self.job or {}), "finished": time.strftime("%H:%M:%S"), "result": result}
                self.job = None
        threading.Thread(target=go, daemon=True).start()
        return True

    def poller(self):
        while not self.stop.wait(self.cfg.poll_seconds):
            if self.cfg.live_enabled:
                self.run_job("poll", None, self.svc.poll)

    # ---------- proxy ----------
    def proxy(self, method, path, body, headers):
        eff = self.mode()["effective"]
        if method == "POST" and self.job and self.job.get("mode") in (None, eff):
            return 409, {"error": "the agent or a poll is running on this mode; try again in a moment"}, eff
        url = f"http://127.0.0.1:{self.ports[eff]}{path}"
        req = urllib.request.Request(url, data=body if method == "POST" else None, method=method,
                                     headers={k: v for k, v in headers.items() if k in DEV_HEADERS and v})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"{}"), eff
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}"), eff
            except ValueError:
                return e.code, {"error": f"inbox child returned HTTP {e.code}"}, eff
        except (urllib.error.URLError, OSError):
            return 502, {"error": f"the {eff} inbox server is not reachable"}, eff


def make_handler(con):
    class H(BaseHTTPRequestHandler):
        def _send(self, status, body, ctype="application/json", extra=None):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def _static(self, path):
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (WEB / rel).resolve()
            if WEB.resolve() not in f.parents or not f.is_file():
                return self._send(404, {"error": "not found"})
            self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")

        def do_GET(self):
            u = urlparse(self.path)
            p = u.path
            if p.startswith("/api/inbox/"):
                st, body, eff = con.proxy("GET", p[len("/api/inbox"):] + (f"?{u.query}" if u.query else ""), None, self.headers)
                return self._send(st, body, extra={"X-MS-Mode": eff})
            if p == "/api/mode":
                return self._send(200, con.mode())
            if p == "/api/live/status":
                return self._send(200, {**con.svc.status(), "mode": con.mode()})
            if p == "/api/live/offers":
                return self._send(200, con.svc.offers())
            if p == "/api/live/items":
                return self._send(200, con.svc.store.items()[-500:])
            if p.startswith("/api/"):
                return self._send(404, {"error": "no route"})
            return self._static(p)

        def do_POST(self):
            p = urlparse(self.path).path
            raw = self._body()
            if p.startswith("/api/inbox/"):
                st, body, eff = con.proxy("POST", p[len("/api/inbox"):], raw or b"{}", self.headers)
                return self._send(st, body, extra={"X-MS-Mode": eff})
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self._send(400, {"error": "request body is not valid JSON"})
            if p == "/api/mode":
                m = body.get("mode")
                if m not in MODES:
                    return self._send(400, {"error": f"mode must be one of {list(MODES)}"})
                con.requested = m
                return self._send(200, con.mode())
            if p == "/api/live/poll":
                if not con.cfg.live_enabled:
                    return self._send(409, {"error": "LIVE_ENABLED is false; set it in .env and restart"})
                ok = con.run_job("poll", None, lambda: con.svc.poll(decide=body.get("decide")))
                return self._send(202 if ok else 409, {"started": ok} if ok else {"error": "a job is already running"})
            if p == "/api/live/decide":
                mode = body.get("mode") or con.mode()["effective"]
                if mode not in ("hybrid", "live"):
                    return self._send(400, {"error": "run the agent on hybrid or live; replay uses the inbox replay button"})
                ok = con.run_job("decide", mode, lambda: con.svc.decide(mode, body.get("offer_ids")))
                return self._send(202 if ok else 409, {"started": ok} if ok else {"error": "a job is already running"})
            self._send(404, {"error": "no route"})

        def log_message(self, fmt, *args):
            if "/api/live/status" not in (args[0] if args else ""):
                print("[live-console]", fmt % args)
    return H


def serve(cfg, port):
    con = Console(cfg, port)
    con.start_children()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(con))
    threading.Thread(target=con.poller, daemon=True).start()

    def shutdown(*_):
        con.stop.set()
        threading.Thread(target=srv.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, shutdown)
    m = con.mode()
    print(f"Momentum Sense live console on http://127.0.0.1:{port}  (mode {m['requested']} -> {m['effective']}"
          f"{'; ' + m['reason'] if m['reason'] else ''}; inbox children on {con.ports})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        con.stop.set()
        con.stop_children()
        srv.server_close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int)
    p = sub.add_parser("poll")
    p.add_argument("--no-decide", action="store_true")
    sub.add_parser("status")
    sub.add_parser("build-overlay")
    r = sub.add_parser("run-agent")
    r.add_argument("--mode", choices=("hybrid", "live"), default="live")
    r.add_argument("offer_ids", nargs="*")
    a = ap.parse_args(argv)
    cfg = LiveConfig.from_env()
    if a.cmd == "serve":
        return serve(cfg, a.port or cfg.console_port)
    svc = LiveService(cfg)
    if a.cmd == "poll":
        if not cfg.live_enabled:
            print("LIVE_ENABLED is false; nothing polled (set LIVE_ENABLED=true in .env)")
        out = svc.poll(decide=False if a.no_decide else None)
    elif a.cmd == "status":
        out = svc.status()
    elif a.cmd == "build-overlay":
        out = svc.build_overlays()
    else:
        out = svc.decide(a.mode, a.offer_ids or None)
    print(json.dumps(out, indent=1, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
