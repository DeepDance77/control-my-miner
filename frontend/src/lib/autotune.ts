// Hilfen fuer die Auto-Tune-Ansicht: Texte, Rechnen fuer Heatmap und Effizienzkurve. Reine Funktionen (getestet).
import type { Tone, TunePoint } from "./types.ts";

export const PROBLEMS: Record<string, string> = {
  offline: "Der Miner ist nicht erreichbar.",
  unsupported_chip: "Dieser ASIC ist unbekannt. Auto-Tune tunt nur Chips mit bekannten Grenzen.",
  no_tuning_fields: "Der Miner meldet Frequenz, Spannung oder Kernzahl nicht.",
  no_hashrate: "Der Miner meldet keine Hashrate. Starte ihn und verbinde einen Pool.",
  firmware_stopped: "Die Firmware des Miners hat das Mining angehalten (Überhitzung oder Pause).",
  empty_range: "Der gewählte Bereich ist leer.",
  overclock_disabled: "Übertakten ist im Miner ausgeschaltet. Bestätige unten, dass Auto-Tune es einschalten darf.",
  watt_limit_above_max_power: "Das Watt-Limit liegt über der Höchstleistung dieses Miners.",
  power_needs_expert: "Eine Leistungsgrenze über der bisherigen Schutzgrenze braucht den Expertenmodus.",
  busy: "Auf diesem Miner läuft schon Auto-Tune.",
  too_many: "Es laufen schon zu viele Auto-Tune-Läufe gleichzeitig.",
};

export const STATES: Record<string, { text: string; tone: Tone }> = {
  queued: { text: "Wartet", tone: "info" }, running: { text: "Läuft", tone: "info" }, recovering: { text: "Miner nicht erreichbar, Rücksetzen läuft", tone: "bad" },
  done: { text: "Fertig, bestes Ergebnis übernommen", tone: "ok" }, done_no_gain: { text: "Fertig, nichts Besseres gefunden", tone: "muted" },
  cancelled: { text: "Abgebrochen, Originalwerte zurück", tone: "warn" }, aborted: { text: "Abgebrochen (Schutz)", tone: "bad" },
  unreachable: { text: "Miner blieb nicht erreichbar", tone: "bad" }, interrupted: { text: "Unterbrochen (Neustart der App)", tone: "warn" },
};
export const ACTIVE = ["queued", "running", "recovering"];

export const PHASES: Record<string, string> = {
  queued: "Wartet", preflight: "Prüfen", baseline: "Startpunkt messen", coarse: "Grobsuche", fine: "Feinsuche", endurance: "Dauertest",
  apply: "Ergebnis übernehmen", cooldown: "Abkühlen nach Grenze", restore: "Originalwerte zurückschreiben", recover: "Miner nicht erreichbar", finished: "Beendet",
};

export const GOAL_LABELS: Record<string, string> = { efficient: "Effizient (wenig Watt je TH/s)", max: "Maximal (meiste TH/s)", balanced: "Ausgewogen", watt: "Watt-Limit (meiste TH/s unter einem Limit)" };

/** Punkte, die auf der "Pareto-Linie" liegen: kein anderer stabiler Punkt hat weniger Leistung und mehr Hashrate. */
export function paretoFront(points: TunePoint[]): TunePoint[] {
  const ok = points.filter((p) => p.status === "stable" && p.hash_ghs != null && p.power_w != null)
    .sort((a, b) => (a.power_w as number) - (b.power_w as number) || (b.hash_ghs as number) - (a.hash_ghs as number));
  const out: TunePoint[] = [];
  let best = -Infinity;
  for (const p of ok) if ((p.hash_ghs as number) > best) { out.push(p); best = p.hash_ghs as number; }
  return out;
}

export function scale(v: number, lo: number, hi: number, a: number, b: number): number {
  if (hi === lo) return (a + b) / 2;
  return a + ((v - lo) / (hi - lo)) * (b - a);
}

/** Farbe fuer Effizienz: wenig J/TH = gruen (Farbton 140), viel = gelb/orange (Farbton 40). */
export function effColor(eff: number | null | undefined, lo: number, hi: number): string {
  if (eff == null || !Number.isFinite(eff)) return "hsl(210 10% 60%)";
  const t = hi === lo ? 0 : Math.min(1, Math.max(0, (eff - lo) / (hi - lo)));
  return `hsl(${Math.round(140 - 100 * t)} 65% 42%)`;
}

export interface Cell { key: string; x: number; y: number; r: number; fill: string; stroke: string; status: TunePoint["status"]; point: TunePoint }

/** Heatmap: x = Frequenz, y = Spannung (oben hoch). Jeder gemessene Punkt ist ein Quadrat. */
export function heatmap(points: TunePoint[], w: number, h: number, pad = 34): { cells: Cell[]; fTicks: number[]; vTicks: number[]; fRange: [number, number]; vRange: [number, number] } {
  const fs = points.map((p) => p.f), vs = points.map((p) => p.v);
  const fLo = Math.min(...fs, Infinity), fHi = Math.max(...fs, -Infinity), vLo = Math.min(...vs, Infinity), vHi = Math.max(...vs, -Infinity);
  if (!points.length) return { cells: [], fTicks: [], vTicks: [], fRange: [0, 0], vRange: [0, 0] };
  const effs = points.filter((p) => p.status === "stable" && p.eff_jth != null).map((p) => p.eff_jth as number);
  const eLo = Math.min(...effs, Infinity), eHi = Math.max(...effs, -Infinity);
  const cells = points.map((p, i) => ({
    key: `${p.f}-${p.v}-${p.stage}-${i}`, x: scale(p.f, fLo, fHi, pad, w - pad), y: scale(p.v, vLo, vHi, h - pad, pad), r: 7,
    fill: p.status === "stable" ? effColor(p.eff_jth, eLo, eHi) : p.status === "limit" ? "hsl(30 90% 50%)" : "hsl(0 70% 50%)",
    stroke: p.stage === "endurance" ? "var(--text)" : "transparent", status: p.status, point: p,
  }));
  const ticks = (lo: number, hi: number, n: number) => Array.from(new Set(Array.from({ length: n }, (_, i) => Math.round(lo + ((hi - lo) * i) / (n - 1)))));
  return { cells, fTicks: ticks(fLo, fHi, 5), vTicks: ticks(vLo, vHi, 5), fRange: [fLo, fHi], vRange: [vLo, vHi] };
}

/** Beste Punkte nach Score (stabile), fuer die Tabelle. */
export function topPoints(points: TunePoint[], n = 12): TunePoint[] {
  return points.filter((p) => p.status === "stable" && (p.score ?? 0) > 0).sort((a, b) => (b.score ?? 0) - (a.score ?? 0)).slice(0, n);
}

export const RESULTS: Record<string, string> = {
  "applied the best tested setting": "Die beste getestete Einstellung wurde übernommen.",
  "applied the chosen setting": "Die gewählte Einstellung wurde übernommen.",
  "the chosen setting was not stable; the previous values were restored": "Die gewählte Einstellung war jetzt nicht stabil. Die vorherigen Werte wurden zurückgeschrieben.",
  "no better setting found; the starting values stay": "Nichts Besseres gefunden. Die Startwerte bleiben.",
};

export const CHOICE_LABELS: Record<string, string> = {
  winner: "Sieger nach Punkten (vom Lauf übernommen)", low: "Beste Hashrate bei wenig Watt", mid: "Beste Hashrate bei mittlerer Wattzahl",
};
