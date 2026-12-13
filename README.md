# Kochassistent für Home Assistant

Eine Home-Assistant-App, die aus eurem Vorrat vegane Gerichte vorschlägt. Die Rezepte recherchiert Claude im Web, und die App zeigt die Kochschritte an.

## Installation

1. Dieses Repository liegt unter https://github.com/LucasRll/ha-ai-kochassistent (muss öffentlich sein).
2. In Home Assistant: **Einstellungen → Apps → App-Store → ⋮ (oben rechts) → Repositories**, dann die URL des Repos einfügen und hinzufügen.
3. Die Seite neu laden. Unten erscheint **Kochassistent**. Öffnen und **Installieren** wählen (das Bauen dauert beim ersten Mal 1–2 Minuten).
4. Im Tab **Konfiguration** den Claude API-Key eintragen und speichern.
5. Die App **starten** und **In Seitenleiste anzeigen** aktivieren.

## Einstellungen

| Option | Standard | Bedeutung |
|---|---|---|
| Claude API-Key | – | Key aus der Claude Console |
| Modell | `claude-sonnet-5-5` | Claude-Modell |
| Anzahl Vorschläge | 4 | 3–5 Gerichte pro Anfrage |
| Max. Websuchen | 3 | Begrenzt Kosten und Wartezeit |
| Grundvorrat | Salz, Pfeffer, Öl … | Gilt immer als vorhanden |
| Websuche auch beim Rezept | aus | Liest die Originalquelle für das Detailrezept nach |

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
    └── static/          Oberfläche (HTML/CSS/JS)
```

Daten (Vorrat, letzte Vorschläge) liegen in `/data/kochassistent.json` und sind in Home-Assistant-Backups enthalten.
Die App nimmt nur Anfragen über den Home-Assistant-Ingress an. Es wird kein Port nach außen geöffnet.

## Geplant

- Favoriten
- Fehlende Zutaten auf die Einkaufsliste
- Timer pro Kochschritt (die Dauer pro Schritt wird schon geliefert)
