// Gemeinsame Oberflaechen-Bausteine. Reine Darstellung.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ApiRequestError } from "./lib/api.ts";
import { tr } from "./lib/i18n.ts";
import type { Tone } from "./lib/types.ts";

export function Panel({ title, actions, children, id }: { title: string; actions?: ReactNode; children: ReactNode; id?: string }) {
  return (
    <section className="panel" id={id} aria-label={title}>
      <div className="panel-head"><h2>{title}</h2>{actions}</div>
      {children}
    </section>
  );
}

export function Message({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <div className={`banner ${tone}`} role={tone === "bad" ? "alert" : "status"}>{children}</div>;
}

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export interface CardData { key: string; label: string; value: string; hint?: string; tone?: Tone }
export function Cards({ cards }: { cards: CardData[] }) {
  return (
    <div className="cards">
      {cards.map((c) => (
        <div className="card" key={c.key} data-key={c.key}>
          <div className="l">{c.label}</div>
          <div className={`v ${c.tone ? `tone-${c.tone}` : ""}`}>{c.value}</div>
          {c.hint ? <div className="h">{c.hint}</div> : null}
        </div>
      ))}
    </div>
  );
}

export function Table({ head, rows, empty }: { head: Array<{ text: string; num?: boolean }>; rows: ReactNode[][]; empty: string }) {
  if (rows.length === 0) return <p className="muted">{empty}</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{head.map((h, i) => <th key={i} className={h.num ? "num" : ""}>{h.text}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className={head[j]?.num ? "num" : ""}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

export function Loading() {
  return <p className="muted" role="status">{tr("Wird geladen …")}</p>;
}

export function CopyButton({ text, label }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setState("done"); } catch { setState("failed"); }
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), 2500);
  };
  return <button type="button" className="btn secondary" onClick={copy}>{state === "done" ? tr("Kopiert") : state === "failed" ? tr("Bitte von Hand markieren") : (label ?? tr("Kopieren"))}</button>;
}

export function Confirm({ title, children, confirmText, danger, busy, onConfirm, onCancel }: {
  title: string; children: ReactNode; confirmText: string; danger?: boolean; busy?: boolean; onConfirm: () => void; onCancel: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onCancel(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);
  return (
    <div className="dialog-back" onClick={onCancel}>
      <div className="dialog" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <h2>{title}</h2>
        {children}
        <div className="row">
          <button type="button" className="btn secondary" onClick={onCancel} disabled={busy}>{tr("Abbrechen")}</button>
          <button type="button" className={`btn ${danger ? "danger" : ""}`} onClick={onConfirm} disabled={busy}>{busy ? tr("Bitte warten …") : confirmText}</button>
        </div>
      </div>
    </div>
  );
}

export function Field({ id, label, help, error, children, check }: { id: string; label: string; help?: string; error?: string; children: ReactNode; check?: boolean }) {
  return (
    <div className={`field ${check ? "check" : ""}`}>
      {check ? <label htmlFor={id}>{children}{label}</label> : <><label htmlFor={id}>{label}</label>{children}</>}
      {help ? <div className="help">{help}</div> : null}
      {error ? <div className="err" role="alert">{error}</div> : null}
    </div>
  );
}

const ERRORS: Record<string, string> = {
  unreachable: "Der Miner ist nicht erreichbar. Ist er eingeschaltet und im selben Netz?",
  not_axeos: "Das Gerät antwortet nicht wie ein AxeOS-Miner (Bitaxe, NerdQAxe).",
  exists: "Dieser Miner ist schon in der Liste.",
  bad_address: "Die Auszahladresse passt nicht zum gewählten Coin.",
  over_limit: "Das liegt über einer Schutzgrenze.",
  overclock_disabled: "Übertakten ist im Miner ausgeschaltet.",
  host_not_allowed: "Diese Adresse ist nicht erlaubt. Öffne das Dashboard über die IP-Adresse oder den Namen im Heimnetz.",
  cross_site: "Anfrage von einer fremden Seite abgelehnt.",
  timeout: "Zeitüberschreitung.",
  network: "Keine Verbindung zu ControlMyMiner.",
  different_model: "Das Setup stammt von einem Miner mit anderem ASIC.",
  no_backup: "Es gibt keine gespeicherten Originalwerte.",
  unsupported: "Das kann dieser Miner nicht.",
  ack_required: "Bestätige zuerst den Risikohinweis von Auto-Tune.",
  autotune_running: "Auf diesem Miner läuft Auto-Tune. Brich es zuerst ab.",
};

/** Fehlertext fuer Anwender: bekannte Codes deutsch/englisch, sonst die Meldung des Servers. */
export function errorText(e: unknown): string {
  if (e instanceof ApiRequestError) {
    const known = ERRORS[e.code];
    return known ? `${tr(known)} (${e.message})` : e.message;
  }
  return e instanceof Error ? e.message : tr("Unerwarteter Fehler");
}
