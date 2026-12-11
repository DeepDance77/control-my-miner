import { useApp } from "../store.tsx";
import { tr } from "../lib/i18n.ts";
import { ago, hashrate, limitTone, mhz, mv, num, poolText, temp, watts } from "../lib/format.ts";
import type { MinerSummary } from "../lib/types.ts";
import { Badge, Cards, Loading, Message, Panel } from "../ui.tsx";

export function MinerStatus({ m }: { m: MinerSummary }) {
  if (!m.online) return <Badge tone="bad">{tr("offline")}</Badge>;
  if (m.violations.length) return <Badge tone="bad">{tr("über Grenze")}</Badge>;
  return <Badge tone="ok">{tr("läuft")}</Badge>;
}

export function MinerTile({ m }: { m: MinerSummary }) {
  return (
    <article className="miner-tile" data-miner={m.id}>
      <header><b>{m.name}</b><MinerStatus m={m} />{m.tuning_active ? <Badge tone="warn">{tr("übertaktet")}</Badge> : null}</header>
      <dl className="kv">
        <dt>{tr("Hashrate")}</dt><dd>{hashrate(m.hashrate_ghs)}</dd>
        <dt>{tr("Temperatur")}</dt><dd className={`tone-${limitTone(m.temp, m.limits.max_temp) ?? "muted"}`}>{temp(m.temp)}{m.vr_temp !== null ? ` · VR ${temp(m.vr_temp)}` : ""}</dd>
        <dt>{tr("Leistung")}</dt><dd className={`tone-${limitTone(m.power, m.limits.max_power) ?? "muted"}`}>{watts(m.power)}{m.efficiency_jth !== null ? ` · ${num(m.efficiency_jth, 1)} J/TH` : ""}</dd>
        <dt>{tr("Takt")}</dt><dd>{mhz(m.frequency)} · {mv(m.core_voltage)}</dd>
        {m.dual_pool?.active_mode === 1 ? <><dt>{tr("Dual-Pool")}</dt><dd>{m.dual_pool.balance} % / {100 - m.dual_pool.balance} %</dd></> : null}
      </dl>
      <div className="pool-line">
        {m.pool ? <><span className={`chip ${m.using_fallback ? "fb" : "main"}`}>{m.using_fallback ? tr("Fallback") : tr("Hauptpool")}</span> {poolText(m.pool)}</> : <span className="muted">{tr("kein Pool eingetragen")}</span>}
      </div>
      {!m.online ? <p className="note">{m.error ?? tr("keine Antwort")} · {tr("zuletzt gesehen")} {ago(m.last_seen)}</p> : null}
      <div className="row" style={{ marginTop: ".5rem" }}><a className="btn secondary" href={`#/miner/${m.id}`}>{tr("Öffnen")}</a></div>
    </article>
  );
}

export function OverviewView(_: { arg: string | null }) {
  const { overview, error } = useApp();
  if (!overview) return error ? <Message tone="bad">{error}</Message> : <Loading />;
  const t = overview.totals;
  return (
    <>
      {error ? <Message tone="warn">{tr("Verbindung gestört, die Werte können veraltet sein:")} {error}</Message> : null}
      <Panel title={tr("Deine Flotte")}>
        <Cards cards={[
          { key: "online", label: tr("Miner online"), value: `${t.online} / ${t.miners}`, tone: t.miners && t.online < t.miners ? "warn" : "ok" },
          { key: "hashrate", label: tr("Gesamt-Hashrate"), value: hashrate(t.hashrate_ghs) },
          { key: "power", label: tr("Gesamtleistung"), value: watts(t.power) },
          { key: "pools", label: tr("Pools in der Bibliothek"), value: String(overview.pool_count), hint: tr("im Reiter Pools") },
        ]} />
      </Panel>
      <Panel title={tr("Miner")} actions={<a className="btn" href="#/miner">{tr("Miner hinzufügen")}</a>}>
        {overview.miners.length === 0
          ? <Message tone="info">{tr("Noch keine Miner. Füge im Reiter Miner deinen ersten Miner per IP-Adresse hinzu oder lass das Heimnetz durchsuchen.")}</Message>
          : <div className="miner-grid">{overview.miners.map((m) => <MinerTile key={m.id} m={m} />)}</div>}
      </Panel>
    </>
  );
}
