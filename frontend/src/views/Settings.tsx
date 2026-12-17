import { useState } from "react";
import { useApp, useLoad } from "../store.tsx";
import { tr } from "../lib/i18n.ts";
import { Field, Loading, Message, Panel, errorText } from "../ui.tsx";

export function SettingsView(_: { arg: string | null }) {
  const { api, overview } = useApp();
  const s = useLoad((a) => a.settings());
  const [poll, setPoll] = useState<string | null>(null);
  const [note, setNote] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  if (!s.data) return s.error ? <Message tone="bad">{s.error}</Message> : <Loading />;
  const save = async () => {
    try { await api.updateSettings({ poll_seconds: Number(poll ?? s.data?.poll_seconds) }); setNote({ tone: "ok", text: tr("Gespeichert.") }); s.reload(); }
    catch (e) { setNote({ tone: "bad", text: errorText(e) }); }
  };
  return (
    <>
      <Panel title={tr("Version")}>
        <p><strong>ControlMyMiner {overview ? `v${overview.version}` : ""}</strong></p>
        <p className="note">{tr("Das ist die Version, die gerade läuft. Nach einem Update hier prüfen, ob die neue Version wirklich aktiv ist.")}</p>
        <p className="note">{tr("Getestet gegen einen nachgebauten AxeOS-Miner. Auto-Tune wurde zusätzlich an einem NerdQAxe++ und einem Bitaxe Gamma 601 erprobt; andere Geräte und Firmware-Stände sind nicht geprüft.")}</p>
      </Panel>
      <Panel title={tr("Abfrage")}>
        <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
          <Field id="poll" label={tr("Miner abfragen alle … Sekunden")} help={tr("5 bis 300. Die Schutzgrenzen werden bei jeder Abfrage geprüft, deshalb nicht zu groß wählen.")}>
            <input id="poll" type="number" min={5} max={300} value={poll ?? String(s.data.poll_seconds)} onChange={(e) => setPoll(e.target.value)} />
          </Field>
          <button className="btn" type="submit">{tr("Speichern")}</button>
        </form>
        {note ? <div style={{ marginTop: ".8rem" }}><Message tone={note.tone}>{note.text}</Message></div> : null}
      </Panel>
      <Panel title={tr("Sicherheit")}>
        <ul className="plain">
          <li>{tr("Dieses Dashboard hat kein Passwort, die AxeOS-Schnittstelle der Miner auch nicht. Betreibe beides nur im Heimnetz und gib die Ports nie ins Internet frei. Für unterwegs nimm ein VPN wie Tailscale oder WireGuard.")}</li>
          <li>{tr("ControlMyMiner speichert keine privaten Schlüssel, nur Pool-Zugangsdaten (meist Adresse und „x“).")}</li>
          <li>{tr("Befehle an die Miner schickt der Server, nicht dein Browser.")}</li>
        </ul>
      </Panel>
    </>
  );
}
