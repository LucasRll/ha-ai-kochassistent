"""Kochassistent – HTTP-Server für die Home-Assistant-App (Ingress)."""

import json
import logging
import mimetypes
import os
import hashlib
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import cook
import homeassistant as ha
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
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    return Tandoor(url, token, settings.get("tandoor_keyword") or "")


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
        self.data = {"pantry": [], "last": None, "history": {}}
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
                    history = self.data.setdefault("history", {})
                    history[name] = history.get(name, 0) + 1
            self.data["pantry"].sort(key=lambda p: p["name"].casefold())
            self._save()
            return list(self.data["pantry"])

    def history(self) -> dict:
        with self.lock:
            return dict(self.data.get("history") or {})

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


class Handler(BaseHTTPRequestHandler):
    server_version = "Kochassistent/0.2"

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
                               "basics": s.get("pantry_basics"), "tandoor": get_tandoor(s) is not None,
                               "shopping": bool((s.get("shopping_list") or "").strip()) and ha.available()})
        if path == "/api/pantry":
            return self._json({"pantry": STORE.pantry()})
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
                prefs = last.get("prefs") or {}
                last = {**last, "suggestions": mark_cached(last["suggestions"], int(prefs.get("servings", 2)),
                                                           prefs.get("mode", "pantry"), load_settings()["model"])}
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
                return self._json({"recipes": client.search(STORE.pantry_names(), minutes,
                                                             kind=prefs["kind"], taste=prefs["taste"])})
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
            recipe = body.get("recipe")
            if not isinstance(recipe, dict):
                return self._error("Kein Rezept übergeben")
            try:
                return self._json(client.save(recipe, str(body.get("description") or "")))
            except TandoorError as err:
                return self._error(str(err), 502)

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
