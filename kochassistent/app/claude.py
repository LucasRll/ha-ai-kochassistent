"""Schlanke Anbindung an die Claude Messages API (nur Standardbibliothek)."""

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger("kochassistent.claude")

API_BASE = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
API_URL = f"{API_BASE}/v1/messages"
API_VERSION = "2023-06-01"
TIMEOUT_S = 240
MAX_CONTINUATIONS = 4


class ClaudeError(Exception):
    """Fehler mit einer Meldung, die direkt in der App angezeigt werden kann."""


def _friendly_error(status: int, message: str) -> str:
    low = message.lower()
    if status == 401:
        return "Der API-Key ist ungültig. Bitte in den Einstellungen der App prüfen."
    if status == 403:
        return "Der API-Key hat keine Berechtigung für diese Anfrage."
    if "credit balance" in low or "billing" in low:
        return "Das Guthaben in der Claude Console ist aufgebraucht. Bitte aufladen."
    if status == 404 and "model" in low:
        return "Das eingestellte Modell gibt es nicht. Bitte in den Einstellungen der App prüfen."
    if status == 429:
        return "Zu viele Anfragen oder Ausgabenlimit erreicht. Bitte kurz warten."
    if status in (500, 502, 503, 529):
        return "Claude ist gerade überlastet. Bitte in einer Minute nochmal versuchen."
    return f"Fehler von der Claude API ({status}): {message[:200]}"


def _post(payload: dict, api_key: str) -> dict:
    req = urllib.request.Request(  # noqa: S310 - feste https-URL der Claude API
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": API_VERSION,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 - feste https-URL
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")
        try:
            message = json.loads(body)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = body
        log.error("Claude API %s: %s", err.code, message)
        raise ClaudeError(_friendly_error(err.code, message)) from None
    except TimeoutError:
        raise ClaudeError("Claude hat zu lange gebraucht. Bitte nochmal versuchen.") from None
    except ValueError:
        log.exception("Antwort der Claude API ist kein gültiges JSON")
        raise ClaudeError("Die Claude API hat eine unerwartete Antwort geschickt. Bitte nochmal versuchen.") from None
    except urllib.error.URLError as err:
        log.error("Claude API nicht erreichbar: %s", err.reason)
        raise ClaudeError("Die Claude API ist nicht erreichbar. Besteht eine Internetverbindung?") from None


def ask(api_key: str, model: str, system: str, prompt: str,
        max_tokens: int = 8000, web_searches: int = 0) -> tuple[str, dict]:
    """Stellt eine Anfrage und gibt (gesamter Antworttext, Nutzungsdaten) zurück.

    Mit web_searches > 0 darf Claude das Websuche-Werkzeug so oft nutzen.
    Längere Recherchen können mit stop_reason "pause_turn" unterbrochen werden;
    dann wird die Unterhaltung automatisch fortgesetzt.
    """
    if not api_key:
        raise ClaudeError("Es ist noch kein API-Key eingetragen. Bitte in den Einstellungen der App ergänzen.")

    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    payload: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "system": system, "messages": messages}
    if web_searches > 0:
        payload["tools"] = [{
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": web_searches,
            "user_location": {"type": "approximate", "country": "DE", "timezone": "Europe/Berlin"},
        }]

    texts: list[str] = []
    usage = {"input_tokens": 0, "output_tokens": 0, "web_searches": 0}

    for _ in range(MAX_CONTINUATIONS):
        data = _post(payload, api_key)
        u = data.get("usage") or {}
        usage["input_tokens"] += u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) \
            + u.get("cache_creation_input_tokens", 0)
        usage["output_tokens"] += u.get("output_tokens", 0)
        usage["web_searches"] += (u.get("server_tool_use") or {}).get("web_search_requests", 0)

        content = data.get("content") or []
        texts.extend(b.get("text", "") for b in content if b.get("type") == "text")

        if data.get("stop_reason") == "pause_turn":
            messages.append({"role": "assistant", "content": content})
            continue
        if data.get("stop_reason") == "max_tokens":
            log.warning("Antwort wurde wegen max_tokens abgeschnitten")
        break

    log.info("Nutzung: %s", usage)
    return "".join(texts), usage


def extract_json(text: str, required_key: str) -> dict | None:
    """Sucht das letzte JSON-Objekt im Text, das required_key enthält."""
    decoder = json.JSONDecoder()
    found = None
    idx = text.find("{")
    while idx != -1:
        try:
            obj, end = decoder.raw_decode(text, idx)
            if isinstance(obj, dict) and required_key in obj:
                found = obj
            idx = text.find("{", end)
        except ValueError:
            idx = text.find("{", idx + 1)
    return found
