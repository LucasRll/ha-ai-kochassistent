"""Zugriff auf Home Assistant über den Supervisor-Proxy (homeassistant_api: true)."""

import json
import logging
import os
import re
import urllib.error
import urllib.request

log = logging.getLogger("kochassistent.homeassistant")

API_BASE = os.environ.get("HA_API_URL", "http://supervisor/core/api").rstrip("/")
TIMEOUT_S = 15


class HomeAssistantError(Exception):
    """Fehler mit anzeigbarer Meldung."""


def _token() -> str:
    return os.environ.get("SUPERVISOR_TOKEN", "")


def available() -> bool:
    return bool(_token())


def _call(path: str, body: dict) -> dict | list | None:
    req = urllib.request.Request(  # noqa: S310 - feste interne Supervisor-URL
        f"{API_BASE}{path}",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - feste interne URL
            text = resp.read().decode("utf-8")
            return json.loads(text) if text else None
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")[:300]
        log.error("Home Assistant %s -> %s: %s", path, err.code, detail)
        raise HomeAssistantError(f"Home Assistant hat die Anfrage abgelehnt ({err.code}). {detail}") from None
    except TimeoutError:
        raise HomeAssistantError("Home Assistant antwortet nicht rechtzeitig.") from None
    except ValueError:
        raise HomeAssistantError("Home Assistant hat eine unerwartete Antwort geschickt.") from None
    except urllib.error.URLError as err:
        log.error("Home Assistant nicht erreichbar: %s", err.reason)
        raise HomeAssistantError("Home Assistant ist nicht erreichbar.") from None


def base_name(name: str) -> str:
    """'Kokosmilch (fettreduziert)' -> 'kokosmilch' zum Vergleichen."""
    name = re.sub(r"\([^)]*\)", "", name)
    return " ".join(name.split()).casefold()


def open_items(entity_id: str) -> list[str]:
    data = _call("/services/todo/get_items?return_response", {"entity_id": entity_id, "status": "needs_action"})
    response = (data or {}).get("service_response", {}) if isinstance(data, dict) else {}
    items = (response.get(entity_id) or {}).get("items") or []
    return [str(i.get("summary", "")) for i in items if isinstance(i, dict)]


def add_to_list(entity_id: str, items: list[dict], recipe_title: str) -> dict:
    """Fügt fehlende Zutaten hinzu und überspringt, was schon offen auf der Liste steht."""
    if not entity_id.startswith("todo."):
        raise HomeAssistantError("Die eingestellte Liste muss eine To-do-Entität sein (todo.…).")
    existing = {base_name(s) for s in open_items(entity_id)}

    added, skipped = [], []
    for item in items:
        raw = str(item.get("name", "")).strip()
        if not raw:
            continue
        name = re.sub(r"\s*\([^)]*\)\s*", " ", raw).strip()
        note = ", ".join(m.strip() for m in re.findall(r"\(([^)]*)\)", raw) if m.strip())
        key = base_name(name)
        if key in existing:
            skipped.append(name)
            continue
        amount = str(item.get("amount", "") or "").strip()
        summary = f"{name} ({amount})" if amount else name
        description = f"Für: {recipe_title}" + (f" – {note}" if note else "")
        try:
            _call("/services/todo/add_item",
                  {"entity_id": entity_id, "item": summary[:255], "description": description[:500]})
        except HomeAssistantError:
            # Manche Listen (z. B. CalDAV) unterstützen keine Beschreibung
            _call("/services/todo/add_item", {"entity_id": entity_id, "item": summary[:255]})
        existing.add(key)
        added.append(summary)
    return {"added": added, "skipped": skipped}
