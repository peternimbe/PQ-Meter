"""Local Python server for the Q-Meter research application."""
import argparse
import errno
import platform
import json
import secrets
import time
from threading import Lock
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import webbrowser
import traceback

import engine

STATIC = Path(__file__).resolve().parent / "static"
ALLOWED = {"index.html": "text/html", "style.css": "text/css", "app.js": "application/javascript"}
RUNS = {}
RUN_LOCK = Lock()


def active_runs():
    expired = [key for key, (seen, _) in RUNS.items() if time.monotonic() - seen > 900]
    for key in expired:
        del RUNS[key]


def start_exchange(case_id):
    with RUN_LOCK:
        active_runs()
        if len(RUNS) >= 64:
            del RUNS[next(iter(RUNS))]
        run = engine.LiveExchange(case_id)
        token = secrets.token_urlsafe(24)
        run.advance()
        RUNS[token] = (time.monotonic(), run)
        return {"run": token, **run.snapshot()}


def advance_exchange(token, cursor):
    if not isinstance(token, str) or len(token) > 48:
        raise ValueError("Invalid exchange session.")
    with RUN_LOCK:
        active_runs()
        if token not in RUNS:
            raise ValueError("Exchange expired. Click Start live exchange to begin again.")
        _, run = RUNS[token]
        if cursor > len(run.steps):
            raise ValueError("Invalid step. Start a new exchange.")
        if cursor == len(run.steps):
            run.advance()
        RUNS[token] = (time.monotonic(), run)
        return {"run": token, **run.snapshot()}


@lru_cache(maxsize=1)
def runtime_info():
    result = engine.run_case(4)
    return {"ready": True, "self_test": result["outcome"], "pqc_bytes": result["bytes"],
            "python": platform.python_version(), "build": "2.0"}


@lru_cache(maxsize=4)
def reference(preset):
    return engine.simulate(engine.PRESETS[preset], 2500, engine.SEED)

def input_number(body, field, lower, upper, integer=False):
    value = body.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lower <= value <= upper:
        raise ValueError(f"{field} must be between {lower} and {upper}.")
    if integer and int(value) != value:
        raise ValueError(f"{field} must be an integer.")
    return int(value) if integer else float(value)

def parse_link(body):
    return engine.Link("Custom scenario",
                       input_number(body, "bps", 4800, 256000, True),
                       input_number(body, "payload", 48, 512, True),
                       input_number(body, "loss", 0, 30) / 100,
                       input_number(body, "wait", 0, 50),
                       input_number(body, "deadline", .5, 30),
                       input_number(body, "attempts", 1, 5, True))

class Handler(BaseHTTPRequestHandler):
    def send_bytes(self, content, kind, status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(content)

    def json(self, data, status=200):
        self.send_bytes(json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), "application/json; charset=utf-8", status)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/health":
            self.json(runtime_info())
            return
        if path == "/api/overview":
            self.json({"runtime": runtime_info(), "cases": engine.case_catalog(), "reference": reference("constrained"),
                       "clean": reference("clean"), "budgets": engine.resource_summary(),
                       "wire": {engine.LABEL[p]: list(s) for p, s in engine.wire.items()},
                       "presets": {name: engine.asdict(link) for name, link in engine.PRESETS.items()}})
            return
        name = "index.html" if path == "/" else path.removeprefix("/static/")
        if name in ALLOWED:
            self.send_bytes((STATIC / name).read_bytes(), ALLOWED[name] + "; charset=utf-8")
        else:
            self.json({"error": "Page not found."}, 404)

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Expected application/json.")
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 4096:
                raise ValueError("Invalid request length.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object.")
            if path == "/api/exchange/start":
                self.json(start_exchange(input_number(body, "case", 0, len(engine.CASES)-1, True)))
            elif path == "/api/exchange/next":
                self.json(advance_exchange(body.get("run"), input_number(body, "cursor", 1, 5, True)))
            elif path == "/api/exchange":
                self.json(engine.run_case(input_number(body, "case", 0, len(engine.CASES)-1, True)))
            elif path in {"/api/simulate", "/api/sweep"}:
                link = parse_link(body)
                n = input_number(body, "trials", 250, 5000, True)
                seed = input_number(body, "seed", 0, 2**32-1, True)
                if path == "/api/simulate":
                    self.json(engine.simulate(link, n, seed))
                else:
                    self.json(engine.sweep(link, min(1000, n), seed))
            elif path == "/api/migration-suite":
                self.json({"cases": [engine.run_case(i) for i in range(len(engine.CASES))]})
            elif path == "/api/evidence":
                self.json({"checks": engine.evidence_suite(), "adapter": engine.adapter_self_test().to_dict(orient="records")})
            else:
                self.json({"error": "Endpoint not found."}, 404)
        except (ValueError, UnicodeError) as exc:
            self.json({"error": str(exc)}, 400)
        except Exception:
            self.log_error("%s", traceback.format_exc())
            self.json({"error": "The run failed. Check the Python server and installed dependencies."}, 500)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open the app in a browser")
    parser.add_argument("--fallback-port", action="store_true", help="choose a free local port if busy")
    args = parser.parse_args()
    info = runtime_info()
    print(f"Python {info['python']} | PQC self-test passed ({info['pqc_bytes']} application bytes)", flush=True)
    try:
        bound_server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as error:
        if not args.fallback_port or error.errno not in (errno.EADDRINUSE, 10048):
            raise
        print(f"Port {args.port} is in use; selecting another local port.", flush=True)
        bound_server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    with bound_server as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Q-Meter running at {url}", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nQ-Meter stopped.")

if __name__ == "__main__":
    main()
