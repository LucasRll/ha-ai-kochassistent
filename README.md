# Kochassistent für Home Assistant

> **Hinweis:** Dieses Projekt ist zu 100 % KI-generiert. Code, Oberfläche und Dokumentation hat Claude (Anthropic) geschrieben. Ein Mensch hat nur Anforderungen formuliert und das Ergebnis getestet.

Eine Home-Assistant-App, die aus eurem Vorrat vegane Gerichte vorschlägt. Die Rezepte recherchiert Claude im Web, und die App zeigt die Kochschritte an. Optional bindet sie Tandoor Recipes an: Die eigene Sammlung wird zuerst durchsucht, und gute Vorschläge lassen sich dort speichern.

## Funktionen

- **Vorrat** pflegen, mit Vorschlägen beim Tippen (bereits genutzte Zutaten, Tandoor-Lebensmittel, eingebaute Liste)
- **Filter:** Art (Kochen, Backen, Kalt), Geschmack (herzhaft, süß), Zeitaufwand, Portionen, nur Vorrat oder Zukauf erlaubt
- **Vorschläge** von Claude mit Websuche: streng vegan, mit Quelle, Zeit, Schwierigkeit und fehlenden Zutaten
- **Kochansicht** mit Zutatenliste (vorhanden oder kaufen), abhakbaren Schritten und Bildschirm, der beim Kochen anbleibt
- **Cache:** ausführliche Rezepte werden 7 Tage gespeichert und kosten beim erneuten Öffnen nichts
- **Tandoor 2.x:** eigene Rezepte passend zum Vorrat finden, Claude-Rezepte mit Schlagwort und Bild speichern
- Hell- und Dunkelmodus, für Handy optimiert, läuft über den Home-Assistant-Ingress (auch per Nabu Casa)

## Voraussetzungen

- Home Assistant OS oder Supervised (Apps werden benötigt)
- Ein API-Key aus der [Claude Console](https://platform.claude.com). Die Abrechnung läuft nach Verbrauch: Eine Vorschlagsrunde mit Websuche kostet etwa 10–15 Cent, ein ausführliches Rezept etwa 1–3 Cent. Am besten setzt du dort ein Ausgabenlimit.
- Optional: Tandoor Recipes 2.x mit einem API-Token (Einstellungen → API, Berechtigung „read write“)

## Installation

1. In Home Assistant: **Einstellungen → Apps → App-Store → ⋮ (oben rechts) → Repositories**, dann `https://github.com/LucasRll/ha-ai-kochassistent` einfügen und hinzufügen.
2. Die Seite neu laden. Unten erscheint **Kochassistent**. Öffnen und **Installieren** wählen (das Bauen dauert beim ersten Mal 1–2 Minuten).
3. Im Tab **Konfiguration** den Claude API-Key eintragen und speichern.
4. Die App **starten** und **In Seitenleiste anzeigen** aktivieren.

## Einstellungen

| Option | Standard | Bedeutung |
|---|---|---|
| Claude API-Key | – | Key aus der Claude Console |
| Modell | `claude-sonnet-5-5` | Claude-Modell |
| Anzahl Vorschläge | 4 | 3–5 Gerichte pro Anfrage |
| Max. Websuchen | 3 | Begrenzt Kosten und Wartezeit |
| Grundvorrat | Salz, Pfeffer, Öl … | Gilt immer als vorhanden |
| Websuche auch beim Rezept | aus | Liest die Originalquelle für das Detailrezept nach |
| Tandoor-Adresse | – | z. B. `http://192.168.1.50:8002`, leer = Tandoor aus |
| Tandoor API-Token | – | Aus Tandoor: Einstellungen → API, Berechtigung „read write“ |
| Tandoor-Schlagwort | `KI-Vorschlag` | Wird an gespeicherte Rezepte gehängt |

## Tandoor

Wenn Tandoor eingerichtet ist, passiert Folgendes:

- **Ideen holen** durchsucht zuerst deine Tandoor-Sammlung nach Rezepten mit möglichst vielen Vorratszutaten („Aus eurer Sammlung“). Claude bekommt diese Treffer mitgeteilt und schlägt dann andere Gerichte vor.
- In der Kochansicht eines Claude-Vorschlags gibt es **In Tandoor speichern**. Das Rezept wird mit Zutaten, Schritten, Quelle, Bild der Quelle (wenn Tandoor eins findet) und dem Schlagwort angelegt. Gibt es schon ein Rezept mit gleichem Namen, wird es nicht doppelt angelegt.

## Aufbau

```
kochassistent/
├── config.yaml          App-Definition (Ingress, Optionen)
├── Dockerfile           Python 3.13 Alpine, keine weiteren Abhängigkeiten
├── translations/        Beschriftung der Optionen (de/en)
└── app/
    ├── server.py        HTTP-Server, REST-API, Speicherung in /data
    ├── cook.py          Prompts, Antwortprüfung
    ├── claude.py        Claude Messages API inkl. Websuche
    ├── tandoor.py       Tandoor-2-API: Suche, Rezept lesen, Speichern
    ├── ingredients.py   Eingebaute Zutatenliste für die Vorschläge
    └── static/          Oberfläche (HTML/CSS/JS)
```

Daten (Vorrat, letzte Vorschläge) liegen in `/data/kochassistent.json`, zwischengespeicherte Rezepte (7 Tage) in `/data/recipe_cache.json`. Beides ist in Home-Assistant-Backups enthalten.
Die App nimmt nur Anfragen über den Home-Assistant-Ingress an. Es wird kein Port nach außen geöffnet, und die API-Keys gelangen nie in den Browser.

## Lizenz

MIT, siehe [LICENSE](LICENSE).
