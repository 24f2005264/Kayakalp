"""Local web app: run the package review from the browser and explore the result.

python -m amber_procure.web      ->  http://127.0.0.1:8000

API
  GET  /api/report?mode=live|simulated   latest PackageReview JSON (+ which mode)
  POST /api/run?mode=live|simulated      start a run (one at a time)
  GET  /api/status                       progress of the current run
  GET  /api/doc?id=<doc_id>              a source document as numbered lines
  GET  /out/<file>                       download a saved report (.json / .md)

"Run live" calls Claude (needs ANTHROPIC_API_KEY, e.g. in .env). "Run simulated"
uses the pre-written model answers in offline_demo.py and is labelled as such.
"""

from __future__ import annotations

import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .documents import load

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
DATA = ROOT / "data"
STATIC = Path(__file__).resolve().parent / "static"
RUNS = {"live": ("package_review.json", ["-m", "amber_procure", "demo"]),
        "simulated": ("offline_demo.json", ["-m", "amber_procure.offline_demo"])}

STATE = {"running": False, "mode": None, "lines": [], "started": None, "finished": None,
         "ok": None, "error": None}
LOCK = threading.Lock()  # one run at a time: each live run costs money


def _has_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def _doc_index() -> dict[str, Path]:
    return {p.stem: p for p in DATA.rglob("*") if p.suffix.lower() in (".md", ".txt", ".pdf")
            and p.name.lower() != "readme.md"}


def _worker(mode: str) -> None:
    try:
        proc = subprocess.Popen([sys.executable, "-u", *RUNS[mode][1]], cwd=ROOT, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for line in proc.stdout:  # progress lines, then the report text
            line = line.rstrip()
            if line.startswith(("#", "|", "-", ">", "Saved")) or not line.strip():
                continue
            STATE["lines"].append(line)
        proc.wait()
        STATE["ok"] = proc.returncode == 0
        if not STATE["ok"]:
            STATE["error"] = "\n".join(STATE["lines"][-12:])
    except Exception as e:  # pragma: no cover
        STATE["ok"], STATE["error"] = False, str(e)
    finally:
        STATE["running"] = False
        STATE["finished"] = time.time()
        LOCK.release()


class Handler(BaseHTTPRequestHandler):
    def _json(self, obj, code: int = 200):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path: Path, download: bool = False):
        if not path.is_file():
            return self._json({"error": "not found"}, 404)
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix in (".js", ".css", ".html", ".md", ".json"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path in ("/", "/index.html"):
            return self._file(STATIC / "index.html")
        if url.path.startswith("/static/"):
            p = (STATIC / unquote(url.path[len("/static/"):])).resolve()
            return self._file(p) if STATIC in p.parents else self._json({"error": "bad path"}, 400)
        if url.path == "/api/report":
            modes = [q["mode"]] if q.get("mode") in RUNS else sorted(
                RUNS, key=lambda m: (OUT / RUNS[m][0]).stat().st_mtime if (OUT / RUNS[m][0]).exists() else 0,
                reverse=True)
            for m in modes:
                f = OUT / RUNS[m][0]
                if f.exists():
                    rep = json.loads(f.read_text(encoding="utf-8"))
                    return self._json({"mode": m, "file": f.name, "has_key": _has_key(),
                                       "available": [x for x in RUNS if (OUT / RUNS[x][0]).exists()],
                                       "saved_at": f.stat().st_mtime, "report": rep})
            return self._json({"mode": None, "has_key": _has_key(), "available": [], "report": None})
        if url.path == "/api/status":
            now = STATE["finished"] or time.time()
            return self._json({**STATE, "elapsed": round(now - STATE["started"], 1) if STATE["started"] else 0})
        if url.path == "/api/doc":
            p = _doc_index().get(q.get("id", ""))
            if p is None:
                return self._json({"error": "unknown document"}, 404)
            d = load(p)
            return self._json({"doc_id": d.doc_id, "path": str(p.relative_to(ROOT)).replace("\\", "/"),
                               "lines": d.lines, "pages": d.pages})
        if url.path.startswith("/out/"):
            p = (OUT / unquote(url.path[len("/out/"):])).resolve()
            return self._file(p, download=True) if OUT in p.parents else self._json({"error": "bad path"}, 400)
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        url = urlparse(self.path)
        if url.path != "/api/run":
            return self._json({"error": "not found"}, 404)
        mode = (parse_qs(url.query).get("mode") or ["simulated"])[0]
        if mode not in RUNS:
            return self._json({"error": "unknown mode"}, 400)
        if mode == "live" and not _has_key():
            return self._json({"error": "No API key. Add ANTHROPIC_API_KEY to .env and restart."}, 400)
        if not LOCK.acquire(blocking=False):
            return self._json({"error": "A run is already in progress."}, 409)
        STATE.update(running=True, mode=mode, lines=[], started=time.time(), finished=None, ok=None, error=None)
        threading.Thread(target=_worker, args=(mode,), daemon=True).start()
        self._json({"started": True, "mode": mode}, 202)

    def log_message(self, *a):
        pass


def main():
    port = int(os.environ.get("PORT", "8000"))
    print(f"Amber Procure on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
