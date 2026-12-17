import { test } from "node:test";
import assert from "node:assert/strict";
import { EN } from "../src/lib/en.ts";
import { ACTIVE, CHOICE_LABELS, GOAL_LABELS, PHASES, PROBLEMS, RESULTS, STATES, effColor, heatmap, paretoFront, scale, topPoints } from "../src/lib/autotune.ts";
import { parseHash } from "../src/App.tsx";
import type { TunePoint } from "../src/lib/types.ts";

const P = (f: number, v: number, hash: number, power: number, over: Partial<TunePoint> = {}): TunePoint => ({
  f, v, stage: "coarse", status: "stable", hash_ghs: hash, power_w: power, eff_jth: power / (hash / 1000), score: hash / power, ts: 0, ...over,
});

test("every Auto-Tune text from the lookup tables has an English translation", () => {
  const all = [...Object.values(PROBLEMS), ...Object.values(PHASES), ...Object.values(GOAL_LABELS), ...Object.values(RESULTS), ...Object.values(CHOICE_LABELS), ...Object.values(STATES).map((s) => s.text)];
  assert.deepEqual(all.filter((t) => !(t in EN)), []);
});

test("route autotune exists and takes a run id", () => {
  assert.deepEqual(parseHash("#/autotune/12"), { route: "autotune", arg: "12" });
});

test("pareto front keeps only points no other point beats on both power and hashrate", () => {
  const pts = [P(500, 1100, 1000, 12), P(550, 1150, 1100, 14), P(560, 1200, 1050, 15), P(600, 1250, 1200, 18), P(1, 1, 9999, 1, { status: "unstable" })];
  assert.deepEqual(paretoFront(pts).map((p) => p.f), [500, 550, 600]);
});

test("top points are stable ones sorted by score", () => {
  const pts = [P(500, 1100, 1000, 12), P(550, 1150, 1100, 20), P(560, 1200, 1050, 15, { status: "limit", score: 0 })];
  assert.deepEqual(topPoints(pts).map((p) => p.f), [500, 550]);
});

test("heatmap maps every point inside the drawing area and colours by status", () => {
  const pts = [P(500, 1100, 1000, 12), P(600, 1250, 1200, 18), P(650, 1250, 0, 0, { status: "unstable", hash_ghs: null, power_w: null, eff_jth: null }), P(625, 1200, 0, 0, { status: "limit" })];
  const m = heatmap(pts, 560, 340);
  assert.equal(m.cells.length, 4);
  for (const c of m.cells) { assert.ok(c.x >= 34 && c.x <= 526); assert.ok(c.y >= 34 && c.y <= 306); }
  assert.equal(m.cells[2]!.fill, "hsl(0 70% 50%)");
  assert.equal(m.cells[3]!.fill, "hsl(30 90% 50%)");
  assert.deepEqual(m.fRange, [500, 650]);
  assert.deepEqual(heatmap([], 560, 340).cells, []);
});

test("scale and colour helpers", () => {
  assert.equal(scale(5, 0, 10, 0, 100), 50);
  assert.equal(scale(5, 5, 5, 0, 100), 50);
  assert.equal(effColor(10, 10, 20), "hsl(140 65% 42%)");
  assert.equal(effColor(20, 10, 20), "hsl(40 65% 42%)");
  assert.equal(effColor(null, 10, 20), "hsl(210 10% 60%)");
  assert.deepEqual(ACTIVE, ["queued", "running", "recovering"]);
});
