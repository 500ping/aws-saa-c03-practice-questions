"""Local server for the SAA-C03 quiz: serves web/ and saves edits to questions.json.

Usage:
    uv run quiz_server.py              # http://127.0.0.1:8000
    uv run quiz_server.py --port 8080
"""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import threading
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
WEB = ROOT / "web"
DB = ROOT / "questions.json"
LOCK = threading.Lock()


def load_db() -> list[dict]:
    return json.loads(DB.read_text(encoding="utf-8"))


def save_db(records: list[dict]) -> None:
    """Write atomically so a crash mid-write never truncates the database."""
    fd, tmp = tempfile.mkstemp(dir=DB.parent, prefix=".questions.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, DB)


def validate(record: dict, qid: int) -> list[str]:
    errors = []
    if record.get("id") != qid:
        errors.append("id in the body does not match the URL")
    if not isinstance(record.get("question"), str) or not record["question"].strip():
        errors.append("question text is empty")
    options = record.get("options")
    if not isinstance(options, list) or len(options) < 2:
        errors.append("a question needs at least two options")
        options = []
    keys = []
    for i, opt in enumerate(options):
        expected = chr(ord("A") + i)
        if not isinstance(opt, dict) or opt.get("key") != expected:
            errors.append(f"option {i + 1} must have key {expected}")
        elif not isinstance(opt.get("text"), str) or not opt["text"].strip():
            errors.append(f"option {expected} is empty")
        keys.append(expected)
    choose = record.get("choose")
    if not isinstance(choose, int) or not 1 <= choose <= max(len(options), 1):
        errors.append("choose must be between 1 and the number of options")
    answer = record.get("answer")
    if not isinstance(answer, list) or any(k not in keys for k in answer) or len(set(answer)) != len(answer):
        errors.append("answer must list option keys that exist, once each")
    elif isinstance(choose, int) and len(answer) > choose:
        errors.append(f"answer has {len(answer)} keys but the question asks for {choose}")
    if record.get("explanation") is not None and not isinstance(record["explanation"], str):
        errors.append("explanation must be text or null")
    for flag in ("important", "disputed"):
        if not isinstance(record.get(flag), bool):
            errors.append(f"{flag} must be true or false")
    if not isinstance(record.get("warnings"), list) or not all(isinstance(w, str) for w in record["warnings"]):
        errors.append("warnings must be a list of text")
    return errors


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def send_json(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.split("?")[0] == "/api/questions":
            with LOCK:
                self.send_json(HTTPStatus.OK, load_db())
            return
        super().do_GET()  # static files from web/ (SimpleHTTPRequestHandler blocks path traversal)

    def do_PUT(self) -> None:
        m = re.fullmatch(r"/api/questions/(\d+)", self.path)
        if not m:
            self.send_json(HTTPStatus.NOT_FOUND, {"error": "unknown endpoint"})
            return
        qid = int(m.group(1))
        try:
            length = int(self.headers.get("Content-Length", "0"))
            record = json.loads(self.rfile.read(length))
        except (ValueError, json.JSONDecodeError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "body is not valid JSON"})
            return
        if not isinstance(record, dict):
            self.send_json(HTTPStatus.BAD_REQUEST, {"error": "body must be a question object"})
            return
        errors = validate(record, qid)
        if errors:
            self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "; ".join(errors)})
            return
        with LOCK:
            records = load_db()
            index = next((i for i, r in enumerate(records) if r["id"] == qid), None)
            if index is None:
                self.send_json(HTTPStatus.NOT_FOUND, {"error": f"question {qid} does not exist"})
                return
            saved = {**records[index], **{k: record[k] for k in (
                "question", "options", "choose", "answer", "explanation", "important", "disputed", "warnings"
            )}, "edited": True}
            records[index] = saved
            save_db(records)
        self.send_json(HTTPStatus.OK, saved)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    if not DB.exists():
        raise SystemExit(f"{DB.name} not found. Run `uv run build_db.py` first.")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Quiz running at http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
