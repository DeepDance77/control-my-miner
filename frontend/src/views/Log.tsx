import { useState } from "react";
import { useApp, useLoad } from "../store.tsx";
import { tr } from "../lib/i18n.ts";
import { dateTime, valueText } from "../lib/format.ts";
import type { Change } from "../lib/types.ts";
import { Badge, Field, Loading, Message, Panel, Table } from "../ui.tsx";

export const ACTIONS: Record<string, string> = {
  added: "Miner hinzugefügt", edited: "Miner bearbeitet", removed: "Miner entfernt", restart: "Neustart", pools: "Pools zugewiesen",
  tuning: "Takt und Spannung", tuning_reset: "Originalwerte zurück", guard_reset: "Schutzgrenze: zurückgesetzt", snapshot: "Setup gesichert",
  restore: "Setup wiederhergestellt", autotune_ack: "Auto-Tune: Risikohinweis bestätigt", autotune_start: "Auto-Tune gestartet",
  autotune_done: "Auto-Tune beendet", autotune_abort: "Auto-Tune abgebrochen", autotune_restore: "Auto-Tune: Originalwerte zurückgeschrieben", autotune_watch: "Auto-Tune Wächter",
  dual_pool: "Dual-Pool", pool_created: "Pool angelegt", pool_edited: "Pool bearbeitet", pool_deleted: "Pool gelöscht",
};

/** Kurzbeschreibung eines Protokolleintrags. */
export function describe(c: Change): string {
  const d = c.detail;
  const parts: string[] = [];
  const changed = d["changed"] as Record<string, [unknown, unknown]> | undefined;
  if (changed && Object.keys(changed).length) parts.push(Object.entries(changed).map(([k, [a, b]]) => `${k}: ${valueText(a)} → ${valueText(b)}`).join("; "));
  const missing = d["not_applied"] as Record<string, unknown> | undefined;
  if (missing && Object.keys(missing).length) parts.push(tr("nicht übernommen: {keys}", { keys: Object.keys(missing).join(", ") }));
  if (d["main"]) parts.push(`${tr("Hauptpool")}: ${String(d["main"])}`);
  if (d["fallback"]) parts.push(`${tr("Fallback")}: ${String(d["fallback"])}`);
  if (d["mode"] !== undefined) parts.push(`${Number(d["mode"]) === 1 ? tr("Dual-Pool") : tr("Failover")}${Number(d["mode"]) === 1 ? ` ${String(d["balance"])} %` : ""}`);
  if (d["snapshot"]) parts.push(`${tr("Setup")}: ${String(d["snapshot"])}`);
  if (d["reason"]) parts.push(`${tr("Grund")}: ${(d["reason"] as string[]).join(", ")}`);
  if (d["restarted"]) parts.push(tr("neu gestartet"));
  if (d["error"]) parts.push(String(d["error"]));
  const pool = d["pool"] as { name?: string; coin?: string } | undefined;
  if (pool?.name) parts.push(`${pool.coin ?? ""} ${pool.name}`.trim());
  if (d["host"] && !parts.length) parts.push(String(d["host"]));
  return parts.join(" · ") || "–";
}

export function LogView(_: { arg: string | null }) {
  const { overview } = useApp();
  const [miner, setMiner] = useState("");
  const log = useLoad((a) => a.changes(miner ? Number(miner) : undefined, 300), [miner], true);
  return (
    <Panel title={tr("Änderungsprotokoll")}>
      <p className="note">{tr("Jede Änderung, die ControlMyMiner an einem Miner macht, steht hier mit vorher und nachher. Rot heißt: Der Miner hat nicht alles übernommen.")}</p>
      <Field id="lmin" label={tr("Miner")}>
        <select id="lmin" value={miner} onChange={(e) => setMiner(e.target.value)}>
          <option value="">{tr("alle")}</option>{(overview?.miners ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select>
      </Field>
      {log.error ? <Message tone="bad">{log.error}</Message> : null}
      {!log.data ? <Loading /> : (
        <Table head={[{ text: tr("Zeit") }, { text: tr("Miner") }, { text: tr("Aktion") }, { text: tr("Einzelheiten") }]} empty={tr("Noch keine Einträge.")}
          rows={log.data.map((c) => [dateTime(c.ts), c.miner_name ?? "–",
            <Badge key="a" tone={!c.ok ? "bad" : c.action === "guard_reset" ? "warn" : "ok"}>{tr(ACTIONS[c.action] ?? c.action)}</Badge>, describe(c)])} />
      )}
    </Panel>
  );
}
