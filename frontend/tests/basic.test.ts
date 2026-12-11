import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { EN } from "../src/lib/en.ts";
import { setLang, tr } from "../src/lib/i18n.ts";
import { ago, hashrate, limitTone, poolText, valueText } from "../src/lib/format.ts";
import { ApiClient, ApiRequestError } from "../src/lib/api.ts";
import { parseHash } from "../src/App.tsx";
import { resultNote } from "../src/views/Miners.tsx";
import { describe as describeChange } from "../src/views/Log.tsx";

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => { const p = join(dir, f); return statSync(p).isDirectory() ? files(p) : /\.tsx?$/.test(f) ? [p] : []; });
}

test("every tr() text has an English translation", () => {
  const src = join(process.cwd(), "src");
  const missing: string[] = [];
  for (const f of files(src)) {
    for (const m of readFileSync(f, "utf8").matchAll(/tr\(\s*"((?:[^"\\]|\\.)*)"/g)) if (!(m[1]! in EN)) missing.push(m[1]!);
  }
  assert.deepEqual(missing, []);
});

test("tr switches language and fills placeholders", () => {
  setLang("en");
  assert.equal(tr("Auf {n} Miner übernehmen", { n: 3 }), "Apply to 3 miners");
  setLang("de");
  assert.equal(tr("Auf {n} Miner übernehmen", { n: 3 }), "Auf 3 Miner übernehmen");
});

test("formats", () => {
  setLang("de");
  assert.equal(hashrate(1071), "1,07 TH/s");
  assert.equal(hashrate(512.34), "512,3 GH/s");
  assert.equal(hashrate(null), "–");
  assert.equal(limitTone(70, 68), "bad");
  assert.equal(limitTone(62, 68), "warn");
  assert.equal(limitTone(50, 68), "ok");
  assert.equal(poolText({ url: "10.0.0.2", port: 9876, name: "BTC" }), "BTC (10.0.0.2:9876)");
  assert.equal(valueText(1.5), "1,5");
  assert.equal(ago(100, 130), "vor 30 s");
});

test("hash routes", () => {
  assert.deepEqual(parseHash("#/miner/3"), { route: "miner", arg: "3" });
  assert.deepEqual(parseHash("#/unbekannt"), { route: "uebersicht", arg: null });
  assert.deepEqual(parseHash(""), { route: "uebersicht", arg: null });
});

test("write results become clear notes", () => {
  setLang("de");
  assert.equal(resultNote({ ok: false, changed: {}, not_applied: { stratumURL: ["a", "b"] }, restarted: false, restart_needed: false })?.tone, "bad");
  assert.equal(resultNote({ ok: true, changed: {}, not_applied: {}, restarted: false, restart_needed: false })?.tone, "info");
  assert.match(resultNote({ ok: true, changed: { a: [1, 2] }, not_applied: {}, restarted: true, restart_needed: false })!.text, /startet neu/);
  assert.equal(resultNote({ ok: true, changed: { a: [1, 2] }, not_applied: {}, restarted: false, restart_needed: true })?.tone, "warn");
  const d = describeChange({ id: 1, ts: 0, miner_id: 1, miner_name: "g", action: "pools", ok: true, detail: { changed: { stratumPort: [1, 2] }, main: "BTC", restarted: true } });
  assert.equal(d, "stratumPort: 1 → 2 · Hauptpool: BTC · neu gestartet");
});

test("api client sends JSON and maps errors", async () => {
  const calls: Array<{ url: string; init: RequestInit }> = [];
  const fake = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    if (url.includes("/api/pools")) return new Response(JSON.stringify({ error: "bad_address", message: "nope", details: { user: "x" } }), { status: 400 });
    return new Response(JSON.stringify({ results: [] }), { status: 200 });
  }) as unknown as typeof fetch;
  const api = new ApiClient({ fetch: fake });
  await api.assign([1, 2], 5, 0, true);
  assert.equal(calls[0]!.url, "/api/assign");
  assert.deepEqual(JSON.parse(String(calls[0]!.init.body)), { miner_ids: [1, 2], main_pool_id: 5, fallback_pool_id: 0, restart: true });
  await assert.rejects(api.createPool({ name: "a", coin: "BTC", url: "x", port: 1, user: "u", tls: false }),
    (e: unknown) => e instanceof ApiRequestError && e.code === "bad_address" && e.details?.["user"] === "x");
});

test("difficulty is shortened", async () => {
  const { diffText } = await import("../src/lib/format.ts");
  setLang("de");
  assert.equal(diffText(62795992686), "62,8 G");
  assert.equal(diffText(142177), "142,2 k");
  assert.equal(diffText("1.2G"), "1.2G");
  assert.equal(diffText(null), "–");
});
