"""Same-origin HTTP API and local frontend hosting."""
import argparse
import json
import logging
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .experiments import worker_available
from .providers import Registry
from .store import Problem, Store, dump
from .workflow import Workbench

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "web"
PROJECT = re.compile(r"^/api/projects/([0-9a-f]{16})(?:/(.*))?$")
ASSETS = {"/": "index.html", "/app.css": "app.css", "/app.js": "app.js", "/icons.js": "icons.js", "/favicon.svg": "favicon.svg"}


class Handler(BaseHTTPRequestHandler):
    server_version = "ResearchGenius"
    sys_version = ""

    def log_message(self, fmt, *args):
        if self.server.debug:
            logging.info(fmt, *args)

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def do_PATCH(self):
        self.dispatch()

    def send_bytes(self, status, content, media):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self'; img-src 'self' data:; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, value, status=200):
        self.send_bytes(status, dump(value).encode("utf-8"), "application/json; charset=utf-8")

    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise Problem("Use application/json.", 415)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 1 <= length <= 65_536:
                raise Problem("JSON body size is outside the allowed range.", 413)
            value = json.loads(self.rfile.read(length).decode("utf-8"),
                               parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
        except (ValueError, RecursionError):
            raise Problem("Invalid JSON.") from None
        if not isinstance(value, dict):
            raise Problem("Expected a JSON object.")
        return value

    def check_origin(self):
        host = self.headers.get("Host", "")
        name = host[1:].split("]", 1)[0] if host.startswith("[") else host.split(":", 1)[0]
        if name.lower() not in self.server.allowed_hosts:
            raise Problem("Host is not configured for this server.", 403)
        if self.command != "GET":
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc.lower() != host.lower():
                raise Problem("Cross-origin mutation denied.", 403)

    def dispatch(self):
        try:
            self.check_origin()
            url = urlsplit(self.path)
            if self.command == "GET" and url.path in ASSETS:
                target = FRONTEND / ASSETS[url.path]
                if not target.exists():
                    raise Problem("Asset not found.", 404)
                media = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                charset = "; charset=utf-8" if target.suffix in (".html", ".css", ".js") else ""
                return self.send_bytes(200, target.read_bytes(), media + charset)
            return self.api(url.path, parse_qs(url.query))
        except Problem as error:
            return self.send_json({"error": str(error)}, error.status)
        except OSError:
            return
        except Exception:
            logging.exception("Request failed")
            return self.send_json({"error": "The server could not complete the request."}, 500)

    def api(self, path, query):
        app = self.server.workbench
        store = app.store
        verb = self.command
        if verb == "GET" and path == "/api/health":
            return self.send_json({"status": "ok", "worker": worker_available()})
        if verb == "GET" and path == "/api/models":
            return self.send_json(app.registry.public())
        if path == "/api/projects":
            if verb == "GET":
                return self.send_json(store.projects())
            if verb == "POST":
                return self.send_json(app.create(self.read_json()), 201)
        match = PROJECT.match(path)
        if match:
            pid, action = match.groups()
            if verb == "GET":
                if action in (None, "", "export"):
                    info = store.overview(pid)
                    if action == "export":
                        info["records"] = store.records(pid)
                        info["experiments"] = [app.experiment(pid, item["id"]) for item in info["experiments"]]
                    return self.send_json(info)
                if action == "records":
                    return self.send_json(store.records(pid, {key: value[0][:240] for key, value in query.items()}))
                if experiment := re.fullmatch(r"experiments/([0-9a-f]{16})", action or ""):
                    return self.send_json(app.experiment(pid, experiment[1]))
            if verb == "POST":
                commands = {"plan": app.plan, "approve": app.approve, "round": app.start,
                            "stop": app.stop, "resume": app.resume}
                if action in commands:
                    self.read_json()
                    return self.send_json(commands[action](pid) or {"ok": True}, 202 if action in ("plan", "round") else 200)
                if action == "decisions":
                    app.decision(pid, self.read_json())
                    return self.send_json({"ok": True}, 201)
                if experiment := re.fullmatch(r"experiments/([0-9a-f]{16})/approve", action or ""):
                    app.approve_experiment(pid, experiment[1], self.read_json())
                    return self.send_json({"ok": True})
            if verb == "PATCH" and action == "settings":
                app.update_settings(pid, self.read_json())
                return self.send_json({"ok": True})
        raise Problem("Route not found.", 404)


def make_server(host, port, db, config, seed=True, debug=False):
    server = ThreadingHTTPServer((host, port), Handler)
    try:
        server.debug = debug
        server.allowed_hosts = {"localhost", "127.0.0.1", "::1", *[
            name.strip().lower() for name in os.getenv("RG_ALLOWED_HOSTS", "").split(",") if name.strip()
        ]}
        server.workbench = Workbench(Store(db), Registry(config))
        if seed:
            server.workbench.seed()
        server.workbench.timer.start()
        return server
    except BaseException:
        if hasattr(server, "workbench"):
            server.workbench.close()
        server.server_close()
        raise


def main():
    parser = argparse.ArgumentParser(description="Launch ResearchGenius")
    parser.add_argument("--host", default=os.getenv("RG_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=os.getenv("RG_PORT", "8765"))
    parser.add_argument("--db", default=os.getenv("RG_DB", str(ROOT / "data" / "research.sqlite3")))
    parser.add_argument("--config", default=os.getenv("RG_MODELS", str(ROOT / "models.json")))
    parser.add_argument("--no-seed", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    server = make_server(args.host, args.port, args.db, args.config, not args.no_seed, args.verbose)
    print(f"ResearchGenius is ready at http://{args.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.workbench.close()


if __name__ == "__main__":
    main()

