import { useEffect, useState } from "react";
import { useApp, useLoad } from "../store.tsx";
import { tr } from "../lib/i18n.ts";
import { dateTime, valueText } from "../lib/format.ts";
import type { CompareResult, Snapshot } from "../lib/types.ts";
import { Confirm, Field, Loading, Message, Panel, Table, errorText } from "../ui.tsx";
import { resultNote } from "./Miners.tsx";

type Note = { tone: "ok" | "warn" | "bad" | "info"; text: string } | null;

function Compare({ snaps, initial }: { snaps: Snapshot[]; initial: [string, string] | null }) {
  const { api, overview } = useApp();
  const [a, setA] = useState(initial?.[0] ?? "");
  const [b, setB] = useState(initial?.[1] ?? "");
  const [all, setAll] = useState(false);
  const [res, setRes] = useState<CompareResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (initial) { setA(initial[0]); setB(initial[1]); } }, [initial]);
  useEffect(() => {
    if (!a || !b) { setRes(null); return; }
    api.compare(a, b, all).then((r) => { setRes(r); setErr(null); }, (e) => setErr(errorText(e)));
  }, [api, a, b, all]);
  const options = (
    <>
      <option value="">{tr("bitte wählen")}</option>
      <optgroup label={tr("Miner (jetzt)")}>{(overview?.miners ?? []).map((m) => <option key={`m${m.id}`} value={`miner:${m.id}`}>{m.name}</option>)}</optgroup>
      <optgroup label={tr("Gesicherte Setups")}>{snaps.map((s) => <option key={`s${s.id}`} value={`snap:${s.id}`}>{s.miner_name} · {s.name}</option>)}</optgroup>
    </>
  );
  return (
    <Panel title={tr("Vergleichen")} id="vergleich">
      <div className="grid2">
        <Field id="ca" label="A"><select id="ca" value={a} onChange={(e) => setA(e.target.value)}>{options}</select></Field>
        <Field id="cb" label="B"><select id="cb" value={b} onChange={(e) => setB(e.target.value)}>{options}</select></Field>
      </div>
      <Field id="call" label={tr("Auch Messwerte zeigen (Hashrate, Temperatur …)")} check><input id="call" type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /></Field>
      {err ? <Message tone="bad">{err}</Message> : null}
      {res ? (
        <>
          <p><b>{res.differences === 0 ? tr("Keine Unterschiede.") : tr("{n} Unterschiede, gelb markiert.", { n: res.differences })}</b></p>
          <div className="table-wrap"><table>
            <thead><tr><th>{tr("Feld")}</th><th>{res.a}</th><th>{res.b}</th></tr></thead>
            <tbody>{res.rows.map((r) => <tr key={r.key}><td><code>{r.key}</code></td><td className={r.same ? "" : "diff"}>{valueText(r.a)}</td><td className={r.same ? "" : "diff"}>{valueText(r.b)}</td></tr>)}</tbody>
          </table></div>
        </>
      ) : null}
    </Panel>
  );
}

export function SetupsView(_: { arg: string | null }) {
  const { api, overview, reload } = useApp();
  const snaps = useLoad((x) => x.snapshots(), [], false);
  const [miner, setMiner] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const [restore, setRestore] = useState<Snapshot | null>(null);
  const [target, setTarget] = useState("");
  const [restart, setRestart] = useState(true);
  const [del, setDel] = useState<Snapshot | null>(null);
  const [cmp, setCmp] = useState<[string, string] | null>(null);
  if (!snaps.data) return snaps.error ? <Message tone="bad">{snaps.error}</Message> : <Loading />;
  const miners = overview?.miners ?? [];
  const run = async (fn: () => Promise<Note>) => {
    setBusy(true); setNote(null);
    try { setNote(await fn()); snaps.reload(); await reload(); } catch (e) { setNote({ tone: "bad", text: errorText(e) }); } finally { setBusy(false); }
  };
  return (
    <>
      <Panel title={tr("Setup sichern")}>
        <p className="note">{tr("Ein Setup ist ein Schnappschuss aller Einstellungen eines Miners: Pools, Takt, Spannung, Lüfter, Anzeige. WLAN-Daten und Passwörter werden nicht gespeichert.")}</p>
        <form className="grid2" onSubmit={(e) => { e.preventDefault(); void run(async () => { await api.takeSnapshot(Number(miner), name); setName(""); return { tone: "ok", text: tr("Setup gesichert.") }; }); }}>
          <Field id="smin" label={tr("Miner")}>
            <select id="smin" value={miner} onChange={(e) => setMiner(e.target.value)} required>
              <option value="">{tr("bitte wählen")}</option>{miners.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </Field>
          <Field id="sname" label={tr("Name des Setups")}><input id="sname" type="text" value={name} maxLength={80} placeholder={tr("z. B. Sommer leise")} onChange={(e) => setName(e.target.value)} /></Field>
          <div className="row"><button className="btn" type="submit" disabled={busy || !miner}>{tr("Jetzt sichern")}</button></div>
        </form>
        {note ? <Message tone={note.tone}>{note.text}</Message> : null}
      </Panel>
      <Panel title={tr("Gesicherte Setups")}>
        <Table head={[{ text: tr("Name") }, { text: tr("Miner") }, { text: tr("Gesichert") }, { text: "" }]} empty={tr("Noch keine Setups gesichert.")}
          rows={snaps.data.map((s) => [<b key="n">{s.name}</b>, s.miner_name, dateTime(s.created_at),
            <span key="b" className="row">
              {s.miner_id && miners.some((m) => m.id === s.miner_id) ? <button type="button" className="btn secondary" onClick={() => { setCmp([`snap:${s.id}`, `miner:${s.miner_id}`]); document.getElementById("vergleich")?.scrollIntoView({ behavior: "smooth" }); }}>{tr("Mit jetzt vergleichen")}</button> : null}
              <button type="button" className="btn secondary" onClick={() => { setRestore(s); setTarget(String(s.miner_id ?? "")); }}>{tr("Wiederherstellen")}</button>
              <button type="button" className="btn secondary" onClick={() => setDel(s)}>{tr("Löschen")}</button>
            </span>])} />
      </Panel>
      <Compare snaps={snaps.data} initial={cmp} />
      {restore ? (
        <Confirm title={tr("Setup „{name}“ wiederherstellen?", { name: restore.name })} confirmText={tr("Wiederherstellen")} busy={busy}
          onCancel={() => setRestore(null)}
          onConfirm={() => { const s = restore; setRestore(null); void run(async () => resultNote(await api.restoreSnapshot(s.id, Number(target), restart))); }}>
          <Field id="rtarget" label={tr("Auf welchen Miner?")} help={tr("Auf einen anderen Miner nur, wenn er denselben ASIC hat. Schutzgrenzen gelten auch hier.")}>
            <select id="rtarget" value={target} onChange={(e) => setTarget(e.target.value)}>{miners.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select>
          </Field>
          <Field id="rrestart" label={tr("Danach neu starten, falls Pools geändert werden")} check><input id="rrestart" type="checkbox" checked={restart} onChange={(e) => setRestart(e.target.checked)} /></Field>
          <p className="note">{tr("Es werden nur Werte geschrieben, die sich unterscheiden. Pool-Passwörter bleiben, wie sie im Miner sind.")}</p>
        </Confirm>
      ) : null}
      {del ? <Confirm title={tr("Setup „{name}“ löschen?", { name: del.name })} confirmText={tr("Löschen")} danger busy={busy} onCancel={() => setDel(null)}
        onConfirm={() => { const s = del; setDel(null); void run(async () => { await api.deleteSnapshot(s.id); return { tone: "ok", text: tr("Setup gelöscht.") }; }); }}>
        <p>{tr("Der Miner wird dabei nicht verändert.")}</p></Confirm> : null}
    </>
  );
}
