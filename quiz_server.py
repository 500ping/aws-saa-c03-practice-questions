"""Server for the SAA-C03 quiz: serves web/ and questions.json. It never writes;
edits made in the quiz are stored in each visitor's own browser.

Usage:
    uv run quiz_server.py                   # http://127.0.0.1:8000
    uv run quiz_server.py --port 8080
    uv run quiz_server.py --host 0.0.0.0    # reachable from other machines

HOST and PORT can be set as environment variables instead.
"""

from __future__ import annotations

import argparse
import os
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
WEB = ROOT / "web"
DB = ROOT / "questions.json"


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def do_GET(self) -> None:
        if self.path.split("?")[0] == "/api/questions":
            body = DB.read_bytes()  # read per request, so a redeployed file shows up without a restart
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()  # static files from web/ (SimpleHTTPRequestHandler blocks path traversal)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = ap.parse_args()
    if not DB.exists():
        raise SystemExit(f"{DB.name} not found next to {Path(__file__).name}.")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Quiz running at http://{args.host}:{args.port}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
