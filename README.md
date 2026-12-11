<p align="right"><img src="frontend/public/favicon.svg" width="96" alt="DeepDance ControlMyMiner"></p>

# ControlMyMiner

Miner-Steuerung für Bitaxe und NerdQAxe im Heimnetz, als App für CoinNodeOS, Umbrel und 5tratumOS.

## Funktionsübersicht
- **Miner finden und anzeigen:** per IP-Adresse hinzufügen oder das Heimnetz durchsuchen lassen. Live-Werte: Hashrate, Temperatur, Leistung, Effizienz (J/TH), Shares, bester Diff, aktiver Pool, Frequenz und Spannung.
- **Pool-Bibliothek:** Jeden Pool einmal anlegen, dann pro Miner oder für mehrere Miner auf einmal Hauptpool und Fallback per Knopf setzen. Die Auszahladresse wird geprüft (BTC, BCH, DGB, eCash, Peercoin). BCH2 und andere Coins werden nicht geprüft, das zeigt die App an.
- **Setups:** alle Einstellungen eines Miners als Schnappschuss sichern, vergleichen (Setup gegen jetzt, Miner gegen Miner) und wiederherstellen.
- **Übertakten aus der Ferne:** Frequenz und Kernspannung mit Schutzgrenzen. Liegen Temperatur, Spannungsregler-Temperatur oder Leistung zweimal hintereinander über der Grenze, setzt ControlMyMiner die Originalwerte zurück.
- **NerdQAxe++ Dual-Pool:** Failover oder Dual-Pool, Aufteilung der Hashrate in Prozent auf Haupt- und Fallback-Pool.
- **Änderungsprotokoll:** Jede Änderung steht mit vorher und nachher im Protokoll. Nach jedem Schreiben wird geprüft, ob der Miner die Werte übernommen hat.
- Oberfläche im DeepDance-Stil, Deutsch und Englisch.

## Status: in Entwicklung (0.2.0)
Getestet gegen **Nachbauten** (`scripts/fake_miner.py`), die auf den echten Ausgaben eines Bitaxe Gamma 601 (ESP-Miner v2.15.4-LAN) und eines NerdQAxe++ (v1.1.2) beruhen und deren Schreibregeln aus dem Firmware-Quellcode nachbilden. **Nicht gelaufen:** Schreiben auf die echten Geräte, Raspberry Pi, Umbrel, 5tratumOS. Die Vorschläge für Schutzgrenzen sind Annahmen. Übertakten kann Hardware beschädigen. Offene Punkte: [`docs/miner-api.md`](docs/miner-api.md).

## Geplant
- **Als Nächstes:** Mischpool-Verteiler mit den Betriebsarten *Fest*, *Zeitplan* und *Mischen*, damit auch ein Bitaxe Gamma auf mehrere Coins verteilt rechnen kann. Antminer-Anbindung.

## Installation
- **Umbrel / CoinNodeOS / 5tratumOS:** über den Store `deepdance-solo-pools-store`. Das Dashboard läuft auf Port **8786**.
- **Docker:** `docker run -d -p 8786:8786 -v cmm-data:/data ghcr.io/deepdance77/control-my-miner:latest`, dann `http://<IP>:8786`.
- **Ohne Docker:** Frontend bauen (`cd frontend && npm install && node build.mjs`), dann `cd backend && DATA_DIR=./data FRONTEND_DIR=../frontend/dist python3 -m cmm`. Nur Python-Standardbibliothek, ab Python 3.11.

## Sicherheit
Das Dashboard hat **kein Passwort**, die AxeOS-Schnittstelle der Miner auch nicht. Betreibe beides nur im Heimnetz und gib Port 8786 nie ins Internet frei. Für unterwegs nimm ein VPN wie Tailscale. Das Dashboard antwortet nur auf Namen aus dem Heimnetz (IP-Adressen, `*.local`, Namen ohne Punkt, `*.ts.net`). Weitere Namen erlaubt `ALLOWED_HOSTS`. Anfragen fremder Webseiten werden abgelehnt.

## Entwickeln
```
python3 -m unittest discover -s tests                 # Backend, mit nachgebauten Minern
cd frontend && npm install && npm run typecheck && npm test && node build.mjs
python3 scripts/fake_miner.py --port 8091 --model gamma   # Test-Miner zum Ausprobieren
```

## Lizenz
PolyForm Strict 1.0.0, siehe [`LICENSE`](LICENSE). Kein Code aus AxeBench, 5tratMux oder anderen Fremdprojekten.

## Spenden
Freiwillig: BTC `bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw` · DGB `DAzY8UGC1uKqAYuzVCrgYgkekutP6PtRhh` · BCH `qr8t5jaywy4zqus7kvrvxltxxhxjldg35cdlq47hyh`
