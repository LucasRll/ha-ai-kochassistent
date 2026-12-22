"""Produkt-Lookup per Barcode über die freie Datenbank Open Food Facts."""

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("kochassistent.openfoodfacts")

API_URL = os.environ.get("OFF_API_URL", "https://world.openfoodfacts.org") + "/api/v2/product/{code}.json"
FIELDS = ("code,product_name,product_name_de,generic_name,generic_name_de,brands,quantity,"
          "ingredients_analysis_tags,labels_tags")
# Open Food Facts bittet um einen aussagekräftigen User-Agent
USER_AGENT = "Kochassistent-HomeAssistant/0.9 (+https://github.com/LucasRll/ha-ai-kochassistent)"
TIMEOUT_S = 10
CACHE_TTL_S = 24 * 3600
BARCODE_RE = re.compile(r"^\d{8,14}$")

_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


class OpenFoodFactsError(Exception):
    """Fehler mit anzeigbarer Meldung."""


def _vegan_status(product: dict) -> str:
    """vegan | non-vegan | maybe | unknown – laut Zutatenanalyse bzw. Siegeln."""
    tags = set(product.get("ingredients_analysis_tags") or [])
    labels = set(product.get("labels_tags") or [])
    if "en:non-vegan" in tags:
        return "non-vegan"
    if "en:vegan" in tags or "en:vegan" in labels:
        return "vegan"
    if "en:maybe-vegan" in tags:
        return "maybe"
    return "unknown"


def _clean(text) -> str:
    return " ".join(str(text or "").split())[:120]


def lookup(code: str) -> dict:
    """Sucht ein Produkt. Gibt {"found": False} zurück, wenn es nicht in der Datenbank ist."""
    if not BARCODE_RE.match(code):
        raise OpenFoodFactsError("Das ist kein gültiger Barcode.")

    with _cache_lock:
        hit = _cache.get(code)
        if hit and time.time() - hit[0] < CACHE_TTL_S:
            return hit[1]

    req = urllib.request.Request(  # noqa: S310 - feste https-URL, Code nur aus Ziffern
        f"{API_URL.format(code=code)}?fields={FIELDS}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        if err.code == 404:  # API v2 meldet unbekannte Produkte mit 404
            data = {"status": 0}
        else:
            log.error("Open Food Facts %s: %s", code, err.code)
            raise OpenFoodFactsError(f"Open Food Facts ist gerade nicht verfügbar ({err.code}).") from None
    except TimeoutError:
        raise OpenFoodFactsError("Open Food Facts antwortet nicht rechtzeitig.") from None
    except urllib.error.URLError as err:
        log.error("Open Food Facts nicht erreichbar: %s", err.reason)
        raise OpenFoodFactsError("Open Food Facts ist nicht erreichbar.") from None
    except ValueError:
        raise OpenFoodFactsError("Open Food Facts hat eine unerwartete Antwort geschickt.") from None

    product = data.get("product") if isinstance(data, dict) and data.get("status") == 1 else None
    if not isinstance(product, dict):
        result = {"found": False, "code": code}
    else:
        product_name = _clean(product.get("product_name_de") or product.get("product_name"))
        generic = _clean(product.get("generic_name_de") or product.get("generic_name"))
        brand = _clean(str(product.get("brands") or "").split(",")[0])
        result = {
            "found": bool(product_name or generic),
            "code": code,
            # Für den Vorrat ist die allgemeine Bezeichnung ("Kichererbsen") meist besser als der Handelsname
            "suggestion": generic or product_name,
            "product_name": product_name,
            "brand": brand,
            "quantity": _clean(product.get("quantity")),
            "vegan": _vegan_status(product),
        }

    with _cache_lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[code] = (time.time(), result)
    return result
