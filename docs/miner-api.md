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

## Firmware-Profile (gemessen und aus dem Quellcode)

| Profil | Erkannt an | Pools schreiben | Neustart nötig |
|---|---|---|---|
| `esp-pools` (ESP-Miner ab 2.15, Gamma 601 mit v2.15.4-LAN) | `pools` ist ein Array mit `id` | `PATCH /api/system` mit `{"pools":[{id, …}]}`. Der Eintrag wird ganz ersetzt, fehlende Felder bekommen Standardwerte. ControlMyMiner schickt deshalb den bisherigen Eintrag mit den Änderungen. `stratumPassword: "*****"` behält das alte Passwort. `stratumUser` darf nicht leer sein, also kein leerer Fallback. Ein ungültiges Feld lässt die ganze Anfrage scheitern (HTTP 400). Welche Einträge Haupt- und Fallback-Pool sind, sagen `primaryPoolIndex` und `secondaryPoolIndex`. | ja |
| `nerdqaxe` (NerdQAxe-Firmware von shufps, NerdQAxe++ mit v1.1.2) | `stratum.poolMode` vorhanden | flache Felder wie oben. Ja/Nein-Felder (`stratumTLS`, `flipscreen` …) nur als JSON-Boolean, Zahlen nur ganzzahlig, sonst still ignoriert. | nein, die Firmware verbindet sich neu |
| `flat` (ältere ESP-Miner) | sonst | flache Felder | ja |

**Dual-Pool (NerdQAxe):** `PATCH /api/v2/settings` mit `{"poolMode": 0|1, "poolBalance": 0..100}`. 0 = Failover, 1 = Dual-Pool. `poolBalance` ist der Anteil des Hauptpools in Prozent, der Fallback-Eintrag bekommt den Rest. Gelesen wird aus `stratum.poolMode` (gespeichert) und `stratum.activePoolMode` (läuft). Der Modus wird beim Start gewählt, ein Wechsel braucht also einen Neustart. Die Aufteilung wirkt sofort. `PATCH /api/system` speichert `poolBalance` nur, solange Dual-Pool schon läuft, deshalb nimmt ControlMyMiner den v2-Weg.

**OTP:** Ist am NerdQAxe OTP/2FA aktiv (`otp: true`), lehnt er Änderungen ohne Code ab (HTTP 401). ControlMyMiner meldet das; OTP-Codes unterstützt es nicht.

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

Die Lese-Ausgaben beider Geräte liegen in `tests/fixtures/` (ohne WLAN-Name). **Auto-Tune hat auf einem NerdQAxe++ und einem Bitaxe Gamma 601 Frequenz und Spannung geschrieben (vom Entwickler erprobt). Nicht bestätigt ist dagegen alles andere, was ControlMyMiner an den Geräten ändert.** Offen sind:

1. **Gamma:** ob neue Pools nach dem Neustart wirklich aktiv sind, ob Frequenz und Spannung sofort wirken.
2. **NerdQAxe++:** Dual-Pool-Wechsel und Aufteilung am Gerät.
3. **Schutzgrenzen:** Die Temperatur-Vorschläge sind Annahmen.
4. **Antminer:** haben eine eigene Schnittstelle und werden später ergänzt.
