import { CONTACT_URL, DONATIONS } from "../lib/donate.ts";
import { CopyButton, Panel } from "../ui.tsx";
import { tr } from "../lib/i18n.ts";

export function ProjectView(_: { arg: string | null }) {
  return (
    <>
      <Panel title={tr("Warum es ControlMyMiner gibt")}>
        <p>{tr("Jeder Miner hat seine eigene Oberfläche, und wer mehrere hat, klickt sich von IP zu IP. ControlMyMiner bringt alle an einen Ort: Pools per Knopf wechseln, Setups sichern und vergleichen, aus der Ferne übertakten, mit Schutzgrenzen.")}</p>
        <p>{tr("Es passt zu den DeepDance Solo-Pools: Trag deine eigenen Pools in die Bibliothek ein, und deine Miner minen direkt bei dir zu Hause, ohne Gebühren.")}</p>
      </Panel>
      <Panel title={tr("Dein eigenes Netz, kurze Wege")}>
        <p>{tr("ControlMyMiner läuft auf deinem eigenen Gerät im Heimnetz, zum Beispiel einem Raspberry Pi mit CoinNodeOS, Umbrel oder 5tratumOS. Es gibt keinen Cloud-Dienst und kein Konto.")}</p>
      </Panel>
      <Panel title={tr("Immer kostenlos")}>
        <p>{tr("ControlMyMiner ist kostenlos und wird kostenlos aktualisiert. Bei Fragen melde dich gern direkt bei mir:")} <a href={CONTACT_URL} target="_blank" rel="noopener noreferrer">github.com/DeepDance77</a>.</p>
      </Panel>
      <Panel title={tr("Freiwillig unterstützen")}>
        <p>{tr("Wenn dir das Projekt gefällt, freue ich mich über eine Spende. Sie ist freiwillig und nirgends Voraussetzung.")}</p>
        <ul className="donate-list">
          {DONATIONS.map((d) => <li key={d.coin} className="donate-item" data-coin={d.coin}><strong>{d.coin}</strong> <code className="addr">{d.full}</code> <CopyButton text={d.full} label={tr("Kopieren")} /></li>)}
        </ul>
      </Panel>
    </>
  );
}
