// Anzeigeformate. Reine Funktionen (getestet).
import { decimalSep, locale, tr } from "./i18n.ts";
import type { Tone } from "./types.ts";

const dash = "–";
export function num(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return dash;
  return v.toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/** AxeOS meldet die Hashrate in GH/s. */
export function hashrate(ghs: number | null | undefined): string {
  if (ghs === null || ghs === undefined || !Number.isFinite(ghs)) return dash;
  if (ghs >= 1000) return `${num(ghs / 1000, 2)} TH/s`;
  return `${num(ghs, 1)} GH/s`;
}

export const temp = (v: number | null | undefined) => (v === null || v === undefined ? dash : `${num(v, 1)} °C`);
export const watts = (v: number | null | undefined) => (v === null || v === undefined ? dash : `${num(v, 1)} W`);
export const mhz = (v: number | null | undefined) => (v === null || v === undefined ? dash : `${num(v, 0)} MHz`);
export const mv = (v: number | null | undefined) => (v === null || v === undefined ? dash : `${num(v, 0)} mV`);

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return dash;
  const d = Math.floor(seconds / 86400), h = Math.floor((seconds % 86400) / 3600), m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d} d ${h} h`;
  if (h > 0) return `${h} h ${m} min`;
  return `${m} min`;
}

export function ago(ts: number | null | undefined, now = Date.now() / 1000): string {
  if (!ts) return tr("nie");
  const s = Math.max(0, Math.round(now - ts));
  if (s < 60) return tr("vor {n} s", { n: s });
  if (s < 3600) return tr("vor {n} min", { n: Math.round(s / 60) });
  if (s < 86400) return tr("vor {n} h", { n: Math.round(s / 3600) });
  return tr("vor {n} Tagen", { n: Math.round(s / 86400) });
}

export function dateTime(ts: number): string {
  return new Date(ts * 1000).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" });
}

/** Ton fuer einen Messwert gegen seine Grenze: ab 90 % gelb, darueber rot. */
export function limitTone(v: number | null | undefined, limit: number): Tone | undefined {
  if (v === null || v === undefined) return undefined;
  if (v > limit) return "bad";
  if (v >= limit * 0.9) return "warn";
  return "ok";
}

export function poolText(p: { url: string; port: number | string; name: string | null } | null): string {
  if (!p) return dash;
  return p.name ? `${p.name} (${p.url}:${p.port})` : `${p.url}:${p.port}`;
}

/** Schwierigkeit kurz: 62795992686 -> "62,8 G". Texte wie "1.2G" bleiben, wie der Miner sie meldet. */
export function diffText(v: unknown): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return v === null || v === undefined || v === "" ? dash : String(v);
  const units = ["", "k", "M", "G", "T", "P", "E"];
  let i = 0, x = v;
  while (x >= 1000 && i < units.length - 1) { x /= 1000; i++; }
  return i === 0 ? num(x, 0) : `${num(x, 1)} ${units[i]}`;
}

export function valueText(v: unknown): string {
  if (v === null || v === undefined || v === "") return dash;
  if (typeof v === "number") return String(v).replace(".", decimalSep());
  if (typeof v === "boolean") return v ? tr("ja") : tr("nein");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}
