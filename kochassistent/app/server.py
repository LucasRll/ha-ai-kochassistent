"""Kochassistent – HTTP-Server für die Home-Assistant-App (Ingress)."""

import json
import logging
import mimetypes
import os
import contextlib
import hashlib
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cook
import homeassistant as ha
import openfoodfacts
from ingredients import BUILTIN
from claude import ClaudeError
from tandoor import Tandoor, TandoorError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("kochassistent")

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
STATIC_DIR = Path(__file__).parent / "static"
PORT = int(os.environ.get("PORT", "8099"))
# Ingress-Gateway von Home Assistant; lokal zusätzlich localhost für Tests
ALLOWED_CLIENTS = {"172.30.32.2", "127.0.0.1", "::1"}
MAX_BODY = 200_000

mimetypes.add_type("application/wasm", ".wasm")  # nötig für WebAssembly.instantiateStreaming
mimetypes.add_type("text/javascript", ".js")

DEFAULTS = {
    "api_key": "",
    "model": "claude-sonnet-5-5",
    "suggestion_count": 4,
    "max_web_searches": 3,
    "pantry_basics": "Salz, Pfeffer, Pflanzenöl, Wasser, Zucker, gängige getrocknete Gewürze",
    "recipe_web_search": False,
    "tandoor_url": "",
    "tandoor_token": "",
    "tandoor_keyword": "KI-Vorschlag",
    "shopping_list": "",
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


def get_tandoor(settings: dict):
    url = (settings.get("tandoor_url") or "").strip()
    token = (settings.get("tandoor_token") or "").strip()
    if not url or not token:
        return None
    if "://" not in url:
        url = "http://" + url
    try:
        return Tandoor(url, token, settings.get("tandoor_keyword") or "")
    except ValueError as err:
        log.error("%s", err)
        return None


def have_names(settings: dict, pantry: list[str]) -> list[str]:
    basics = [b.strip() for b in (settings.get("pantry_basics") or "").split(",") if b.strip()]
    return pantry + basics


class RecipeCache:
    """Merkt sich ausführliche Rezepte 7 Tage lang, damit sie nicht neu bei Claude bezahlt werden."""

    TTL_S = 7 * 24 * 3600
    MAX_ENTRIES = 300

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.entries: dict = {}
        try:
            self.entries = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            pass
        except ValueError:
            log.error("%s ist beschädigt, starte mit leerem Cache", path)

    @staticmethod
    def key(suggestion: dict, servings: int, mode: str, model: str) -> str:
        raw = "|".join([str(suggestion.get("title", "")).strip().casefold(),
                        str(suggestion.get("source_url", "")).strip(), str(servings), mode, model])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def _prune(self):
        now = time.time()
        self.entries = {k: v for k, v in self.entries.items() if now - v["created"] < self.TTL_S}
        if len(self.entries) > self.MAX_ENTRIES:
            newest = sorted(self.entries.items(), key=lambda kv: kv[1]["created"], reverse=True)
            self.entries = dict(newest[:self.MAX_ENTRIES])

    def get(self, key: str):
        with self.lock:
            entry = self.entries.get(key)
            if entry and time.time() - entry["created"] < self.TTL_S:
                return entry
            return None

    def put(self, key: str, recipe: dict):
        with self.lock:
            self._prune()
            self.entries[key] = {"created": time.time(), "recipe": recipe}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.entries, ensure_ascii=False), "utf-8")
            tmp.replace(self.path)


def mark_cached(suggestions: list, servings: int, mode: str, model: str) -> list:
    """Ergänzt bei jedem Vorschlag, ob das ausführliche Rezept schon im Cache liegt."""
    return [{**sg, "cached": CACHE.get(RecipeCache.key(sg, servings, mode, model)) is not None}
            for sg in suggestions or []]


def refresh_have(recipe: dict, names: list[str]) -> dict:
    """Markiert Zutaten neu als vorhanden/kaufen, weil sich der Vorrat seit dem Cachen geändert haben kann."""
    lowered = [n.casefold().strip() for n in names if n.strip()]
    out = dict(recipe)
    out["ingredients"] = []
    for ing in recipe.get("ingredients") or []:
        n = str(ing.get("name", "")).split("(")[0].strip().casefold()
        have = any(h in n or (n and n in h) for h in lowered)
        out["ingredients"].append({**ing, "have": have})
    return out


class Store:
    """Speichert Vorrat und letzte Vorschläge als JSON-Datei in /data."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.pantry_items: list[dict] = []
        self.last_result: dict | None = None
        self.usage_history: dict[str, int] = {}
        try:
            raw = json.loads(path.read_text("utf-8"))
            if isinstance(raw, dict):
                self.pantry_items = [p for p in raw.get("pantry") or [] if isinstance(p, dict) and p.get("name")]
                self.last_result = raw.get("last") if isinstance(raw.get("last"), dict) else None
                self.usage_history = {str(k): int(v) for k, v in (raw.get("history") or {}).items()
                                      if isinstance(v, int)}
        except FileNotFoundError:
            pass
        except ValueError:
            log.error("%s ist beschädigt, starte mit leerem Vorrat", path)

    HISTORY_LIMIT = 500

    def _save(self):
        data = {"pantry": self.pantry_items, "last": self.last_result, "history": self.usage_history}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(self.path)

    def pantry(self) -> list[dict]:
        with self.lock:
            return list(self.pantry_items)

    def pantry_names(self) -> list[str]:
        return [p["name"] for p in self.pantry()]

    def add(self, names: list[str]) -> list[dict]:
        with self.lock:
            existing = {p["name"].casefold() for p in self.pantry_items}
            for raw_name in names:
                name = " ".join(raw_name.split())[:80]
                if name and name.casefold() not in existing:
                    self.pantry_items.append({"id": uuid.uuid4().hex[:8], "name": name})
                    existing.add(name.casefold())
                    self.usage_history[name] = self.usage_history.get(name, 0) + 1
            if len(self.usage_history) > self.HISTORY_LIMIT:
                # Selten genutzte Einträge zuerst verwerfen
                keep = sorted(self.usage_history.items(), key=lambda kv: kv[1], reverse=True)
                self.usage_history = dict(keep[:self.HISTORY_LIMIT])
            self.pantry_items.sort(key=lambda p: p["name"].casefold())
            self._save()
            return list(self.pantry_items)

    def history(self) -> dict[str, int]:
        with self.lock:
            return dict(self.usage_history)

    def remove(self, item_id: str | None) -> list[dict]:
        with self.lock:
            self.pantry_items = [] if item_id is None else [p for p in self.pantry_items if p["id"] != item_id]
            self._save()
            return list(self.pantry_items)

    def last(self) -> dict | None:
        with self.lock:
            return self.last_result

    def set_last(self, value: dict):
        with self.lock:
            self.last_result = value
            self._save()


_FOOD_CACHE: dict = {}
_FOOD_CACHE_LOCK = threading.Lock()


def tandoor_foods(client, query: str) -> list[str]:
    """Tandoor-Lebensmittel zur Eingabe, 10 Minuten zwischengespeichert. Fehler werden ignoriert."""
    key = query.casefold()
    with _FOOD_CACHE_LOCK:
        hit = _FOOD_CACHE.get(key)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
    try:
        names = client.food_names(query)
    except TandoorError:
        names = []
    with _FOOD_CACHE_LOCK:
        if len(_FOOD_CACHE) > 500:
            _FOOD_CACHE.clear()
        _FOOD_CACHE[key] = (time.time(), names)
    return names


def suggest_ingredients(query: str, pantry: list[str], history: dict, tandoor_names: list[str],
                        limit: int = 8) -> list[dict]:
    q = query.strip().casefold()
    if not q:
        return []
    in_pantry = {p.casefold() for p in pantry}

    def rank(name: str):
        n = name.casefold()
        if n.startswith(q):
            return 0
        if any(word.startswith(q) for word in n.replace("-", " ").replace("(", " ").split()):
            return 1
        if q in n:
            return 2
        return None

    candidates = {}
    sources = ([(n, "history", -c) for n, c in history.items()]
               + [(n, "tandoor", 0) for n in tandoor_names]
               + [(n, "builtin", 0) for n in BUILTIN])
    source_order = {"history": 0, "tandoor": 1, "builtin": 2}
    for name, source, weight in sources:
        key = name.casefold()
        if key in in_pantry or key in candidates:
            continue
        r = rank(name)
        if r is None:
            continue
        candidates[key] = (r, source_order[source], weight, len(name), name, source)
    ordered = sorted(candidates.values(), key=lambda c: (c[0], c[1], c[2], c[3], c[4].casefold()))
    return [{"name": c[4], "source": c[5]} for c in ordered[:limit]]


DATA_DIR.mkdir(parents=True, exist_ok=True)
STORE = Store(DATA_DIR / "kochassistent.json")
CACHE = RecipeCache(DATA_DIR / "recipe_cache.json")


SECURITY_HEADERS = {
    # Nur eigene Skripte/Styles, Einbettung nur in Home Assistant (gleiche Herkunft über Ingress)
    # 'wasm-unsafe-eval' erlaubt nur das Kompilieren von WebAssembly (Barcode-Erkennung), kein eval()
    "Content-Security-Policy": ("default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; "
                                "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; base-uri 'none'; "
                                "form-action 'self'; frame-ancestors 'self'"),
    # Kamera nur für diese App (Barcode-Scanner), Mikrofon und Standort gar nicht
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
    "X-Content-Type-Options": "nosniff",
    # Die Ingress-URL enthält ein Sitzungs-Token; es soll nicht an externe Seiten weitergegeben werden
    "Referrer-Policy": "no-referrer",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "Kochassistent"
    sys_version = ""  # Python-Version nicht im Server-Header verraten
    timeout = 30  # Sekunden für das Lesen einer Anfrage (nicht für die Claude-Antwortzeit)

    def log_message(self, format, *args):
        log.debug("%s - %s", self.client_address[0], format % args)

    def end_headers(self):
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()

    def _handle(self, route):
        """Führt eine Route aus und beantwortet unerwartete Fehler mit JSON statt die Verbindung abzubrechen."""
        if not self._allowed():
            return
        try:
            route(urlparse(self.path).path)
        except (BrokenPipeError, ConnectionResetError):
            log.debug("Verbindung vom Client geschlossen")
        except Exception:  # letzte Schutzschicht, Details landen im Protokoll
            log.exception("Unerwarteter Fehler bei %s %s", self.command, self.path)
            with contextlib.suppress(OSError):
                self._error("Interner Fehler in der App. Details stehen im Protokoll.", 500)

    def do_GET(self):
        self._handle(self._route_get)

    def do_POST(self):
        self._handle(self._route_post)

    def do_DELETE(self):
        self._handle(self._route_delete)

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
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Ungültige Anfrage") from None
        if length < 0:
            raise ValueError("Ungültige Anfrage")
        if length > MAX_BODY:
            raise ValueError("Anfrage zu groß")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            raise ValueError("Ungültige Anfrage") from None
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
        # Fremdbibliotheken ändern sich nur mit einem App-Update, die eigenen Dateien sofort
        self.send_header("Cache-Control", "public, max-age=604800" if rel.startswith("vendor/") else "no-cache")
        self.end_headers()
        self.wfile.write(body)

    # ---------- Routen ----------
    def _route_get(self, path: str):
        if path in ("/", "/index.html"):
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if path == "/api/status":
            s = load_settings()
            return self._json({"configured": bool(s.get("api_key")), "model": s.get("model"),
                               "basics": s.get("pantry_basics"), "tandoor": get_tandoor(s) is not None,
                               "shopping": bool((s.get("shopping_list") or "").strip()) and ha.available()})
        if path == "/api/pantry":
            return self._json({"pantry": STORE.pantry()})
        if path.startswith("/api/barcode/"):
            try:
                return self._json(openfoodfacts.lookup(path.rsplit("/", 1)[-1]))
            except openfoodfacts.OpenFoodFactsError as err:
                return self._error(str(err), 502)
        if path == "/api/ingredients":
            query = (parse_qs(urlparse(self.path).query).get("q") or [""])[0][:60]
            settings = load_settings()
            client = get_tandoor(settings)
            remote = tandoor_foods(client, query) if client and len(query.strip()) >= 2 else []
            return self._json({"suggestions": suggest_ingredients(query, STORE.pantry_names(),
                                                                  STORE.history(), remote)})
        if path == "/api/last":
            last = STORE.last()
            if last and last.get("suggestions"):
                prefs = self._prefs(last.get("prefs") or {})
                last = {**last, "suggestions": mark_cached(last["suggestions"], prefs["servings"],
                                                           prefs["mode"], load_settings()["model"])}
            return self._json({"last": last})
        if path.startswith("/api/tandoor/recipe/"):
            settings = load_settings()
            client = get_tandoor(settings)
            if not client:
                return self._error("Tandoor ist nicht eingerichtet")
            try:
                recipe_id = int(path.rsplit("/", 1)[-1])
                return self._json({"recipe": client.get_recipe(recipe_id, have_names(settings, STORE.pantry_names()))})
            except ValueError:
                return self._error("Ungültige Rezept-ID")
            except TandoorError as err:
                return self._error(str(err), 502)
        return self.send_error(404)

    def _route_post(self, path: str):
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
            avoid = [str(a)[:120] for a in body.get("avoid") or [] if str(a).strip()][:10]
            try:
                result = cook.suggest(load_settings(), STORE.pantry_names(), **prefs, avoid=avoid)
            except ClaudeError as err:
                return self._error(str(err), 502)
            STORE.set_last({"prefs": prefs, "suggestions": result["suggestions"]})
            result["suggestions"] = mark_cached(result["suggestions"], prefs["servings"], prefs["mode"],
                                                load_settings()["model"])
            return self._json(result)

        if path == "/api/recipe":
            suggestion = body.get("suggestion")
            if not isinstance(suggestion, dict) or not suggestion.get("title"):
                return self._error("Kein Gericht ausgewählt")
            prefs = self._prefs(body)
            settings = load_settings()
            key = RecipeCache.key(suggestion, prefs["servings"], prefs["mode"], settings["model"])
            cached = None if body.get("refresh") else CACHE.get(key)
            if cached:
                recipe = refresh_have(cached["recipe"], have_names(settings, STORE.pantry_names()))
                return self._json({"recipe": recipe, "cached_at": int(cached["created"]), "usage": None})
            try:
                result = cook.recipe(settings, suggestion, STORE.pantry_names(),
                                     prefs["servings"], prefs["mode"])
            except ClaudeError as err:
                return self._error(str(err), 502)
            CACHE.put(key, result["recipe"])
            return self._json({**result, "cached_at": None})

        if path == "/api/tandoor/search":
            client = get_tandoor(load_settings())
            if not client:
                return self._json({"recipes": []})
            prefs = self._prefs(body)
            minutes = None if prefs["time_limit"] == "any" else int(prefs["time_limit"])
            try:
                recipes = client.search(STORE.pantry_names(), minutes, kind=prefs["kind"], taste=prefs["taste"])
                return self._json({"recipes": recipes})
            except TandoorError as err:
                return self._error(str(err), 502)

        if path == "/api/shopping":
            entity = (load_settings().get("shopping_list") or "").strip()
            if not entity or not ha.available():
                return self._error("Keine Einkaufsliste eingestellt")
            items = [i for i in body.get("items") or [] if isinstance(i, dict)][:50]
            if not items:
                return self._error("Keine fehlenden Zutaten")
            try:
                result = ha.add_to_list(entity, items, str(body.get("recipe_title") or "")[:120])
            except ha.HomeAssistantError as err:
                return self._error(str(err), 502)
            return self._json(result)

        if path == "/api/tandoor/save":
            client = get_tandoor(load_settings())
            if not client:
                return self._error("Tandoor ist nicht eingerichtet")
            to_save = body.get("recipe")
            if not isinstance(to_save, dict):
                return self._error("Kein Rezept übergeben")
            try:
                return self._json(client.save(to_save, str(body.get("description") or "")))
            except TandoorError as err:
                return self._error(str(err), 502)

        return self.send_error(404)

    def _route_delete(self, path: str):
        if path == "/api/pantry":
            return self._json({"pantry": STORE.remove(None)})
        if path.startswith("/api/pantry/"):
            return self._json({"pantry": STORE.remove(path.rsplit("/", 1)[-1])})
        return self.send_error(404)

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
        kind = str(body.get("kind", "any"))
        if kind not in cook.KIND_TEXT:
            kind = "any"
        taste = str(body.get("taste", "any"))
        if taste not in cook.TASTE_TEXT:
            taste = "any"
        return {"time_limit": time_limit, "servings": servings, "mode": mode, "kind": kind, "taste": taste}


def main():
    settings = load_settings()
    log.info("Kochassistent startet auf Port %s (Modell: %s, API-Key %s, Tandoor %s)", PORT, settings["model"],
             "vorhanden" if settings.get("api_key") else "FEHLT",
             settings.get("tandoor_url") if get_tandoor(settings) else "aus")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
