# Kochassistent

## Einrichtung

1. Unter **Konfiguration** den Claude API-Key eintragen (aus der Claude Console, beginnt mit `sk-ant-`).
2. Die App starten und **In Seitenleiste anzeigen** aktivieren.

## Tandoor (optional)

Trage unter **Konfiguration** die Tandoor-Adresse (z. B. `http://192.168.1.50:8002`) und einen API-Token ein. Den Token erzeugst du in Tandoor unter Einstellungen → API, mit der Berechtigung „read write“. Danach die App neu starten.

## Einkaufsliste (optional)

Trage unter **Konfiguration** bei „Einkaufsliste“ die Entitäts-ID einer To-do-Liste ein, z. B. `todo.einkaufsliste`. In der Kochansicht erscheint dann ein Button, der fehlende Zutaten auf diese Liste setzt.

## Barcode-Scanner

Neben dem Eingabefeld im Vorrat öffnet der Scan-Knopf die Kamera. Halte den Barcode in den Rahmen. Der Produktname aus Open Food Facts landet im Eingabefeld, dort kannst du ihn kürzen und mit + hinzufügen.

- Die Kamera funktioniert nur, wenn Home Assistant über **https** geöffnet ist (z. B. über Nabu Casa). Über `http://…` blockiert der Browser sie.
- Nicht jedes Produkt ist in Open Food Facts. Dann den Namen einfach selbst eintippen.
- Der Vegan-Hinweis stammt aus den Daten von Open Food Facts und kann unvollständig sein.

## Bedienung

1. Unter **Vorrat** die vorhandenen Zutaten eintragen. Beim Tippen erscheinen Vorschläge, die du antippen kannst. Mehrere Zutaten kannst du mit Komma trennen.
2. Unter **Wünsche** Art (Kochen, Backen, Kalt), Geschmack (herzhaft, süß), Zeitaufwand, Portionen und „Nur Vorrat“ oder „Zukaufen ok“ auswählen.
3. **Ideen holen** antippen. Claude recherchiert dann 20–60 Sekunden.
4. Ein Gericht antippen, um das vollständige Rezept zu öffnen. Erledigte Schritte kannst du antippen, dann werden sie abgehakt.

## Kosten

Jede Anfrage nach Vorschlägen nutzt die Claude API mit Websuche, das sind etwa 10–15 Cent. Ein Detailrezept kostet etwa 1–3 Cent.
Am besten setzt du in der Claude Console ein Ausgabenlimit.

## Fehler

Meldungen der App erscheinen direkt in der Oberfläche. Details stehen im **Protokoll** der App.
