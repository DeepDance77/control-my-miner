"""Warn- und Haftungstext von Auto-Tune (Deutsch und Englisch). Die deutsche Fassung ist massgeblich.

Dieselben Texte stehen in README.md und LICENSE; ein Test (tests/test_autotune.py) prueft, dass sie nicht auseinanderlaufen.
Aendert sich der Text, muss TEXT_VERSION erhoeht werden: dann muss jeder Nutzer neu zustimmen.
Keine anwaltliche Pruefung (Wunsch des Betreibers).
"""
from __future__ import annotations

import re

TEXT_VERSION = "1"

DE = {
    "title": "⚠ Warnung – Nutzung auf eigene Gefahr",
    "paragraphs": [
        "Auto-Tune verändert Frequenz und Kernspannung deines Miners über die Herstellervorgaben hinaus. Das kann zu "
        "Überhitzung, dauerhaften Schäden an Chip, Spannungsregler oder Netzteil, zu Bränden sowie zum Verlust von Garantie "
        "und Gewährleistung führen.",
        "Trotz eingebauter Schutzfunktionen kann ein Schaden nicht ausgeschlossen werden. Betreibe den Miner während des "
        "Tunings nicht unbeaufsichtigt, nur auf nicht brennbarem Untergrund und mit funktionierendem Rauchmelder im Raum.",
        "Die Software wird unentgeltlich und ohne Gewähr bereitgestellt. Die Haftung des Entwicklers ist ausgeschlossen, "
        "soweit gesetzlich zulässig. Ausgenommen sind Vorsatz, grobe Fahrlässigkeit, Schäden an Leben, Körper oder "
        "Gesundheit sowie zwingende gesetzliche Haftung.",
    ],
    "checkbox": "Ich habe die Risiken verstanden und nutze Auto-Tune ausschließlich auf eigene Gefahr.",
    "type_prompt": "Tippe EIGENE GEFAHR, um fortzufahren.",
    "phrase": "EIGENE GEFAHR",
    "precedence": "Bei Abweichungen zwischen der deutschen und der englischen Fassung ist die deutsche Fassung maßgeblich.",
    "expert_title": "⚠ Expertenmodus",
    "expert_text": "Im Expertenmodus reichen die Bereiche für Frequenz und Spannung über die Standard-Grenzen hinaus. Das Risiko "
                   "von Schäden an Chip, Spannungsregler und Netzteil steigt deutlich. Die Grenzen für Temperatur und "
                   "Leistung werden dadurch nicht gelockert.",
    "expert_prompt": "Tippe EXPERTENMODUS, um den Expertenmodus für diesen Lauf freizuschalten.",
    "expert_phrase": "EXPERTENMODUS",
}

EN = {
    "title": "⚠ Warning – Use at your own risk",
    "paragraphs": [
        "Auto-Tune changes your miner's frequency and core voltage beyond the manufacturer's specifications. This can cause "
        "overheating, permanent damage to the chip, voltage regulator or power supply, fire, and loss of warranty.",
        "Despite built-in safety features, damage cannot be ruled out. Do not leave the miner unattended during tuning. Only "
        "run it on a non-flammable surface, with a working smoke detector in the room.",
        "This software is provided free of charge and without any warranty. The developer's liability is excluded to the "
        "extent permitted by law. This does not apply to intent, gross negligence, injury to life, body or health, or "
        "mandatory statutory liability.",
    ],
    "checkbox": "I understand the risks and use Auto-Tune solely at my own risk.",
    "type_prompt": "Type AT MY OWN RISK to continue.",
    "phrase": "AT MY OWN RISK",
    "precedence": "In case of discrepancies between the German and English versions, the German version shall prevail.",
    "expert_title": "⚠ Expert mode",
    "expert_text": "In expert mode the frequency and voltage ranges reach beyond the standard limits. The risk of damage to the chip, "
                   "voltage regulator and power supply rises considerably. The temperature and power limits are not relaxed.",
    "expert_prompt": "Type EXPERT MODE to unlock expert mode for this run.",
    "expert_phrase": "EXPERT MODE",
}
TEXTS = {"de": DE, "en": EN}


def norm(s: object) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().upper()


def phrase_ok(lang: str, typed: object, expert: bool = False) -> bool:
    t = TEXTS.get(lang)
    return bool(t) and norm(typed) == norm(t["expert_phrase" if expert else "phrase"])


def markdown_block() -> str:
    """Der Text so, wie er in README.md und LICENSE steht (beide Sprachen untereinander)."""
    out = []
    for lang in ("de", "en"):
        t = TEXTS[lang]
        out.append(f"**{t['title']}**\n")
        out.extend(f"{p}\n" for p in t["paragraphs"])
        out.append(f"☐ {t['checkbox']}\n")
        out.append(f"{t['precedence']}\n")
    return "\n".join(out).strip() + "\n"
