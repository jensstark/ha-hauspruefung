# Hausprüfung

Home-Assistant-Integration, die jede Nacht (und auf Knopfdruck) den Zustand der Installation prüft
und einen strukturierten Bericht liefert – für Menschen als Sensor, für Claude/Skripte als Dienst
mit Antwortdaten. Dazu ein Raum-Lagebericht auf Basis der Hausplan-Karte.

## Prüfungen

| Bereich | Prüfung |
|---|---|
| Entitäten/Geräte | nicht verfügbar seit ≥ X min (pro Gerät gebündelt), verwaiste Entitäten, Batterie unter Schwelle, Problem-/Rauch-/Leck-/Gas-Sensoren an |
| Automationen/Skripte | nicht verfügbar, Verweise auf fehlende oder deaktivierte Entitäten, Läufe mit Fehler in 24 h (aus den Traces) |
| Integrationen | Einträge nicht geladen (Fehler/Wiederholung), langsamer Start, offene Reparaturen, offene Updates |
| System | ERROR/CRITICAL im Log (24 h), Alter der letzten automatischen Sicherung, Datenbankgröße, häufigste Schreiber (24 h) |

Jeder Befund hat `check`, `category`, `severity` (`error`/`warning`/`info`), `title`, `subject`,
`details` und `new` (seit dem vorigen Lauf neu). Schlägt eine Prüfung selbst fehl (z. B. weil sich
eine interne HA-Schnittstelle geändert hat), steht sie unter `failed_checks`; der Rest läuft weiter.

## Reparaturen

Fehler und Warnungen (außer schwachen Batterien und Reparaturen, die andere Integrationen schon
melden) sowie alle behebbaren Befunde erscheinen unter **Einstellungen → Reparaturen**. Behebbar mit
Bestätigung: verwaiste Entitäten löschen (nicht umkehrbar), hängende Integration neu laden. Ist ein
Befund weg, verschwindet sein Eintrag beim nächsten Lauf.

## Entitäten

- `sensor.hausprufung_befunde` – Anzahl, Attribute: Zählung nach Schwere/Bereich, die ersten 50 Befunde
- `sensor.hausprufung_neue_befunde`
- `sensor.hausprufung_letzte_prufung`
- `button.hausprufung_jetzt_prufen`

## Dienste

```yaml
action: hauspruefung.get_report      # letzter Bericht, ohne neu zu prüfen
data:
  severity: [error, warning]         # optional
  category: [entities]               # optional
  only_new: false
response_variable: bericht
```

`hauspruefung.run` prüft sofort (Antwort optional). `hauspruefung.room_report` liefert je Raum die
Geräte mit Hauptentität, Zustand, Messwerten und Auffälligkeiten:

```yaml
action: hauspruefung.room_report
data:
  floor: keller        # Ebenen-ID oder -Name, optional
  room: Werkstatt      # Raumname, Raum-ID oder Bereich, optional
  only_issues: true
response_variable: lage
```

Quelle ist der Schlüssel `hausplan` im Dashboard `hausplan-daten` (einstellbar). Fehlt es, werden
HA-Bereiche und Ebenen verwendet.

## Einstellungen

Uhrzeit (Standard 04:30), Batterie-Schwelle, Mindestdauer „nicht verfügbar“, Schwelle „langsamer
Start“, Ausnahmen (Muster mit `*`/`?` gegen entity_id, Gerätename, Domain, Logger), optionaler
Benachrichtigungsdienst für neue Befunde, Dashboard der Hausplan-Daten.

## Installation

Marketplace (HACS) → Benutzerdefinierte Repositories → dieses Repo, Typ Integration.
Danach Einstellungen → Geräte & Dienste → Integration hinzufügen → „Hausprüfung“.

---

*English:* Daily health report for Home Assistant (unavailable entities, failing automations,
integrations, logs, backups, recorder) exposed as sensors and response-returning actions, plus a
per-room status report based on the Hausplan card or HA areas. MIT licensed.
