"""Kochassistent – HTTP-Server für die Home-Assistant-App (Ingress)."""

import json
import logging
import mimetypes
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import cook
from claude import ClaudeError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("kochassistent")

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC_DIR = Path(__file__).parent / "static"
PORT = int(os.environ.get("PORT", "8099"))
# Ingress-Gateway von Home Assistant; lokal zusätzlich localhost für Tests
ALLOWED_CLIENTS = {"172.30.32.2", "127.0.0.1", "::1"}
MAX_BODY = 200_000

DEFAULTS = {
    "api_key": "",
    "model": "claude-sonnet-5-5",
    "suggestion_count": 4,
    "max_web_searches": 3,
    "pantry_basics": "Salz, Pfeffer, Pflanzenöl, Wasser, Zucker, gängige getrocknete Gewürze",
    "recipe_web_search": False,
}


def load_settings() -> dict:
    settings = dict(DEFAULTS)
    try:
        settings.update(json.loads((DATA_DIR / "options.json").read_text("utf-8")))
    except FileNotFoundError:
        log.warning("options.json nicht gefunden, nutze Standardwerte")
    except ValueError:
        log.error("options.json ist kein gültiges JSON")
    return settings


class Store:
    """Speichert Vorrat und letzte Vorschläge als JSON-Datei in /data."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.data = {"pantry": [], "last": None}
        try:
            self.data.update(json.loads(path.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except ValueError:
            log.error("%s ist beschädigt, starte mit leerem Vorrat", path)

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(self.path)

    def pantry(self) -> list[dict]:
        with self.lock:
            return list(self.data["pantry"])

    def pantry_names(self) -> list[str]:
        return [p["name"] for p in self.pantry()]

    def add(self, names: list[str]) -> list[dict]:
        with self.lock:
            existing = {p["name"].casefold() for p in self.data["pantry"]}
            for name in names:
                name = " ".join(name.split())[:80]
                if name and name.casefold() not in existing:
                    self.data["pantry"].append({"id": uuid.uuid4().hex[:8], "name": name})
                    existing.add(name.casefold())
            self.data["pantry"].sort(key=lambda p: p["name"].casefold())
            self._save()
            return list(self.data["pantry"])

    def remove(self, item_id: str | None) -> list[dict]:
        with self.lock:
            self.data["pantry"] = [] if item_id is None else \
                [p for p in self.data["pantry"] if p["id"] != item_id]
            self._save()
            return list(self.data["pantry"])

    def last(self):
        with self.lock:
            return self.data.get("last")

    def set_last(self, value):
        with self.lock:
            self.data["last"] = value
            self._save()


DATA_DIR.mkdir(parents=True, exist_ok=True)
STORE = Store(DATA_DIR / "kochassistent.json")


class Handler(BaseHTTPRequestHandler):
    server_version = "Kochassistent/0.1"

    def log_message(self, fmt, *args):
        log.debug("%s - %s", self.client_address[0], fmt % args)

    # ---------- Hilfsfunktionen ----------
    def _allowed(self) -> bool:
        if os.environ.get("ALLOW_ALL_CLIENTS") == "1" or self.client_address[0] in ALLOWED_CLIENTS:
            return True
        self.send_error(403)
        return False

    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message, status=400):
        self._json({"error": message}, status)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("Anfrage zu groß")
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("Ungültige Anfrage")
        return data

    def _static(self, rel: str):
        target = (STATIC_DIR / rel).resolve()
        if STATIC_DIR.resolve() not in target.parents or not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    # ---------- Routen ----------
    def do_GET(self):
        if not self._allowed():
            return
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if path == "/api/status":
            s = load_settings()
            return self._json({"configured": bool(s.get("api_key")), "model": s.get("model"),
                               "basics": s.get("pantry_basics")})
        if path == "/api/pantry":
            return self._json({"pantry": STORE.pantry()})
        if path == "/api/last":
            return self._json({"last": STORE.last()})
        self.send_error(404)

    def do_POST(self):
        if not self._allowed():
            return
        path = urlparse(self.path).path
        try:
            body = self._body()
        except ValueError as err:
            return self._error(str(err) or "Ungültige Anfrage")

        if path == "/api/pantry":
            raw = str(body.get("name", ""))
            names = [n.strip() for n in raw.replace(";", ",").split(",")]
            return self._json({"pantry": STORE.add([n for n in names if n])})

        if path == "/api/suggestions":
            prefs = self._prefs(body)
            try:
                result = cook.suggest(load_settings(), STORE.pantry_names(), **prefs)
            except ClaudeError as err:
                return self._error(str(err), 502)
            STORE.set_last({"prefs": prefs, "suggestions": result["suggestions"]})
            return self._json(result)

        if path == "/api/recipe":
            suggestion = body.get("suggestion")
            if not isinstance(suggestion, dict) or not suggestion.get("title"):
                return self._error("Kein Gericht ausgewählt")
            prefs = self._prefs(body)
            try:
                result = cook.recipe(load_settings(), suggestion, STORE.pantry_names(),
                                     prefs["servings"], prefs["mode"])
            except ClaudeError as err:
                return self._error(str(err), 502)
            return self._json(result)

        self.send_error(404)

    def do_DELETE(self):
        if not self._allowed():
            return
        path = urlparse(self.path).path
        if path == "/api/pantry":
            return self._json({"pantry": STORE.remove(None)})
        if path.startswith("/api/pantry/"):
            return self._json({"pantry": STORE.remove(path.rsplit("/", 1)[-1])})
        self.send_error(404)

    @staticmethod
    def _prefs(body: dict) -> dict:
        time_limit = str(body.get("time", "any"))
        if time_limit not in cook.TIME_TEXT:
            time_limit = "any"
        try:
            servings = max(1, min(12, int(body.get("servings", 2))))
        except (TypeError, ValueError):
            servings = 2
        mode = "buy" if body.get("mode") == "buy" else "pantry"
        return {"time_limit": time_limit, "servings": servings, "mode": mode}


def main():
    settings = load_settings()
    log.info("Kochassistent startet auf Port %s (Modell: %s, API-Key %s)", PORT, settings["model"],
             "vorhanden" if settings.get("api_key") else "FEHLT")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
