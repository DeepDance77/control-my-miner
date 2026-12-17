# Auto-Tune

Auto-Tune sucht für AxeOS-Miner (Bitaxe Gamma, NerdQAxe++ und kompatible) die beste Kombination aus Frequenz und Core-Spannung. Es nutzt nur die normale AxeOS-Schnittstelle: `GET /api/system/info`, `PATCH /api/system` und bei Bedarf Neustart. Der Code ist eigene Arbeit; bekannte Werkzeuge (Benchmark-Skripte, AxeBench u. a.) dienten höchstens als Anregung, es wurde nichts übernommen.

**Status:** Der Ablauf ist gegen einen Nachbau eines Miners (`tests/simminer.py`) mit erfundener Physik getestet und wurde vom Entwickler an einem NerdQAxe++ und einem Bitaxe Gamma 601 erprobt, mit zufriedenstellendem Ergebnis. Mehr als diese zwei Geräte und einzelne Läufe sind nicht geprüft: andere Modelle, Firmware-Stände, Netzteile, Kühlung und Raumtemperaturen können sich anders verhalten. Alle Grenzen unten bleiben Annahmen. Bei den ersten Läufen daneben bleiben, nicht unbeaufsichtigt laufen lassen.

## Ablauf

1. **Erkennen:** ASIC-Typ, Werksdaten und harte Grenzen. Unbekannte Chips werden nicht getunt.
2. **Sichern:** Setup „Vor Auto-Tune #n“ und die Originalwerte (Frequenz, Spannung, Übertakten) werden gespeichert. „Originalwerte zurück“ im Miner-Tab funktioniert weiter.
3. **Startpunkt messen:** Bezugswert für Hashrate, Leistung und Effizienz.
4. **Grobsuche:** Etwa sechs Spannungsstufen. Je Stufe geht die Frequenz in 25-MHz-Schritten hoch, bis ein Punkt instabil wird oder eine Grenze erreicht ist. Bringt eine höhere Spannung zweimal hintereinander nichts mehr, endet die Suche.
5. **Feinsuche:** ±5 MHz und ±10 mV um die drei besten Punkte.
6. **Dauertest:** Die drei Besten laufen je 30 bis 60 Minuten, in Abschnitten geprüft; die ersten 20 % zählen nicht (Aufwärmen). Wer durchfällt, scheidet aus.
7. **Ergebnis:** Das beste bestandene Ergebnis wird nur übernommen, wenn es mehr als 1 % besser bewertet ist als der Startpunkt. Sonst kommen die Originalwerte zurück.
8. **Wächter** (optional, danach an): siehe unten.

Nach jeder Änderung wird die Einschwingzeit verworfen (gründlich 120 s, schnell 75 s), dann gemessen (120 s bzw. 60 s). Die Firmware übernimmt Frequenz und Spannung sofort ohne Neustart (aus dem Quellcode gelesen, nicht an Geräten geprüft).

## Wann ein Punkt „stabil“ ist

- gemessene Hashrate ≥ 94 % der rechnerischen (Frequenz × Kerne × Chips),
- Fehlerrate der Firmware ≤ 2 %,
- abgelehnte Shares ≤ 5 % (erst ab 20 Shares),
- doppelte Hardware-Nonces ≤ 30 je Messfenster (NerdQAxe),
- keine Temperatur-, Leistungs- oder Firmware-Grenze verletzt.

Ziele: **effizient** (wenig Watt je TH/s), **maximal** (meiste TH/s), **ausgewogen**, **Watt-Limit** (meiste TH/s unter einem Limit). Der Score wird immer relativ zum Startpunkt gerechnet.

## Grenzen (Annahmen)

| ASIC | Werksdaten | Frequenz | Spannung | Expertenmodus bis |
|---|---|---|---|---|
| BM1370 (Gamma, NerdQAxe++) | 525 MHz / 1150 mV | 400–750 MHz | 1000–1300 mV | 800 MHz / 1350 mV |
| BM1368 | 490 MHz / 1166 mV | 400–625 MHz | 1100–1350 mV | 675 MHz / 1400 mV |
| BM1366 | 485 MHz / 1200 mV | 400–625 MHz | 1100–1350 mV | 675 MHz / 1400 mV |
| BM1397 | 425 MHz / 1400 mV | 400–650 MHz | 1100–1450 mV | 700 MHz / 1500 mV |

Grundlage sind die Auswahllisten der Firmware plus kleiner Spielraum. Temperatur, Regler-Temperatur und Leistung nimmt Auto-Tune aus den Schutzgrenzen des Miners (Miner-Tab), höchstens aber 72 °C Chip und 100 °C Regler. Der **Expertenmodus** hebt nur die Frequenz- und Spannungs-Obergrenze, nie Temperatur oder Leistung; er braucht eine eigene Bestätigung („EXPERTENMODUS“ / „EXPERT MODE“).

Die eigenen Originalwerte darfst du immer zurückbekommen, auch wenn sie über diesen Grenzen liegen (dein NerdQAxe++ läuft zum Beispiel ab Werk des Besitzers mit 770 MHz / 1270 mV).

## Schutz

- Schritte höchstens 25 MHz und 25 mV je Schreibvorgang; Reihenfolge: erst Frequenz senken, Spannung erhöhen, Frequenz erhöhen, Spannung senken.
- Nach jeder Messung: Temperatur, Leistung, Firmware-Sicherheitsmodus, fremde Änderung der Werte.
- Wird eine Grenze erreicht, geht der Miner zurück auf den letzten sicheren Punkt und kühlt ab, bevor es weitergeht.
- Verbindungsverlust: dreimal Lesefehler = nicht erreichbar. Danach alle 30 s Rücksetzen versuchen, bis zu 15 Minuten. Auch nach einem Neustart der App (die App holt unterbrochene Läufe beim Start nach).
- Beim Beenden der App (Docker stop) werden laufende Läufe abgebrochen und zurückgesetzt, soweit die Zeit reicht.
- Während eines Laufs sind Takt-Änderung, Neustart, Setup, Pool-Zuweisung und Löschen des Miners gesperrt (Antwort 409).
- Höchstens 8 Läufe gleichzeitig.

## Weitere Ergebnisse zur Auswahl

Neben dem Sieger nach Punkten zeigt jeder beendete Lauf bis zu zwei weitere stabile Einstellungen: die mit der **besten Hashrate im unteren Drittel der gemessenen Leistung** („wenig Watt“) und die mit der **besten Hashrate im mittleren Drittel** („mittlere Wattzahl“). Aus der Auswahl kommt nur, was stabil gemessen wurde; Punkte aus dem Dauertest sind als „Dauertest“, alle anderen als „Kurzmessung“ gekennzeichnet. „Übernehmen“ startet einen kurzen eigenen Lauf: kleine Schritte, Schutzgrenzen wie sonst, danach eine Minute Messung. Ist der Punkt jetzt nicht stabil, kommen die vorherigen Werte zurück. Der Wächter wird auf die neue Frequenz gesetzt.

## Wächter

Prüft alle 30 s die Werte der normalen Abfrage. Zu warm, zu stark oder zu langsam: Frequenz −5 MHz (−10 MHz bei Grenzüberschreitung). Nach 30 Minuten kühl und mindestens 15 Minuten seit der letzten Änderung: +5 MHz, nie über die getestete Frequenz des Ergebnisses, nie auf eine Stufe, die in den letzten 6 Stunden zu warm war. Ändert jemand die Frequenz von Hand, schaltet er sich aus.

## Wenn der Miner nicht mehr antwortet

1. Netzteil abziehen, 10 s warten, abkühlen lassen, wieder einstecken.
2. ControlMyMiner versucht weiter, die Originalwerte zurückzuschreiben.
3. Hat die Firmware wegen Überhitzung abgeschaltet, bleibt der Lüfter oft auf 100 %. Erst abkühlen lassen.
4. Läuft er noch mit hohen Werten: AxeOS-Seite des Miners öffnen und die Originalwerte von Hand eintragen (Lauf-Detail und Protokoll nennen sie).
5. Nicht mehr im WLAN: IP im Router prüfen, sonst Zurücksetzen nach Anleitung der Firmware.
6. Bei Rauch oder Geruch: Strom sofort trennen.

## Haftung

Vor dem ersten Start muss der Risikohinweis (DE/EN) bestätigt werden: Häkchen plus Eingabe von „EIGENE GEFAHR“ / „AT MY OWN RISK“. Zeitpunkt, App-Version, Textversion und Sprache werden gespeichert. Ändert sich der Text, muss neu bestätigt werden. Der Text steht wortgleich in README und LICENSE; die deutsche Fassung gilt. Eine rechtliche Prüfung hat nicht stattgefunden.

## Schnittstelle

`GET /api/autotune`, `POST /api/autotune/ack`, `GET /api/autotune/preview?miner_id=…`, `POST /api/autotune/start`, `GET /api/autotune/runs/{id}`, `POST /api/autotune/runs/{id}/cancel`, `DELETE /api/autotune/runs/{id}`, `PUT /api/miners/{id}/autotune-watch`. Start ohne bestätigten Hinweis wird mit `ack_required` abgelehnt.
