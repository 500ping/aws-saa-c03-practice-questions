"""Server for the SAA-C03 quiz: serves web/ and questions.json. It never writes;
edits made in the quiz are stored in each visitor's own browser.

It is a plain WSGI app (`application`), so hosts such as PythonAnywhere can run it
directly. Running this file starts a local server with the same app.

Usage:
    uv run quiz_server.py                   # http://127.0.0.1:8000
    uv run quiz_server.py --port 8080
    uv run quiz_server.py --host 0.0.0.0    # reachable from other machines

HOST and PORT can be set as environment variables instead.
"""

from __future__ import annotations

import argparse
import mimetypes
import os
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer, make_server

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DB = ROOT / "questions.json"


def static_file(path: str) -> Path | None:
    """The file under web/ for a URL path, or None. Paths that escape web/ are refused."""
    rel = path.lstrip("/") or "index.html"
    try:
        target = (WEB / rel).resolve()
        target.relative_to(WEB)
    except ValueError:
        return None
    return target if target.is_file() else None


def application(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO") or "/"

    if method not in ("GET", "HEAD"):
        start_response("405 Method Not Allowed", [("Allow", "GET, HEAD"), ("Content-Type", "text/plain")])
        return [b"This server is read-only."]

    if path == "/api/questions":
        file, ctype, cache = DB, "application/json; charset=utf-8", "no-store"  # always fresh after a redeploy
    else:
        file = static_file(path)
        if file is None:
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"Not found."]
        ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if ctype.startswith("text/"):
            ctype += "; charset=utf-8"
        cache = "no-cache"  # revalidate, so a new deploy of the app shows up on reload

    body = file.read_bytes()
    start_response("200 OK", [
        ("Content-Type", ctype),
        ("Content-Length", str(len(body))),
        ("Cache-Control", cache),
    ])
    return [b""] if method == "HEAD" else [body]


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = ap.parse_args()
    if not DB.exists():
        raise SystemExit(f"{DB.name} not found next to {Path(__file__).name}.")
    with make_server(args.host, args.port, application, server_class=ThreadingWSGIServer) as server:
        print(f"Quiz running at http://{args.host}:{args.port}  (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
