import { useState } from "react";
import { useApp, useLoad } from "../store.tsx";
import { tr } from "../lib/i18n.ts";
import type { AssignResult, Coin, Pool, PoolInput, WriteResult } from "../lib/types.ts";
import { Badge, Confirm, Field, Loading, Message, Panel, Table, errorText } from "../ui.tsx";
import { resultNote } from "./Miners.tsx";

const EMPTY: PoolInput = { name: "", coin: "BTC", url: "", port: "", user: "", password: "", tls: false };

/** Beim Wechsel des Coins: Name und Port nur ersetzen, wenn sie leer sind oder noch die Vorgabe des alten Coins zeigen. */
function onCoinChange(p: PoolInput, coins: Coin[], code: string): PoolInput {
  const old = coins.find((c) => c.code === p.coin);
  const next = coins.find((c) => c.code === code);
  const nameIsDefault = !p.name || p.name === old?.default_name;
  const portIsDefault = p.port === "" || (old?.default_port != null && Number(p.port) === old.default_port);
  return {
    ...p, coin: code,
    name: nameIsDefault ? (next?.default_name ?? "") : p.name,
    port: portIsDefault ? (next?.default_port ?? "") : p.port,
  };
}

function PoolForm({ coins, edit, onDone }: { coins: Coin[]; edit: Pool | null; onDone: () => void }) {
  const { api, reload } = useApp();
  const [p, setP] = useState<PoolInput>(edit ? { ...edit, password: "" } : { ...EMPTY, url: window.location.hostname });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<{ text: string; field?: string } | null>(null);
  const coin = coins.find((c) => c.code === p.coin);
  const [fetching, setFetching] = useState(false);
  const [fetchNote, setFetchNote] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const fetchAddress = async () => {
    setFetching(true); setFetchNote(null);
    try {
      const r = await api.poolAddress(p.coin, p.url);
      setP({ ...p, user: r.address });
      setFetchNote({ tone: "ok", text: tr("Übernommen aus {name} ({source}).", { name: r.name, source: r.source }) });
    } catch (e) { setFetchNote({ tone: "bad", text: errorText(e) }); } finally { setFetching(false); }
  };
  const save = async () => {
    setBusy(true); setErr(null);
    const body = { ...p, password: p.password ? p.password : edit ? null : "x" };
    try {
      if (edit) await api.updatePool(edit.id, body); else await api.createPool(body);
      setP({ ...EMPTY, url: window.location.hostname }); await reload(); onDone();
    } catch (e) {
      const d = (e as { details?: Record<string, string> }).details;
      setErr({ text: errorText(e), field: d ? Object.keys(d)[0] : undefined });
    } finally { setBusy(false); }
  };
  return (
    <Panel title={edit ? tr("Pool bearbeiten: {name}", { name: edit.name }) : tr("Pool anlegen")}>
      <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="grid2">
          <Field id="pname" label={tr("Name")} help={coin?.default_name ? tr("Bei unseren eigenen Coins leer lassen, dann trägt ControlMyMiner den Namen selbst ein.") : tr("Frei wählbar, z. B. „BTC Solo zu Hause“")} error={err?.field === "name" ? err.text : undefined}>
            <input id="pname" type="text" value={p.name} maxLength={60} required={!coin?.default_name} placeholder={coin?.default_name ?? ""} onChange={(e) => setP({ ...p, name: e.target.value })} />
          </Field>
          <Field id="pcoin" label={tr("Coin")} help={coin && !coin.checked ? tr("Für diesen Coin prüft ControlMyMiner die Adresse nicht.") : tr("Die Auszahladresse wird für diesen Coin geprüft.")}>
            <select id="pcoin" value={p.coin} onChange={(e) => setP(onCoinChange(p, coins, e.target.value))}>
              {coins.map((c) => <option key={c.code} value={c.code}>{c.code === "OTHER" ? tr(c.name) : `${c.code} · ${c.name}`}</option>)}
            </select>
          </Field>
          <Field id="purl" label={tr("Pool-Adresse")} help={tr("Hostname oder IP, auch „stratum+tcp://host:port“ geht")} error={err?.field === "url" ? err.text : undefined}>
            <input id="purl" type="text" value={p.url} required placeholder="192.168.1.20" onChange={(e) => setP({ ...p, url: e.target.value })} />
          </Field>
          <Field id="pport" label={tr("Port")} help={coin?.default_port ? tr("Für unseren eigenen Pool ist {port} vorgegeben.", { port: coin.default_port }) : undefined} error={err?.field === "port" ? err.text : undefined}>
            <input id="pport" type="number" value={p.port} min={1} max={65535} placeholder={coin?.default_port ? String(coin.default_port) : "9876"} onChange={(e) => setP({ ...p, port: e.target.value })} />
          </Field>
          <Field id="puser" label={tr("Benutzer")} help={tr("Nur die Auszahladresse reicht: Der Name des Miners wird beim Zuweisen automatisch als „.Workername“ angehängt. Mit „Adresse.Name“ bestimmst du den Worker selbst.")} error={err?.field === "user" ? err.text : undefined}>
            <input id="puser" type="text" value={p.user} required spellCheck={false} onChange={(e) => setP({ ...p, user: e.target.value })} />
          </Field>
          {coin?.can_fetch_address ? (
            <div className="row" style={{ alignItems: "center", gridColumn: "1 / -1" }}>
              <button type="button" className="btn secondary" disabled={fetching || !p.url} onClick={() => void fetchAddress()}>
                {fetching ? tr("Bitte warten …") : tr("Auszahladresse aus der Pool-App holen")}</button>
              {fetchNote ? <span className={`tone-${fetchNote.tone}`}>{fetchNote.text}</span> : null}
            </div>
          ) : null}
          <Field id="ppass" label={tr("Passwort")} help={edit ? tr("Leer lassen = unverändert") : tr("Leer lassen = „x“")}>
            <input id="ppass" type="text" value={p.password ?? ""} maxLength={64} autoComplete="off" onChange={(e) => setP({ ...p, password: e.target.value })} />
          </Field>
        </div>
        <Field id="ptls" label={tr("TLS (verschlüsselt), nur wenn Pool und Firmware es können")} check>
          <input id="ptls" type="checkbox" checked={p.tls} onChange={(e) => setP({ ...p, tls: e.target.checked })} />
        </Field>
        {err && !["name", "url", "port", "user"].includes(err.field ?? "") ? <Message tone="bad">{err.text}</Message> : null}
        <div className="row">
          <button className="btn" type="submit" disabled={busy}>{busy ? tr("Bitte warten …") : edit ? tr("Speichern") : tr("Anlegen")}</button>
          {edit ? <button className="btn secondary" type="button" onClick={onDone}>{tr("Abbrechen")}</button> : null}
        </div>
      </form>
    </Panel>
  );
}

function Assign({ pools }: { pools: Pool[] }) {
  const { api, overview, reload } = useApp();
  const [sel, setSel] = useState<number[]>([]);
  const [main, setMain] = useState("");
  const [fb, setFb] = useState("keep");
  const [restart, setRestart] = useState(true);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<AssignResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const miners = overview?.miners ?? [];
  const toggle = (id: number) => setSel(sel.includes(id) ? sel.filter((x) => x !== id) : [...sel, id]);
  const apply = async () => {
    setBusy(true); setErr(null); setRes(null);
    try { setRes(await api.assign(sel, main ? Number(main) : null, fb === "keep" ? null : Number(fb), restart)); await reload(); }
    catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <Panel title={tr("Pools zuweisen")}>
      <p className="note">{tr("Wähle Miner, Hauptpool und Fallback. Ein Klick schreibt die Pools auf alle gewählten Miner und prüft danach, ob sie übernommen wurden.")}</p>
      {miners.length === 0 ? <Message tone="info">{tr("Noch keine Miner.")}</Message> : (
        <>
          <div className="row"><button type="button" className="link" onClick={() => setSel(sel.length === miners.length ? [] : miners.map((m) => m.id))}>{sel.length === miners.length ? tr("keine auswählen") : tr("alle auswählen")}</button></div>
          <div className="check-list">
            {miners.map((m) => <label key={m.id}><input type="checkbox" checked={sel.includes(m.id)} onChange={() => toggle(m.id)} /> {m.name}{!m.online ? <span className="muted"> ({tr("offline")})</span> : null}</label>)}
          </div>
          <div className="grid2">
            <Field id="amain" label={tr("Hauptpool")}>
              <select id="amain" value={main} onChange={(e) => setMain(e.target.value)}>
                <option value="">{tr("unverändert")}</option>
                {pools.map((p) => <option key={p.id} value={p.id}>{p.coin} · {p.name}</option>)}
              </select>
            </Field>
            <Field id="afb" label={tr("Fallback")}>
              <select id="afb" value={fb} onChange={(e) => setFb(e.target.value)}>
                <option value="keep">{tr("unverändert")}</option>
                <option value="0">{tr("kein Fallback")}</option>
                {pools.map((p) => <option key={p.id} value={p.id}>{p.coin} · {p.name}</option>)}
              </select>
            </Field>
          </div>
          <p className="note">{tr("NerdQAxe übernimmt Pools sofort. Bitaxe braucht einen Neustart. Bei Bitaxe mit Firmware ab 2.15 kann der Fallback nicht leer bleiben.")}</p>
          <Field id="arestart" label={tr("Danach neu starten (Pool-Änderungen wirken erst nach einem Neustart)")} check>
            <input id="arestart" type="checkbox" checked={restart} onChange={(e) => setRestart(e.target.checked)} />
          </Field>
          <button type="button" className="btn" disabled={busy || sel.length === 0 || (!main && fb === "keep")} onClick={apply}>
            {busy ? tr("Bitte warten …") : tr("Auf {n} Miner übernehmen", { n: sel.length })}</button>
        </>
      )}
      {err ? <div style={{ marginTop: ".8rem" }}><Message tone="bad">{err}</Message></div> : null}
      {res ? (
        <div style={{ marginTop: ".8rem" }}>
          <Table head={[{ text: tr("Miner") }, { text: tr("Ergebnis") }]} empty="–" rows={res.results.map((r) => {
            const n = r.error ? { tone: "bad" as const, text: r.error } : resultNote(r as WriteResult);
            return [r.name, <span key="r" className={`tone-${n?.tone ?? "muted"}`}>{n?.text}</span>];
          })} />
        </div>
      ) : null}
    </Panel>
  );
}

export function PoolsView(_: { arg: string | null }) {
  const { api, reload } = useApp();
  const coins = useLoad((a) => a.coins());
  const pools = useLoad((a) => a.pools(), [], true);
  const [edit, setEdit] = useState<Pool | null>(null);
  const [del, setDel] = useState<Pool | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  if (!coins.data || !pools.data) return coins.error || pools.error ? <Message tone="bad">{coins.error ?? pools.error}</Message> : <Loading />;
  const remove = async () => {
    if (!del) return;
    setBusy(true); setErr(null);
    try { await api.deletePool(del.id); setDel(null); pools.reload(); await reload(); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <>
      <Panel title={tr("Pool-Bibliothek")}>
        <p className="note">{tr("Jeden Pool legst du einmal an. Danach wählst du ihn pro Miner oder für mehrere Miner auf einmal als Hauptpool oder Fallback.")}</p>
        <Table head={[{ text: tr("Coin") }, { text: tr("Name") }, { text: tr("Adresse") }, { text: tr("Benutzer") }, { text: "" }]}
          empty={tr("Noch keine Pools. Lege unten deinen ersten an, z. B. deinen eigenen Solo-Pool.")}
          rows={pools.data.map((p) => [<span key="c" className="coin-tag" data-coin={p.coin}>{p.coin}</span>, <b key="n">{p.name}</b>,
            <span key="a"><code>{p.url}:{p.port}</code>{p.tls ? <> <Badge tone="info">TLS</Badge></> : null}</span>, <code key="u">{p.user}</code>,
            <span key="b" className="row"><button type="button" className="btn secondary" onClick={() => { setEdit(p); window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" }); }}>{tr("Bearbeiten")}</button>
              <button type="button" className="btn secondary" onClick={() => setDel(p)}>{tr("Löschen")}</button></span>])} />
        {err ? <Message tone="bad">{err}</Message> : null}
      </Panel>
      <Assign pools={pools.data} />
      <PoolForm key={edit?.id ?? "new"} coins={coins.data} edit={edit} onDone={() => { setEdit(null); pools.reload(); }} />
      {del ? <Confirm title={tr("Pool „{name}“ löschen?", { name: del.name })} confirmText={tr("Löschen")} danger busy={busy} onCancel={() => setDel(null)} onConfirm={remove}>
        <p>{tr("Der Pool verschwindet nur aus der Bibliothek. Miner, die ihn eingetragen haben, minen unverändert weiter.")}</p></Confirm> : null}
    </>
  );
}
