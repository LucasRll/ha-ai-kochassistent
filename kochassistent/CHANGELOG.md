# Changelog

## 0.9.0

- Barcode-Scanner mit Live-Kamerabild: Produkt scannen, Name wird aus Open Food Facts ins Eingabefeld übernommen
- Hinweis, wenn ein Produkt laut Open Food Facts nicht oder möglicherweise nicht vegan ist
- Erkennung über die eingebaute Browser-Funktion (z. B. Chrome auf Android) oder die mitgelieferte Bibliothek zxing-wasm (z. B. iPhone); nichts wird von fremden Servern nachgeladen
- Die Kamera braucht eine https-Adresse (z. B. Nabu Casa); über http zeigt die App einen Hinweis

## 0.8.3

- Der Eintrag in der Seitenleiste ist jetzt für alle Home-Assistant-Nutzer sichtbar, nicht nur für Admins (`panel_admin: false`)

## 0.8.2

- App-Icon und Logo für die Anzeige in Home Assistant

## 0.8.1

Code-Review ohne neue Funktionen:

- Sicherheit: Content-Security-Policy, `nosniff` und `Referrer-Policy: no-referrer` (die Ingress-URL enthält ein Sitzungs-Token); externe Links immer mit `noopener noreferrer`; nur http(s)-Links werden angezeigt oder gespeichert
- Tandoor-Adresse muss http:// oder https:// sein; Quell-URLs aus Tandoor werden geprüft
- Robustheit: unerwartete Fehler liefern eine verständliche Meldung statt eines Verbindungsabbruchs; ungültige oder negative Content-Length und kaputtes JSON werden sauber abgewiesen; Lese-Timeout für Anfragen
- Ungültige Zahlen (Portionen, Minuten) führen beim Speichern in Tandoor nicht mehr zu Fehlern
- Oberfläche: Antworten für eine schon verlassene Rezeptansicht werden verworfen (kein falsches Rezept, keine Bildschirmsperre auf der Startseite)
- Barrierefreiheit: Auswahlknöpfe melden ihren Zustand (`aria-pressed`), Fehler und Ladezustände werden Screenreadern angesagt
- JavaScript als ES-Modul, Python ohne Linter-Warnungen (ruff, flake8, mypy)
- Die Verlaufsliste für Zutatenvorschläge ist auf 500 Einträge begrenzt
- Basis-Image auf Python 3.13 / Alpine 3.25 festgelegt, `.dockerignore` ergänzt

## 0.8.0

- Neuer Button „Fehlende Zutaten auf die Einkaufsliste“ in der Kochansicht (auch bei Tandoor-Rezepten)
- Ziel ist eine einstellbare To-do-Liste in Home Assistant (Option „Einkaufsliste“, z. B. todo.einkaufsliste)
- Was schon offen auf der Liste steht, wird nicht doppelt eingetragen. Die Beschreibung des Eintrags nennt das Gericht.
- Die App nutzt dafür die Home-Assistant-API (homeassistant_api)

## 0.7.0

- Eigenes AppArmor-Profil (`apparmor.txt`): Die App darf nur Python ausführen, ihren Code lesen, in /data schreiben und Netzwerkverbindungen aufbauen. Das erhöht die Sicherheitsbewertung in Home Assistant.
- Python schreibt keine Bytecode-Dateien mehr in den App-Ordner

## 0.6.0

- Vorschläge, deren ausführliches Rezept schon geschrieben wurde, zeigen das Symbol „Rezept vorhanden“

## 0.5.0

- Vorschläge beim Eintippen von Zutaten (Autovervollständigung)
- Quellen: bereits genutzte Zutaten (häufigste zuerst), Lebensmittel aus Tandoor, eingebaute Liste mit rund 250 veganen Zutaten
- Auswahl per Antippen oder mit Pfeiltasten und Enter; funktioniert auch hinter einem Komma

## 0.4.0

- Neuer Filter „Art“: Egal, Kochen, Backen, Kalt
- Neuer Filter „Geschmack“: Egal, Herzhaft, Süß
- Backrezepte mit Grammangaben, Ofentemperatur (Ober-/Unterhitze bzw. Umluft), Backzeit und Formgröße
- Hinweis, wenn beim Backen eine knappe Zeit gewählt ist
- Die Tandoor-Suche berücksichtigt Art und Geschmack über Schlagwörter und Rezeptnamen

## 0.3.0

- Ausführliche Rezepte werden 7 Tage zwischengespeichert (gleiches Gericht, gleiche Portionen, gleicher Modus)
- „Vorhanden/kaufen“ wird beim Abruf aus dem Cache neu gegen den aktuellen Vorrat geprüft
- Link „neu erstellen“, um ein Rezept trotzdem frisch von Claude schreiben zu lassen

## 0.2.0

- Tandoor-Anbindung (Version 2.x): eigene Sammlung wird vor Claude durchsucht
- Rezepte lassen sich mit Schlagwort, Quelle und Bild in Tandoor speichern
- Claude vermeidet Gerichte, die schon in der Sammlung gefunden wurden

## 0.1.0

- Erste Version: Vorrat pflegen, vegane Vorschläge mit Websuche, Kochansicht mit abhakbaren Schritten
