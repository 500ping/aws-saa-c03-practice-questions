"""Deploy the quiz to PythonAnywhere through its API. Standard library only.

Needs these in .env (git-ignored) or the environment:
    PYTHONANYWHERE_USERNAME=yourname
    PYTHONANYWHERE_API_TOKEN=...          # Account page -> API token
    PYTHONANYWHERE_HOST=www.pythonanywhere.com   # or eu.pythonanywhere.com

Usage:
    python3 deploy_pythonanywhere.py

It uploads quiz_server.py, questions.json and web/ to ~/saa-quiz, creates the
web app on first run, points its WSGI file at quiz_server.application, turns on
Force HTTPS and reloads. Running it again redeploys.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = ["quiz_server.py", "questions.json", *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "web").iterdir() if p.is_file())]
PYTHONS = ["python313", "python312", "python311", "python310"]  # newest the account's system image offers


def read_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class API:
    def __init__(self, host: str, user: str, token: str):
        self.base = f"https://{host}/api/v0/user/{user}/"
        self.token = token

    def call(self, method: str, path: str, data: bytes | None = None, ctype: str | None = None) -> tuple[int, object]:
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", f"Token {self.token}")
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                status, raw = res.status, res.read()
        except urllib.error.HTTPError as err:
            status, raw = err.code, err.read()
        try:
            return status, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return status, raw.decode("utf-8", "replace")[:500]

    def form(self, method: str, path: str, fields: dict) -> tuple[int, object]:
        return self.call(method, path, urllib.parse.urlencode(fields).encode(), "application/x-www-form-urlencoded")

    def upload(self, remote: str, content: bytes) -> tuple[int, object]:
        boundary = uuid.uuid4().hex
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="content"; filename="upload"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
        return self.call("POST", "files/path" + urllib.parse.quote(remote), body, f"multipart/form-data; boundary={boundary}")


def need(status: int, payload, ok: tuple[int, ...], what: str) -> None:
    if status not in ok:
        sys.exit(f"{what} failed ({status}): {payload}")


def main() -> None:
    read_env()
    user = os.environ.get("PYTHONANYWHERE_USERNAME", "").strip()
    token = os.environ.get("PYTHONANYWHERE_API_TOKEN", "").strip()
    host = os.environ.get("PYTHONANYWHERE_HOST", "www.pythonanywhere.com").strip()
    if not user or not token:
        sys.exit("Set PYTHONANYWHERE_USERNAME and PYTHONANYWHERE_API_TOKEN in .env first (see the top of this file).")
    domain = f"{user}.eu.pythonanywhere.com" if host.startswith("eu.") else f"{user}.pythonanywhere.com"
    app_dir = f"/home/{user}/saa-quiz"
    wsgi_path = f"/var/www/{domain.replace('.', '_')}_wsgi.py"
    api = API(host, user, token)

    status, payload = api.call("GET", "webapps/")
    if status in (401, 403):
        sys.exit(f"PythonAnywhere refused the API token ({status}). Check the username, token and host.")
    need(status, payload, (200,), "Listing web apps")
    exists = any(w.get("domain_name") == domain for w in payload)

    for rel in FILES:
        status, payload = api.upload(f"{app_dir}/{rel}", (ROOT / rel).read_bytes())
        need(status, payload, (200, 201), f"Uploading {rel}")
        print(f"uploaded {rel}")

    if not exists:
        for version in PYTHONS:
            status, payload = api.form("POST", "webapps/", {"domain_name": domain, "python_version": version})
            if status == 201:
                print(f"created web app {domain} ({version})")
                break
        else:
            sys.exit(f"Creating the web app failed ({status}): {payload}")

    wsgi = (
        "# Written by deploy_pythonanywhere.py\n"
        "import sys\n\n"
        f"path = {app_dir!r}\n"
        "if path not in sys.path:\n"
        "    sys.path.insert(0, path)\n\n"
        "from quiz_server import application  # noqa: E402,F401\n"
    )
    status, payload = api.upload(wsgi_path, wsgi.encode())
    need(status, payload, (200, 201), "Writing the WSGI file")
    print(f"wrote {wsgi_path}")

    status, payload = api.form("PATCH", f"webapps/{domain}/", {"source_directory": app_dir, "force_https": "true"})
    need(status, payload, (200,), "Updating web app settings")

    status, payload = api.call("POST", f"webapps/{domain}/reload/")
    need(status, payload, (200,), "Reloading the web app")
    print(f"\nDeployed: https://{domain}")


if __name__ == "__main__":
    main()
