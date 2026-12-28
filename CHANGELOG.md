# Changelog

## 0.3.10
- **Neuer Coin Bitcoin SV (BSV):** Name „Bitcoin SV Solo Pool“, Stratum-Port 9886 und Dashboard 8794 werden automatisch eingetragen, die Auszahladresse lässt sich aus der Pool-App holen. Adressen: nur `1…`/`3…` (Base58). **Bitcoin-SV-Adressen sehen aus wie Bitcoin-Adressen; die Prüfung kann sie nicht unterscheiden.** Per Test geprüft; nicht mit einem echten Bitcoin-SV-Pool.

## 0.3.9
- **Neuer Coin Deutsche eMark (DEM):** Name „Deutsche eMark Solo Pool“, Stratum-Port 9885 und Dashboard 8793 werden automatisch eingetragen, die Auszahladresse lässt sich aus der Pool-App holen. eMark-Adressen beginnen mit `N` oder `D` (Base58, Versionsbytes 53 und 30, laut Quellcode von eMark v2.1.1.0); Bech32/CashAddr gibt es dort nicht. Die Adress-Prüfung wurde im CI des Pool-Repos gegen `validateaddress` einer echten eMark-Node abgeglichen; mit ControlMyMiner selbst wurde sie nicht an einem echten Miner erprobt.

## 0.3.8
- **Neuer Coin Cheetahcoin (CHTA):** Name „Cheetahcoin Solo Pool“, Stratum-Port 9884 und Dashboard 8791 werden automatisch eingetragen, die Auszahladresse lässt sich aus der Pool-App holen. Cheetahcoin-Adressen beginnen mit `C` oder `3` (Base58, Versionsbytes 28 und 5, laut Quellcode von Cheetahcoin v2.5.0); Bech32/CashAddr gibt es dort nicht. Die Adress-Prüfung wurde gegen `validateaddress` einer echten Cheetahcoin-Node im Test des Pool-Repos abgeglichen; mit ControlMyMiner selbst wurde sie nicht an einem echten Miner erprobt.

## 0.3.7
- Die laufende Version steht jetzt ganz oben in den Einstellungen (vorher ganz unten), damit man nach einem Update sofort sieht, ob die neue Version läuft.

## 0.3.6
- Hinweistexte angepasst: Auto-Tune wurde vom Entwickler an einem NerdQAxe++ und einem Bitaxe Gamma 601 erprobt (zufriedenstellend). Nicht geprüft sind andere Modelle, Firmware-Stände und Aufbauten; die Schutzgrenzen bleiben Annahmen. Der Risikohinweis vor dem ersten Start (Text und Version 1) ist unverändert, eine neue Zustimmung ist nicht nötig.

## 0.3.5
- Auto-Tune: **Läufe einzeln löschen** direkt in der Lauf-Liste („Löschen“ je Zeile) und „Alle beendeten Läufe löschen“.
- Auto-Tune: **Weitere Ergebnisse zur Auswahl.** Zusätzlich zum Sieger nach Punkten (wird wie bisher übernommen) zeigt ein beendeter Lauf die beste Hashrate im unteren Leistungsdrittel („wenig Watt“) und im mittleren Drittel („mittlere Wattzahl“). „Übernehmen“ fährt den Miner in kleinen Schritten dorthin, misst kurz nach und stellt sonst die vorherigen Werte wieder her. Punkte ohne Dauertest sind nur kurz gemessen und so gekennzeichnet. Nur gegen den simulierten Miner getestet.

## 0.3.4
- Auto-Tune: Laufende Läufe zeigen ihre Statistik (Fortschritt, aktuelle Werte, Heatmap, Kurve, Protokoll) jetzt automatisch ganz oben, ohne dass man den Lauf erst anklicken oder scrollen muss.

## 0.3.3
- Auto-Tune: **Normalmodus begrenzt die Leistung auf die Werksgrenze der Firmware** (beim NerdQAxe++ 100 W), auch wenn im Miner-Tab mehr gespeichert ist. Nur im Expertenmodus lässt sich die Leistung darüber einstellen („Leistung bis (W)“) oder die schon gespeicherte höhere Grenze nutzen.

## 0.3.2
- Auto-Tune: Felder **Leistung von/bis (W)**. „bis“ ist die Schutzgrenze für den Lauf; liegt sie über der bisherigen Grenze (z. B. 100 W beim NerdQAxe++), braucht es den Expertenmodus, und der Wert wird wie im Miner-Tab als Schutzgrenze gespeichert (damit Schutzwache und Wächter dieselbe Grenze nutzen). „von“: Einstellungen mit weniger Leistung werden nicht als Ergebnis gewählt. Nicht an echten Geräten getestet.

## 0.3.1
- Auto-Tune: Die Felder für Frequenz und Spannung „von … bis“ sind jetzt immer sichtbar (vorher in einem eingeklappten Bereich versteckt).

## 0.3.0
- **Neu: Auto-Tune** (Tab „Auto-Tune“). Sucht für Bitaxe Gamma, NerdQAxe++ und andere AxeOS-Miner mit einem Klick die beste Einstellung aus Frequenz und Core-Spannung. Ziele: effizient, maximal, ausgewogen oder Watt-Limit. Ablauf: erkennen, sichern, Startpunkt messen, Grobsuche, Feinsuche, Dauertest der drei Besten (30 bis 60 Minuten), Ergebnis übernehmen. Mehrere Miner laufen parallel. Danach zeigt die Oberfläche Heatmap und Effizienzkurve; ein Wächter regelt bei Hitze nach.
- **Schutz:** harte Grenzen je ASIC, nie darüber (Expertenmodus hebt nur Frequenz- und Spannungs-Obergrenze, nie Temperatur oder Leistung). Schritte höchstens 25 MHz / 25 mV. Abbruch und Rücksetzen bei Chip- oder Regler-Temperatur, Leistung, Fehlerrate, Firmware-Sicherheitsmodus oder fremder Änderung. Nach einem Verbindungsverlust versucht ControlMyMiner 15 Minuten lang, die Originalwerte zurückzuschreiben, auch nach einem Neustart der App. Rettungsanleitung in der Oberfläche.
- **Haftung:** Vor dem ersten Start steht ein Risikohinweis (DE/EN). Zustimmen geht nur mit Häkchen und Eingabe von „EIGENE GEFAHR“ bzw. „AT MY OWN RISK“; Zeitpunkt und Version werden gespeichert. Der Text steht gleich in README und LICENSE, die deutsche Fassung gilt.
- Neue Protokoll-Einträge für Auto-Tune. Mehr dazu in `docs/auto-tune.md`.

**Nicht getestet:** nichts davon an echten Geräten. Getestet ist Auto-Tune nur gegen einen Nachbau eines Miners mit erfundener Physik. Die Grenzen je ASIC sind Annahmen. Bei den ersten Läufen daneben bleiben.

## 0.2.3
- **Neuer Coin Fractal Bitcoin (FB):** Name „Fractal Bitcoin Solo Pool“, Stratum-Port 9883 und Dashboard 8788 werden automatisch eingetragen, die Auszahladresse lässt sich aus der Pool-App holen. Fractal-Adressen sehen aus wie Bitcoin-Adressen (`1…`, `3…`, `bc1q…`); die Prüfung kann sie nicht von Bitcoin-Adressen unterscheiden.

## 0.2.2

- **Auszahladresse aus der Pool-App holen:** Beim Anlegen eines Pools für einen eigenen Coin gibt es den Knopf „Auszahladresse aus der Pool-App holen“. ControlMyMiner fragt dafür das Dashboard der Pool-App auf der eingetragenen Pool-Adresse ab (Ports 8780 bis 8785 und 8787) und prüft die Adresse für den Coin. Meldungen, wenn die App nicht antwortet, noch keine Adresse hat oder die Adresse nicht zum Coin passt.

Nicht getestet: Abruf zwischen den echten Apps auf dem Pi (aus dem Container von ControlMyMiner heraus). Getestet ist er nur gegen einen Nachbau der Pool-Schnittstelle.

## 0.2.1

- **Eigene Coins werden erkannt:** Wählst du beim Anlegen eines Pools PPC, XEC, DGB, BCH, BCH2, BTC oder BTCS, trägt ControlMyMiner Name (z. B. „DigiByte Solo Pool“) und Port (9876 bis 9882) selbst ein. Eigene Eingaben bleiben erhalten. Die Pool-Adresse ist vorbelegt mit dem Rechner, auf dem ControlMyMiner läuft. Lass sie unverändert, wenn dein Pool dort läuft, sonst ändere sie.
- **Neuer Coin Bitcoin Silver (BTCS):** Adressen `B…`, `3…`, `bs1q…` werden geprüft.
- **Worker automatisch:** Steht im Pool-Benutzer nur die Auszahladresse (ohne „.Name“), hängt ControlMyMiner beim Zuweisen den Namen des jeweiligen Miners als Worker an. Mit „Adresse.Name“ bestimmst du den Worker weiter selbst. Der gespeicherte Pool bleibt unverändert.

Nicht getestet: echte Geräte, Raspberry Pi, Umbrel, 5tratumOS. Die Oberfläche (Frontend) wurde nur im CI getestet, nicht lokal.

## 0.2.0

Abgeglichen mit den echten Ausgaben der Projekt-Geräte (Bitaxe Gamma 601 mit ESP-Miner v2.15.4-LAN, NerdQAxe++ mit v1.1.2) und dem Quellcode beider Firmwares.

- **NerdQAxe++ Dual-Pool:** Failover oder Dual-Pool wählen, Aufteilung in Prozent per Regler. Die Aufteilung wirkt sofort, der Moduswechsel nach einem Neustart.
- **Bitaxe mit ESP-Miner ab 2.15:** Pools werden über das neue Pool-Array geschrieben. Bisherige Pool-Einstellungen bleiben erhalten, das gespeicherte Passwort bleibt unverändert, wenn keins angegeben ist. Ein leerer Fallback ist bei dieser Firmware nicht möglich.
- **NerdQAxe:** Ja/Nein-Felder werden als echte Booleans geschrieben (sonst ignoriert die Firmware sie still). Pool-Änderungen wirken ohne Neustart.
- **Schutzgrenzen:** Vorschläge gehen von Takt und Spannung beim Hinzufügen aus (deine eigene Einstellung bleibt erlaubt) und nutzen die Höchstleistung, die die Firmware nennt. Liegt ein Miner schon über einer Grenze, ist Senken möglich, Erhöhen nicht.
- Anzeige: gefundene Blöcke, Strom in A, Schwierigkeiten kurz (62,8 G).
- Passwörter und WLAN-Name werden auch in verschachtelten Feldern entfernt.
- Fehlermeldungen für abgelehnte Werte (HTTP 400) und aktive OTP/2FA am Miner.

Nicht getestet: echte Geräte (nur Nachbauten nach den echten Daten), Raspberry Pi, Umbrel, 5tratumOS.

## 0.1.0

Erste Version.

- Miner per IP hinzufügen oder im Heimnetz suchen; Live-Werte (Hashrate, Temperatur, Leistung, J/TH, Shares, Pool).
- Pool-Bibliothek mit Prüfung der Auszahladresse (BTC, BCH, DGB, eCash, Peercoin; BCH2 und andere ohne Prüfung).
- Hauptpool und Fallback per Knopf, für einen oder mehrere Miner, mit Nachprüfung und optionalem Neustart.
- Setups sichern, vergleichen (Miner gegen Miner, Setup gegen jetzt) und wiederherstellen.
- Übertakten aus der Ferne mit Schutzgrenzen; Rücksetzen auf die Originalwerte, automatisch bei zweimaliger Überschreitung.
- Änderungsprotokoll mit vorher/nachher.
- Oberfläche im DeepDance-Stil, Deutsch/Englisch; Umbrel-Paket für den Store `deepdance-solo-pools-store`.

Nicht getestet: echte Geräte, Docker-Build, Raspberry Pi, Umbrel und 5tratumOS.
