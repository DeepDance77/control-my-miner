# Miner-Schnittstelle (AxeOS)

ControlMyMiner spricht die HTTP-Schnittstelle von AxeOS (ESP-Miner) an. Sie hat **kein Passwort**.

| Zweck | Aufruf |
|---|---|
| Werte lesen | `GET /api/system/info` |
| Einstellungen schreiben | `PATCH /api/system` mit JSON |
| Neustart | `POST /api/system/restart` |

## Regeln in ControlMyMiner

- **Nur bekannte Felder schreiben:** Es werden nur Felder geschickt, die der Miner in `/api/system/info` selbst meldet. Ausnahme sind Pool-Passwörter, die AxeOS nie zurückgibt. So bekommt eine Firmware keine Felder, die sie nicht kennt.
- **Nachprüfen:** Nach jedem Schreiben liest ControlMyMiner die Werte neu. Hat der Miner etwas nicht übernommen, steht das rot im Protokoll, und es gibt keinen Neustart.
- **Pools wirken nach einem Neustart:** Pool-Felder werden im Flash gespeichert. Ein Neustart ist nur nötig, wenn Pools geändert wurden.
- **Server statt Browser:** Befehle schickt der Server. AxeOS prüft seit 2.5.0 die Herkunft von Browser-Anfragen.
- **Keine Geheimnisse speichern:** WLAN-Name, WLAN-Passwort und alle Felder mit „pass“, „key“ oder „token“ im Namen werden vor dem Speichern entfernt.

## Benutzte Felder

| Feld | Bedeutung |
|---|---|
| `stratumURL`, `stratumPort`, `stratumUser`, `stratumPassword` | Hauptpool |
| `fallbackStratumURL`, `fallbackStratumPort`, `fallbackStratumUser`, `fallbackStratumPassword` | Fallback |
| `stratumTLS`, `fallbackStratumTLS` | TLS, nur wenn der Miner das Feld meldet |
| `isUsingFallbackStratum` | welcher Pool gerade aktiv ist |
| `frequency` (MHz), `coreVoltage` (mV), `overclockEnabled` | Abstimmung |
| `hashRate` (GH/s), `temp`, `vrTemp`, `power`, `sharesAccepted`, `sharesRejected`, `bestDiff`, `uptimeSeconds` | Messwerte |
| `ASICModel`, `asicCount`, `boardVersion`, `version`, `hostname` | Gerät |

## Noch an echten Geräten zu prüfen

Die Feldnamen stammen aus öffentlichen Beschreibungen von AxeOS. **An den Geräten des Projekts ist noch nichts gemessen.** Offen sind:

1. **Bitaxe Gamma 601:** Ausgabe von `/api/system/info`, Verhalten bei leerem Fallback, ob Frequenz und Spannung sofort wirken.
2. **NerdQAxe++:** Feldnamen für Dual-Pool (Pool-Modus, Pool-Balance). Die kommen in Version 0.2.
3. **Schutzgrenzen:** Die Vorschläge je ASIC (`backend/cmm/service.py`, `LIMIT_DEFAULTS`) sind Annahmen.
4. **Antminer:** haben eine eigene Schnittstelle und werden später ergänzt.
