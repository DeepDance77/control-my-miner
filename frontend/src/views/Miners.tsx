import { useEffect, useState } from "react";
import { useApp, useLoad } from "../store.tsx";
import { tr } from "../lib/i18n.ts";
import { ago, diffText, duration, hashrate, limitTone, mhz, mv, num, poolText, temp, valueText, watts } from "../lib/format.ts";
import type { Limits, MinerDetail, MinerSummary, Pool, WriteResult } from "../lib/types.ts";
import { Cards, Confirm, Field, Loading, Message, Panel, Table, errorText } from "../ui.tsx";
import { MinerStatus } from "./Overview.tsx";

type Note = { tone: "ok" | "warn" | "bad" | "info"; text: string } | null;

/** Ergebnis eines Schreibvorgangs als Text. */
export function resultNote(r: WriteResult): Note {
  const changed = Object.keys(r.changed).length;
  if (!r.ok) return { tone: "bad", text: tr("Der Miner hat nicht alle Werte übernommen: {keys}", { keys: Object.keys(r.not_applied).join(", ") }) };
  if (changed === 0) return { tone: "info", text: tr("Nichts geändert, die Werte waren schon so eingestellt.") };
  const base = tr("{n} Werte geschrieben und vom Miner bestätigt.", { n: changed });
  if (r.restarted) return { tone: "ok", text: `${base} ${tr("Der Miner startet neu, das dauert etwa 30 Sekunden.")}` };
  if (r.restart_needed) return { tone: "warn", text: `${base} ${tr("Pool-Änderungen wirken erst nach einem Neustart.")}` };
  return { tone: "ok", text: base };
}

function AddMiner() {
  const { api, reload } = useApp();
  const [host, setHost] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const add = async (h: string, n = "") => {
    setBusy(true); setNote(null);
    try {
      const m = await api.addMiner(h, n);
      setNote({ tone: "ok", text: tr("{name} hinzugefügt.", { name: m.name }) });
      setHost(""); setName(""); await reload();
      return true;
    } catch (e) { setNote({ tone: "bad", text: errorText(e) }); return false; } finally { setBusy(false); }
  };
  return (
    <Panel title={tr("Miner hinzufügen")}>
      <form className="grid2" onSubmit={(e) => { e.preventDefault(); void add(host, name); }}>
        <Field id="host" label={tr("IP-Adresse oder Name")} help={tr("So wie du AxeOS im Browser öffnest, z. B. 192.168.1.50")}>
          <input id="host" type="text" value={host} onChange={(e) => setHost(e.target.value)} placeholder="192.168.1.50" required />
        </Field>
        <Field id="mname" label={tr("Anzeigename (optional)")} help={tr("Leer lassen: der Hostname des Miners wird benutzt.")}>
          <input id="mname" type="text" value={name} onChange={(e) => setName(e.target.value)} maxLength={60} />
        </Field>
        <div className="row"><button className="btn" type="submit" disabled={busy || !host.trim()}>{busy ? tr("Bitte warten …") : tr("Hinzufügen")}</button></div>
      </form>
      {note ? <Message tone={note.tone}>{note.text}</Message> : null}
      <Scan onAdd={add} />
    </Panel>
  );
}

function Scan({ onAdd }: { onAdd: (host: string) => Promise<boolean> }) {
  const { api } = useApp();
  const [cidr, setCidr] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Awaited<ReturnType<typeof api.scan>> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.suggestNetwork().then((s) => setCidr((c) => c || s.cidr), () => undefined); }, [api]);
  const run = async () => {
    setBusy(true); setErr(null); setRes(null);
    try { setRes(await api.scan(cidr)); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <details>
      <summary>{tr("Heimnetz nach Minern durchsuchen")}</summary>
      <p className="note">{tr("Fragt jede Adresse im Netz kurz nach einer AxeOS-Antwort. Bei einem /24-Netz dauert das bis zu 10 Sekunden.")}</p>
      <form className="row" onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <input aria-label={tr("Netz")} type="text" value={cidr} onChange={(e) => setCidr(e.target.value)} placeholder="192.168.1.0/24" style={{ maxWidth: "14rem" }} />
        <button className="btn" type="submit" disabled={busy || !cidr}>{busy ? tr("Suche läuft …") : tr("Suchen")}</button>
      </form>
      {err ? <Message tone="bad">{err}</Message> : null}
      {res ? (
        <>
          <p className="note">{tr("{n} Adressen in {s} s geprüft.", { n: res.scanned, s: num(res.seconds, 1) })}</p>
          <Table head={[{ text: tr("Adresse") }, { text: tr("Name") }, { text: "ASIC" }, { text: tr("Firmware") }, { text: "" }]}
            empty={tr("Keine AxeOS-Miner gefunden. Stimmt das Netz? In Docker-Installationen sieht die App ihr Heimnetz eventuell nicht, dann trage die IP oben direkt ein.")}
            rows={res.found.map((f) => [f.host, f.hostname ?? "–", f.asic ?? "–", f.firmware ?? "–",
              f.known ? <span className="muted">{tr("schon dabei")}</span> : <button type="button" className="btn secondary" onClick={async () => { if (await onAdd(f.host)) setRes({ ...res, found: res.found.map((x) => (x.host === f.host ? { ...x, known: true } : x)) }); }}>{tr("Hinzufügen")}</button>])} />
        </>
      ) : null}
    </details>
  );
}

function MinerList({ miners }: { miners: MinerSummary[] }) {
  return (
    <Panel title={tr("Deine Miner")}>
      <Table head={[{ text: tr("Name") }, { text: tr("Adresse") }, { text: tr("Status") }, { text: tr("Hashrate"), num: true }, { text: tr("Temperatur"), num: true }, { text: tr("Pool") }, { text: "" }]}
        empty={tr("Noch keine Miner.")}
        rows={miners.map((m) => [<b key="n">{m.name}</b>, m.host, <MinerStatus key="s" m={m} />, hashrate(m.hashrate_ghs), temp(m.temp), poolText(m.pool),
          <a key="o" className="btn secondary" href={`#/miner/${m.id}`}>{tr("Öffnen")}</a>])} />
    </Panel>
  );
}

function PoolPanel({ m, pools, onDone }: { m: MinerDetail; pools: Pool[]; onDone: () => void }) {
  const { api } = useApp();
  const [main, setMain] = useState<string>("");
  const [fb, setFb] = useState<string>("keep");
  const [restart, setRestart] = useState(true);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const apply = async () => {
    setBusy(true); setNote(null);
    try {
      const r = (await api.assign([m.id], main ? Number(main) : null, fb === "keep" ? null : Number(fb), restart)).results[0];
      setNote(!r ? null : r.error ? { tone: "bad", text: r.error } : resultNote(r as WriteResult));
      onDone();
    } catch (e) { setNote({ tone: "bad", text: errorText(e) }); } finally { setBusy(false); }
  };
  const canApply = !!main || fb !== "keep";
  return (
    <Panel title={tr("Pools")}>
      <dl className="kv">
        <dt>{tr("Hauptpool")}</dt><dd>{poolText(m.main_pool)}{m.main_pool?.user ? <div className="note">{m.main_pool.user}</div> : null}</dd>
        <dt>{tr("Fallback")}</dt><dd>{m.has_fallback_setting ? poolText(m.fallback_pool) : tr("kann dieser Miner nicht")}{m.fallback_pool?.user ? <div className="note">{m.fallback_pool.user}</div> : null}</dd>
        <dt>{tr("Aktiv")}</dt><dd>{m.pool ? (m.using_fallback ? tr("Fallback") : tr("Hauptpool")) : "–"}</dd>
      </dl>
      {pools.length === 0 ? <Message tone="info">{tr("Lege zuerst im Reiter Pools deine Pools an. Danach wählst du sie hier per Knopf.")}</Message> : (
        <div style={{ marginTop: ".8rem" }}>
          <div className="grid2">
            <Field id="mainpool" label={tr("Neuer Hauptpool")}>
              <select id="mainpool" value={main} onChange={(e) => setMain(e.target.value)}>
                <option value="">{tr("unverändert")}</option>
                {pools.map((p) => <option key={p.id} value={p.id}>{p.coin} · {p.name}</option>)}
              </select>
            </Field>
            {m.has_fallback_setting ? (
              <Field id="fbpool" label={tr("Neuer Fallback")}>
                <select id="fbpool" value={fb} onChange={(e) => setFb(e.target.value)}>
                  <option value="keep">{tr("unverändert")}</option>
                  {m.can_clear_fallback ? <option value="0">{tr("kein Fallback")}</option> : null}
                  {pools.map((p) => <option key={p.id} value={p.id}>{p.coin} · {p.name}</option>)}
                </select>
              </Field>
            ) : null}
          </div>
          {m.pool_change_needs_restart ? (
            <Field id="restart" label={tr("Danach neu starten (Pool-Änderungen wirken erst nach einem Neustart)")} check>
              <input id="restart" type="checkbox" checked={restart} onChange={(e) => setRestart(e.target.checked)} />
            </Field>
          ) : <p className="note">{tr("Wirkt sofort: Der Miner verbindet sich ohne Neustart mit dem neuen Pool.")}</p>}
          {m.dual_pool?.active_mode === 1 ? <p className="note">{tr("Im Dual-Pool-Modus rechnet der Miner gleichzeitig für Hauptpool und Fallback.")}</p> : null}
          <button type="button" className="btn" disabled={busy || !canApply || !m.online} onClick={apply}>{busy ? tr("Bitte warten …") : tr("Übernehmen")}</button>
        </div>
      )}
      {note ? <div style={{ marginTop: ".8rem" }}><Message tone={note.tone}>{note.text}</Message></div> : null}
    </Panel>
  );
}

function DualPoolPanel({ m, onDone }: { m: MinerDetail; onDone: () => void }) {
  const { api } = useApp();
  const dp = m.dual_pool!;
  const [mode, setMode] = useState(dp.mode);
  const [balance, setBalance] = useState(dp.balance);
  const [restart, setRestart] = useState(true);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const apply = async () => {
    setBusy(true); setNote(null);
    try { setNote(resultNote(await api.setDualPool(m.id, mode, balance, restart))); onDone(); }
    catch (e) { setNote({ tone: "bad", text: errorText(e) }); } finally { setBusy(false); }
  };
  const modeChange = mode !== dp.active_mode;
  const mainName = m.main_pool?.name ?? m.main_pool?.url ?? tr("Hauptpool");
  const fbName = m.fallback_pool?.name ?? m.fallback_pool?.url ?? tr("Fallback");
  return (
    <Panel title={tr("Dual-Pool")}>
      <p className="note">{tr("Der NerdQAxe kann zwei Pools gleichzeitig bedienen und die Hashrate in Prozent aufteilen. Der zweite Pool ist der Fallback-Eintrag.")}</p>
      <p>{tr("Läuft jetzt:")} <b>{dp.active_mode === 1 ? tr("Dual-Pool") : tr("Failover")}</b>
        {dp.active_mode === 1 ? ` · ${mainName} ${dp.balance} % / ${fbName} ${100 - dp.balance} %` : ""}
        {dp.mode !== dp.active_mode ? <span className="tone-warn"> · {tr("gespeichert ist ein anderer Modus, er gilt nach dem Neustart")}</span> : null}</p>
      <div className="row" role="radiogroup" aria-label={tr("Modus")}>
        {[0, 1].map((v) => (
          <label key={v} className="row" style={{ gap: ".35rem" }}>
            <input type="radio" name={`mode-${m.id}`} checked={mode === v} onChange={() => setMode(v)} />
            {v === 0 ? tr("Failover (Fallback nur bei Ausfall)") : tr("Dual-Pool (beide gleichzeitig)")}
          </label>
        ))}
      </div>
      {mode === 1 ? (
        <div className="slider-row">
          <label htmlFor={`bal-${m.id}`}>{tr("Aufteilung")}</label>
          <input id={`bal-${m.id}`} type="range" min={0} max={100} step={5} value={balance} onChange={(e) => setBalance(Number(e.target.value))} />
          <output htmlFor={`bal-${m.id}`}>{balance} / {100 - balance}</output>
        </div>
      ) : null}
      {mode === 1 ? <p className="note">{mainName}: <b>{balance} %</b> · {fbName}: <b>{100 - balance} %</b></p> : null}
      {modeChange ? (
        <Field id={`dprestart-${m.id}`} label={tr("Danach neu starten (der Moduswechsel gilt erst nach einem Neustart)")} check>
          <input id={`dprestart-${m.id}`} type="checkbox" checked={restart} onChange={(e) => setRestart(e.target.checked)} />
        </Field>
      ) : mode === 1 ? <p className="note">{tr("Die Aufteilung wirkt sofort.")}</p> : null}
      <button type="button" className="btn" disabled={busy || !m.online || (mode === 1 && !m.fallback_pool)} onClick={apply}>{busy ? tr("Bitte warten …") : tr("Übernehmen")}</button>
      {mode === 1 && !m.fallback_pool ? <p className="note">{tr("Trag zuerst oben einen zweiten Pool als Fallback ein.")}</p> : null}
      {note ? <div style={{ marginTop: ".8rem" }}><Message tone={note.tone}>{note.text}</Message></div> : null}
    </Panel>
  );
}

function TuningPanel({ m, onDone }: { m: MinerDetail; onDone: () => void }) {
  const { api } = useApp();
  const [freq, setFreq] = useState(Math.round(m.frequency ?? 500));
  const [volt, setVolt] = useState(Math.round(m.core_voltage ?? 1150));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const [askOc, setAskOc] = useState(false);
  const apply = async (enable = false) => {
    setBusy(true); setNote(null);
    try { setNote(resultNote(await api.setTuning(m.id, freq, volt, enable))); setAskOc(false); onDone(); }
    catch (e) {
      if (e instanceof Error && "code" in e && (e as { code: string }).code === "overclock_disabled") setAskOc(true);
      else setNote({ tone: "bad", text: errorText(e) });
    } finally { setBusy(false); }
  };
  const reset = async () => {
    setBusy(true); setNote(null);
    try { setNote(resultNote(await api.resetTuning(m.id))); onDone(); } catch (e) { setNote({ tone: "bad", text: errorText(e) }); } finally { setBusy(false); }
  };
  const lim = m.limits;
  const fMin = Math.min(400, Math.round(m.frequency ?? 400)), vMin = Math.min(1000, Math.round(m.core_voltage ?? 1000));
  return (
    <Panel title={tr("Übertakten")}>
      <Message tone="warn">{tr("Übertakten kann den Miner beschädigen und verbraucht mehr Strom. ControlMyMiner hält die Schutzgrenzen ein und setzt die Originalwerte zurück, wenn Temperatur oder Leistung zweimal hintereinander darüber liegen.")}</Message>
      <p className="note">{tr("Jetzt: {f}, {v} (gemessen {va}).", { f: mhz(m.frequency), v: mv(m.core_voltage), va: mv(m.core_voltage_actual) })}
        {m.tuning_backup ? " " + tr("Originalwerte gesichert: {f}, {v}.", { f: mhz(m.tuning_backup["frequency"]), v: mv(m.tuning_backup["coreVoltage"]) }) : ""}</p>
      <div className="slider-row">
        <label htmlFor="freq">{tr("Frequenz")}</label>
        <input id="freq" type="range" min={fMin} max={lim.max_frequency} step={5} value={freq} onChange={(e) => setFreq(Number(e.target.value))} />
        <output htmlFor="freq">{mhz(freq)}</output>
      </div>
      <div className="slider-row">
        <label htmlFor="volt">{tr("Kernspannung")}</label>
        <input id="volt" type="range" min={vMin} max={lim.max_core_voltage} step={5} value={volt} onChange={(e) => setVolt(Number(e.target.value))} />
        <output htmlFor="volt">{mv(volt)}</output>
      </div>
      <p className="note">{tr("Grenzen: bis {f}, bis {v}. Ändern kannst du sie unten bei den Schutzgrenzen.", { f: mhz(lim.max_frequency), v: mv(lim.max_core_voltage) })}</p>
      <div className="row">
        <button type="button" className="btn" disabled={busy || !m.online} onClick={() => apply(false)}>{busy ? tr("Bitte warten …") : tr("Anwenden")}</button>
        {m.tuning_active ? <button type="button" className="btn secondary" disabled={busy || !m.online} onClick={reset}>{tr("Originalwerte zurück")}</button> : null}
      </div>
      {note ? <div style={{ marginTop: ".8rem" }}><Message tone={note.tone}>{note.text}</Message></div> : null}
      {askOc ? (
        <Confirm title={tr("Übertakten im Miner einschalten?")} confirmText={tr("Einschalten und anwenden")} danger busy={busy}
          onCancel={() => setAskOc(false)} onConfirm={() => apply(true)}>
          <p>{tr("Im Miner ist Übertakten ausgeschaltet. ControlMyMiner schaltet es ein und setzt {f} und {v}. Die Originalwerte bleiben gesichert.", { f: mhz(freq), v: mv(volt) })}</p>
        </Confirm>
      ) : null}
    </Panel>
  );
}

const LIMIT_FIELDS: Array<{ key: keyof Limits; label: string; unit: string }> = [
  { key: "max_frequency", label: "Höchste Frequenz", unit: "MHz" }, { key: "max_core_voltage", label: "Höchste Kernspannung", unit: "mV" },
  { key: "max_temp", label: "Höchste ASIC-Temperatur", unit: "°C" }, { key: "max_vr_temp", label: "Höchste Spannungsregler-Temperatur", unit: "°C" },
  { key: "max_power", label: "Höchste Leistung", unit: "W" },
];

function LimitsPanel({ m, onDone }: { m: MinerDetail; onDone: () => void }) {
  const { api } = useApp();
  const [vals, setVals] = useState<Record<string, string>>(() => Object.fromEntries(LIMIT_FIELDS.map((f) => [f.key, m.custom_limits[f.key] !== undefined ? String(m.custom_limits[f.key]) : ""])));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const save = async () => {
    setBusy(true); setNote(null);
    try {
      await api.updateMiner(m.id, { limits: Object.fromEntries(LIMIT_FIELDS.map((f) => [f.key, vals[f.key] ? Number(String(vals[f.key]).replace(",", ".")) : null])) });
      setNote({ tone: "ok", text: tr("Schutzgrenzen gespeichert.") }); onDone();
    } catch (e) { setNote({ tone: "bad", text: errorText(e) }); } finally { setBusy(false); }
  };
  return (
    <Panel title={tr("Schutzgrenzen")}>
      <p className="note">{tr("Leer = Vorschlag für {asic}. Die Vorschläge sind Annahmen und nicht an deinem Gerät gemessen. Prüfe sie mit den Angaben des Herstellers.", { asic: m.asic ?? "ASIC" })}</p>
      <div className="limit-grid">
        {LIMIT_FIELDS.map((f) => (
          <Field key={f.key} id={`lim-${f.key}`} label={`${tr(f.label)} (${f.unit})`} help={tr("Vorschlag: {v}", { v: num(m.default_limits[f.key], 0) })}>
            <input id={`lim-${f.key}`} type="number" inputMode="decimal" value={vals[f.key] ?? ""} placeholder={num(m.default_limits[f.key], 0)}
              onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })} />
          </Field>
        ))}
      </div>
      <button type="button" className="btn" disabled={busy} onClick={save}>{tr("Speichern")}</button>
      {note ? <div style={{ marginTop: ".8rem" }}><Message tone={note.tone}>{note.text}</Message></div> : null}
    </Panel>
  );
}

function ManagePanel({ m, onDone }: { m: MinerDetail; onDone: () => void }) {
  const { api, reload } = useApp();
  const [name, setName] = useState(m.name);
  const [snap, setSnap] = useState("");
  const [ask, setAsk] = useState<"restart" | "delete" | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setNote(null);
    try { await fn(); setNote({ tone: "ok", text: ok }); onDone(); } catch (e) { setNote({ tone: "bad", text: errorText(e) }); } finally { setBusy(false); setAsk(null); }
  };
  return (
    <Panel title={tr("Verwalten")}>
      <div className="grid2">
        <form onSubmit={(e) => { e.preventDefault(); void run(() => api.updateMiner(m.id, { name }), tr("Name gespeichert.")); }}>
          <Field id="rename" label={tr("Anzeigename")}><input id="rename" type="text" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} /></Field>
          <button className="btn secondary" type="submit" disabled={busy || !name.trim()}>{tr("Umbenennen")}</button>
        </form>
        <form onSubmit={(e) => { e.preventDefault(); void run(() => api.takeSnapshot(m.id, snap), tr("Setup gesichert. Du findest es im Reiter Setups.")); }}>
          <Field id="snapname" label={tr("Setup sichern")} help={tr("Speichert alle Einstellungen dieses Miners (ohne WLAN- und Pool-Passwörter).")}>
            <input id="snapname" type="text" value={snap} maxLength={80} placeholder={tr("z. B. vor dem Übertakten")} onChange={(e) => setSnap(e.target.value)} />
          </Field>
          <button className="btn secondary" type="submit" disabled={busy || !m.online}>{tr("Jetzt sichern")}</button>
        </form>
      </div>
      <div className="row" style={{ marginTop: "1rem" }}>
        <button type="button" className="btn secondary" disabled={busy} onClick={() => run(() => api.refresh(m.id), tr("Werte neu gelesen."))}>{tr("Neu lesen")}</button>
        <button type="button" className="btn secondary" disabled={busy || !m.online} onClick={() => setAsk("restart")}>{tr("Neu starten")}</button>
        <a className="btn secondary" href={`http://${m.host}/`} target="_blank" rel="noopener noreferrer">{tr("AxeOS öffnen")}</a>
        <button type="button" className="btn danger" disabled={busy} onClick={() => setAsk("delete")}>{tr("Aus der Liste entfernen")}</button>
      </div>
      {note ? <div style={{ marginTop: ".8rem" }}><Message tone={note.tone}>{note.text}</Message></div> : null}
      {ask === "restart" ? <Confirm title={tr("{name} neu starten?", { name: m.name })} confirmText={tr("Neu starten")} busy={busy} onCancel={() => setAsk(null)}
        onConfirm={() => run(() => api.restart(m.id), tr("Neustart ausgelöst."))}><p>{tr("Der Miner rechnet etwa 30 Sekunden lang nicht.")}</p></Confirm> : null}
      {ask === "delete" ? <Confirm title={tr("{name} entfernen?", { name: m.name })} confirmText={tr("Entfernen")} danger busy={busy} onCancel={() => setAsk(null)}
        onConfirm={() => run(async () => { await api.deleteMiner(m.id); await reload(); window.location.hash = "#/miner"; }, tr("Entfernt."))}>
        <p>{tr("Der Miner selbst wird nicht verändert. Gesicherte Setups bleiben erhalten.")}</p></Confirm> : null}
    </Panel>
  );
}

function Detail({ id }: { id: number }) {
  const { data: m, error, reload } = useLoad((api) => api.miner(id), [id], true);
  const { data: pools } = useLoad((api) => api.pools(), [], false);
  const { reload: reloadAll } = useApp();
  if (error && !m) return <Message tone="bad">{error}</Message>;
  if (!m) return <Loading />;
  const done = () => { reload(); void reloadAll(); };
  const info = Object.entries(m.info).sort(([a], [b]) => a.localeCompare(b));
  return (
    <>
      <p><a href="#/miner">← {tr("alle Miner")}</a></p>
      <Panel title={m.name} actions={<MinerStatus m={m} />}>
        {!m.online ? <Message tone="bad">{tr("Nicht erreichbar:")} {m.error ?? "–"} · {tr("zuletzt gesehen")} {ago(m.last_seen)}</Message> : null}
        {m.violations.length ? <Message tone="bad">{tr("Über einer Schutzgrenze:")} {m.violations.join(", ")}. {tr("Senken ist jederzeit möglich, Erhöhen erst wieder unter der Grenze.")}</Message> : null}
        <Cards cards={[
          { key: "hr", label: tr("Hashrate"), value: hashrate(m.hashrate_ghs) },
          { key: "temp", label: tr("Temperatur"), value: temp(m.temp), hint: m.vr_temp !== null ? `VR ${temp(m.vr_temp)}` : undefined, tone: limitTone(m.temp, m.limits.max_temp) },
          { key: "power", label: tr("Leistung"), value: watts(m.power), tone: limitTone(m.power, m.limits.max_power),
            hint: [m.efficiency_jth !== null ? `${num(m.efficiency_jth, 1)} J/TH` : "", m.current_a !== null ? `${num(m.current_a, 2)} A${m.max_current_a ? ` / max ${num(m.max_current_a, 0)} A` : ""}` : ""].filter(Boolean).join(" · ") || undefined },
          { key: "clock", label: tr("Takt"), value: mhz(m.frequency), hint: mv(m.core_voltage) },
          { key: "shares", label: tr("Shares"), value: `${m.shares_accepted ?? "–"} / ${m.shares_rejected ?? "–"}`, hint: tr("angenommen / abgelehnt") },
          { key: "best", label: tr("Bester Diff"), value: diffText(m.best_diff), hint: `${tr("Sitzung")}: ${diffText(m.best_session_diff)}` },
          ...(m.found_blocks !== null && m.found_blocks !== undefined ? [{ key: "blocks", label: tr("Blöcke gefunden"), value: String(m.found_blocks), tone: m.found_blocks > 0 ? "ok" as const : undefined }] : []),
          { key: "up", label: tr("Laufzeit"), value: duration(m.uptime) },
          { key: "hw", label: tr("Gerät"), value: `${m.asic ?? "–"}${m.asic_count && m.asic_count > 1 ? ` × ${m.asic_count}` : ""}`, hint: `${m.board ?? ""} · ${m.firmware ?? ""} · ${m.host}` },
        ]} />
      </Panel>
      <PoolPanel m={m} pools={pools ?? []} onDone={done} />
      {m.dual_pool ? <DualPoolPanel key={`d${m.id}-${m.dual_pool.mode}-${m.dual_pool.balance}`} m={m} onDone={done} /> : null}
      <TuningPanel key={`t${m.id}-${m.frequency}-${m.core_voltage}`} m={m} onDone={done} />
      <LimitsPanel key={`l${m.id}-${JSON.stringify(m.custom_limits)}`} m={m} onDone={done} />
      <ManagePanel m={m} onDone={done} />
      <Panel title={tr("Alle Werte des Miners")}>
        <details><summary>{tr("{n} Felder anzeigen", { n: info.length })}</summary>
          <Table head={[{ text: tr("Feld") }, { text: tr("Wert") }]} empty="–" rows={info.map(([k, v]) => [<code key="k">{k}</code>, valueText(v)])} />
        </details>
      </Panel>
    </>
  );
}

export function MinersView({ arg }: { arg: string | null }) {
  const { overview } = useApp();
  const id = arg && /^\d+$/.test(arg) ? Number(arg) : null;
  if (id !== null) return <Detail id={id} />;
  return (
    <>
      <AddMiner />
      {overview ? <MinerList miners={overview.miners} /> : <Loading />}
    </>
  );
}
