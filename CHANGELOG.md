# Changelog

## 0.2.0 – 2026-12-13
- Befunde erscheinen unter Einstellungen → Reparaturen: alle Fehler und Warnungen (außer Batterien und
  Reparaturen anderer Integrationen) sowie alle behebbaren Befunde. Behobene Befunde verschwinden beim
  nächsten Lauf; in HA ignorierte Einträge bleiben ignoriert.
- „Beheben“ mit Bestätigung: verwaiste Entitäten aus dem Register löschen, hängende Integration neu laden.

## 0.1.2 – 2026-12-13
- Nach Neustart oder Optionsänderung zeigen die Sensoren sofort den letzten gespeicherten Bericht statt „unbekannt“.
- Fehler beim Entladen behoben („Unable to remove unknown job listener“, trat bei jeder Optionsänderung auf).
- Raum-Lagebericht: Sensor-Hauptentität nach Messart (Temperatur, Leistung, Feuchte …) statt alphabetisch; große Zahlen ohne Exponentialschreibweise.

## 0.1.1 – 2026-12-13
- Verwaiste Entitäten pro Integration gebündelt; Entitäten nicht geladener Einträge ausgelassen
  (der Eintrag selbst wird gemeldet).
- Wetter-/Katastrophenwarnungen (nina, dwd_weather_warnings, meteoalarm) zählen nicht als Problem-Sensor.
- Fehlende `scene.*`-Verweise ignoriert (per `scene.create` zur Laufzeit erzeugt); ausgeschaltete
  Automationen nur noch als Info.
- Raum-Lagebericht: Hauptentität ohne Konfigurations-/Diagnose-Entitäten, verwaiste Entitäten
  ausgelassen, Liste der nicht verfügbaren Entitäten, Messwerte gerundet, Geräte auf einer Wandlinie
  (≤ 0,3 m) dem nächsten Raum zugeordnet.

## 0.1.0 – 2026-12-13
- Erste Fassung: tägliche Prüfung (Entitäten/Geräte, Automationen/Skripte, Integrationen, System),
  Sensoren „Befunde“, „Neue Befunde“, „Letzte Prüfung“, Taste „Jetzt prüfen“,
  Dienste `hauspruefung.run`, `hauspruefung.get_report`, `hauspruefung.room_report`.
