"""Usługa HTTP udostępniająca wynik (tylko odczyt z PVC). Biblioteka standardowa - bez Flaska.

GET /          - informacja o usłudze i wersji obrazu
GET /healthz   - liveness: proces żyje i odpowiada
GET /readyz    - readiness: magazyn /data jest zamontowany i czytelny
GET /runs      - lista przebiegów z gotowym wynikiem
GET /result    - najnowszy wynik (latest.json); /result?run=<id> - wynik konkretnego przebiegu
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from common import APP_VERSION, DATA_DIR, RUN_ID_RE, handle_sigterm, log, run_dir

PORT = int(os.environ.get("HTTP_PORT", "8080"))


class Handler(BaseHTTPRequestHandler):
    def send_json(self, code, obj):
        body = (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-App-Version", APP_VERSION)
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        try:
            with open(path, encoding="utf-8") as f:
                self.send_json(200, json.load(f))
        except FileNotFoundError:
            self.send_json(404, {"error": "brak wyniku - uruchom pipeline"})

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/healthz":
            return self.send_json(200, {"status": "ok"})
        if url.path == "/readyz":
            ok = os.path.isdir(DATA_DIR) and os.access(DATA_DIR, os.R_OK)
            return self.send_json(200 if ok else 503, {"ready": ok, "data_dir": DATA_DIR})
        if url.path == "/":
            return self.send_json(200, {"service": "pdm-sentiment", "version": APP_VERSION,
                                        "endpoints": ["/result", "/result?run=<id>", "/runs", "/healthz", "/readyz"]})
        if url.path == "/runs":
            base = os.path.join(DATA_DIR, "runs")
            runs = sorted(r for r in (os.listdir(base) if os.path.isdir(base) else [])
                          if os.path.exists(os.path.join(base, r, "result.json")))
            return self.send_json(200, {"runs": runs})
        if url.path == "/result":
            run = parse_qs(url.query).get("run", [None])[0]
            if run is None:
                return self.send_file(os.path.join(DATA_DIR, "latest.json"))
            if not RUN_ID_RE.match(run):  # chroni przed ../ w ścieżce
                return self.send_json(400, {"error": "niepoprawny identyfikator przebiegu"})
            return self.send_file(os.path.join(run_dir(run), "result.json"))
        self.send_json(404, {"error": "nie ma takiej ścieżki"})

    def log_message(self, fmt, *args):
        if not self.path.startswith(("/healthz", "/readyz")):  # nie zaśmiecamy logów sondami
            log(f"{self.address_string()} {fmt % args}")


if __name__ == "__main__":
    handle_sigterm("serwer HTTP")
    log(f"pdm-sentiment {APP_VERSION} nasłuchuje na :{PORT}, dane w {DATA_DIR}")
    ThreadingHTTPServer(("", PORT), Handler).serve_forever()
