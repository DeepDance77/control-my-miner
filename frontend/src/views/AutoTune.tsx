import { useEffect, useMemo, useState } from "react";
import { useApp, useLoad } from "../store.tsx";
import { getLang, tr } from "../lib/i18n.ts";
import { dateTime, hashrate, mhz, mv, num, temp, watts } from "../lib/format.ts";
import { ACTIVE, CHOICE_LABELS, GOAL_LABELS, RESULTS, PHASES, PROBLEMS, STATES, heatmap, paretoFront, scale, topPoints } from "../lib/autotune.ts";
import type { DisclaimerText, MinerSummary, TuneInfo, TunePoint, TunePreview, TuneRun } from "../lib/types.ts";
import { Badge, Cards, Confirm, Field, Loading, Message, Panel, Table, errorText } from "../ui.tsx";

type Note = { tone: "ok" | "warn" | "bad" | "info"; text: string } | null;

function RescueBox() {
  return (
    <details>
      <summary>{tr("Rettungsanleitung: Der Miner antwortet nicht mehr")}</summary>
      <ol>
        <li>{tr("Netzteil abziehen, mindestens 10 Sekunden warten, den Miner abkühlen lassen und wieder einstecken.")}</li>
        <li>{tr("ControlMyMiner versucht nach einem Verbindungsverlust bis zu 15 Minuten lang, alle 30 Sekunden die Originalwerte zurückzuschreiben. Das passiert auch nach einem Neustart der App.")}</li>
        <li>{tr("Hat die Firmware wegen Überhitzung abgeschaltet (Sicherheitsmodus), bleibt der Lüfter oft auf 100 %. Erst abkühlen lassen, dann neu starten.")}</li>
        <li>{tr("Läuft der Miner danach noch mit hohen Werten: Öffne die AxeOS-Seite des Miners (http://<IP>) und trage die Originalwerte von Hand ein. Sie stehen im Lauf unter „Originalwerte“ und im Protokoll.")}</li>
        <li>{tr("Ist der Miner im WLAN nicht mehr zu finden: IP-Adresse im Router prüfen. Hilft das nicht, die Anleitung der Firmware zum Zurücksetzen nutzen.")}</li>
        <li>{tr("Bei Rauch, Geruch oder Hitze: Strom sofort trennen.")}</li>
      </ol>
    </details>
  );
}

/** Warnung vor dem ersten Start: Kaestchen und Eingabe von EIGENE GEFAHR / AT MY OWN RISK. */
function Gate({ info, onDone }: { info: TuneInfo; onDone: () => void }) {
  const { api } = useApp();
  const lang = getLang();
  const t: DisclaimerText = info.disclaimer[lang];
  const [box, setBox] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ok = box && phrase.trim().length > 0;
  const submit = async () => {
    setBusy(true);
    try { await api.autotuneAck(phrase, lang); setErr(null); onDone(); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <Panel title={t.title}>
      <div className="banner bad" role="alert" data-testid="disclaimer">
        {t.paragraphs.map((p, i) => <p key={i}>{p}</p>)}
      </div>
      <Field id="atbox" label={t.checkbox} check><input id="atbox" type="checkbox" checked={box} onChange={(e) => setBox(e.target.checked)} /></Field>
      <Field id="atphrase" label={t.type_prompt} error={err ?? undefined}>
        <input id="atphrase" type="text" autoComplete="off" value={phrase} placeholder={t.phrase} onChange={(e) => setPhrase(e.target.value)} />
      </Field>
      <p className="muted">{t.precedence}</p>
      <button type="button" className="btn danger" disabled={!ok || busy} onClick={submit}>{busy ? tr("Bitte warten …") : tr("Ich habe verstanden, Auto-Tune freischalten")}</button>
    </Panel>
  );
}

function ProblemList({ pv }: { pv: TunePreview }) {
  return (
    <>
      {pv.problems.map((p) => <Message key={p} tone="bad">{PROBLEMS[p] ? tr(PROBLEMS[p]) : p}</Message>)}
      {pv.warnings.map((w) => (
        <Message key={w} tone="warn">{w.startsWith("over_limit_now")
          ? tr("Der Miner liegt gerade schon über einer Schutzgrenze ({what}). Auto-Tune startet deshalb von den Werksdaten.", { what: w.split(": ")[1] ?? "" })
          : w}</Message>
      ))}
    </>
  );
}

function StartPanel({ info, miners, onStarted }: { info: TuneInfo; miners: MinerSummary[]; onStarted: (ids: number[]) => void }) {
  const { api, reload } = useApp();
  const lang = getLang();
  const t = info.disclaimer[lang];
  const free = miners.filter((m) => !(m.autotune?.state && ACTIVE.includes(m.autotune.state)));
  const [sel, setSel] = useState<number[]>([]);
  const [goal, setGoal] = useState("balanced");
  const [watt, setWatt] = useState("");
  const [preset, setPreset] = useState("thorough");
  const [minutes, setMinutes] = useState(30);
  const [ambient, setAmbient] = useState("");
  const [range, setRange] = useState({ f_min: "", f_max: "", v_min: "", v_max: "", power_min: "", power_max: "" });
  const [oc, setOc] = useState(false);
  const [watch, setWatch] = useState(true);
  const [expert, setExpert] = useState(false);
  const [expertPhrase, setExpertPhrase] = useState("");
  const [pv, setPv] = useState<TunePreview | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>(null);
  const first = sel[0];
  const q = useMemo(() => ({ miner_id: first, expert: expert ? 1 : undefined, preset, endurance_minutes: minutes, ...Object.fromEntries(Object.entries(range).filter(([, v]) => v !== "")) }), [first, expert, preset, minutes, range]);
  useEffect(() => {
    if (!first) { setPv(null); return; }
    let alive = true;
    api.autotunePreview(q).then((r) => { if (alive) setPv(r); }, () => { if (alive) setPv(null); });
    return () => { alive = false; };
  }, [api, q, first]);
  const toggle = (id: number) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const num0 = (v: string) => (v === "" ? null : Number(v));
  const needOc = Boolean(pv?.needs_overclock_enable);
  const ready = sel.length > 0 && (goal !== "watt" || Number(watt) > 0) && (!expert || expertPhrase.trim() !== "") && (!needOc || oc) && !(pv && pv.problems.length);
  const go = async () => {
    setBusy(true);
    try {
      const res = await api.autotuneStart({
        miner_ids: sel, goal, watt_limit: goal === "watt" ? Number(watt) : null, preset, endurance_minutes: minutes, ambient_c: num0(ambient),
        f_min: num0(range.f_min), f_max: num0(range.f_max), v_min: num0(range.v_min), v_max: num0(range.v_max), power_min: num0(range.power_min), power_max: num0(range.power_max),
        enable_overclock: oc, watch_after: watch, expert, expert_phrase: expert ? expertPhrase : undefined, lang,
      });
      const bad = res.results.filter((r) => !r.ok);
      const good = res.results.filter((r) => r.ok);
      setNote(bad.length
        ? { tone: good.length ? "warn" : "bad", text: bad.map((r) => `${r.name}: ${(r.problems ?? []).map((p) => (PROBLEMS[p] ? tr(PROBLEMS[p]) : p)).join(" ")}`).join(" · ") }
        : { tone: "ok", text: tr("Auto-Tune läuft. Lass die Miner dabei nicht unbeaufsichtigt.") });
      if (good.length) onStarted(good.map((r) => r.run_id as number));
      setConfirm(false);
      await reload();
    } catch (e) { setNote({ tone: "bad", text: errorText(e) }); setConfirm(false); } finally { setBusy(false); }
  };
  return (
    <Panel title={tr("Auto-Tune starten")}>
      <Message tone="warn">{tr("Auto-Tune verändert Frequenz und Spannung über die Herstellervorgaben hinaus. Nutzung auf eigene Gefahr. Nicht unbeaufsichtigt laufen lassen.")}</Message>
      <h3>{tr("Miner")}</h3>
      {free.length === 0 ? <p className="muted">{tr("Kein freier Miner. Füge unter „Miner“ einen hinzu.")}</p> : (
        <div className="checklist">
          {free.map((m) => (
            <Field key={m.id} id={`atm${m.id}`} check label={`${m.name} · ${m.asic ?? "?"} · ${mhz(m.frequency)} / ${mv(m.core_voltage)}${m.online ? "" : " · " + tr("nicht erreichbar")}`}>
              <input id={`atm${m.id}`} type="checkbox" disabled={!m.online} checked={sel.includes(m.id)} onChange={() => toggle(m.id)} />
            </Field>
          ))}
        </div>
      )}
      <div className="grid2">
        <Field id="atgoal" label={tr("Ziel")}>
          <select id="atgoal" value={goal} onChange={(e) => setGoal(e.target.value)}>{info.goals.map((g) => <option key={g} value={g}>{tr(GOAL_LABELS[g] ?? g)}</option>)}</select>
        </Field>
        {goal === "watt" ? (
          <Field id="atwatt" label={tr("Watt-Limit")} help={tr("Nur Einstellungen, die im Mittel darunter bleiben.")}>
            <input id="atwatt" type="number" min={1} value={watt} onChange={(e) => setWatt(e.target.value)} />
          </Field>
        ) : null}
        <Field id="atpreset" label={tr("Tempo")} help={tr("Gründlich: 2 Minuten Einschwingzeit und 2 Minuten Messung je Punkt. Schnell: 75 s und 60 s.")}>
          <select id="atpreset" value={preset} onChange={(e) => setPreset(e.target.value)}>
            <option value="thorough">{tr("Gründlich")}</option><option value="quick">{tr("Schnell")}</option>
          </select>
        </Field>
        <Field id="atmin" label={tr("Dauertest je Kandidat")} help={tr("Die drei besten Einstellungen laufen je so lange.")}>
          <select id="atmin" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>{[30, 45, 60].map((n) => <option key={n} value={n}>{n} {tr("Minuten")}</option>)}</select>
        </Field>
        <Field id="atamb" label={tr("Raumtemperatur in °C (optional)")} help={tr("Wird mit dem Ergebnis gespeichert. Ein Ergebnis aus dem Winter passt im Sommer nicht mehr, dann neu tunen.")}>
          <input id="atamb" type="number" value={ambient} onChange={(e) => setAmbient(e.target.value)} />
        </Field>
      </div>
      <h3>{tr("Bereich eingrenzen (optional)")}</h3>
      <p className="muted">{tr("Leer lassen = voller erlaubter Bereich. Wähle zuerst einen Miner, dann siehst du die erlaubten Werte.")}</p>
      <div>
        <div className="grid2">
          {([["f_min", "Frequenz von (MHz)"], ["f_max", "Frequenz bis (MHz)"], ["v_min", "Spannung von (mV)"], ["v_max", "Spannung bis (mV)"]] as const).map(([k, label]) => (
            <Field key={k} id={`at${k}`} label={tr(label)} help={pv?.ranges ? tr("Erlaubt: {lo} bis {hi}", { lo: String(pv.ranges[k]), hi: String(pv.ranges.hard[k]) }) : undefined}>
              <input id={`at${k}`} type="number" value={range[k]} placeholder={pv?.ranges ? String(pv.ranges[k]) : ""} onChange={(e) => setRange({ ...range, [k]: e.target.value })} />
            </Field>
          ))}
        </div>
        <Field id="atpmin" label={tr("Leistung von (W)")} help={tr("Einstellungen mit weniger Leistung werden nicht als Ergebnis gewählt.")}>
          <input id="atpmin" type="number" min={1} value={range.power_min} onChange={(e) => setRange({ ...range, power_min: e.target.value })} />
        </Field>
        <Field id="atpmax" label={tr("Leistung bis (W)")} help={pv ? tr("Im Normalmodus höchstens {w} W (Werksgrenze). Höher nur mit Expertenmodus; der Wert wird dann wie im Miner-Tab als Schutzgrenze gespeichert.", { w: num(pv.limits.max_power, 0) }) : undefined}>
          <input id="atpmax" type="number" min={1} value={range.power_max} placeholder={pv ? String(pv.limits.max_power) : ""} onChange={(e) => setRange({ ...range, power_max: e.target.value })} />
        </Field>
        <p className="muted">{tr("Auto-Tune geht nie über die harten Grenzen des Chips hinaus, auch wenn du hier mehr einträgst.")}</p>
      </div>
      <Field id="atwatch" check label={tr("Danach Wächter-Modus einschalten (regelt bei Hitze nach)")}><input id="atwatch" type="checkbox" checked={watch} onChange={(e) => setWatch(e.target.checked)} /></Field>
      {needOc ? <Field id="atoc" check label={tr("Übertakten ist im Miner aus. Auto-Tune darf es einschalten.")}><input id="atoc" type="checkbox" checked={oc} onChange={(e) => setOc(e.target.checked)} /></Field> : null}
      <Field id="atexp" check label={tr("Expertenmodus (Bereiche über den Standard-Grenzen)")}><input id="atexp" type="checkbox" checked={expert} onChange={(e) => setExpert(e.target.checked)} /></Field>
      {expert ? (
        <div className="banner bad" role="alert">
          <b>{t.expert_title}</b>
          <p>{t.expert_text}</p>
          <Field id="atexpphrase" label={t.expert_prompt}><input id="atexpphrase" type="text" autoComplete="off" value={expertPhrase} placeholder={t.expert_phrase} onChange={(e) => setExpertPhrase(e.target.value)} /></Field>
        </div>
      ) : null}
      {pv ? (
        <>
          <ProblemList pv={pv} />
          {pv.ranges ? (
            <Cards cards={[
              { key: "rf", label: tr("Frequenz-Bereich"), value: `${pv.ranges.f_min}–${pv.ranges.f_max} MHz`, hint: tr("Werksdaten: {f} / {v}", { f: mhz(pv.stock?.f), v: mv(pv.stock?.v) }) },
              { key: "rv", label: tr("Spannungs-Bereich"), value: `${pv.ranges.v_min}–${pv.ranges.v_max} mV` },
              { key: "lt", label: tr("Abbruch bei"), value: `${num(Math.min(pv.limits.max_temp, 72), 0)} °C / ${num(Math.min(pv.limits.max_vr_temp, 100), 0)} °C / ${num(pv.limits.max_power, 0)} W`, hint: tr("Chip / Spannungsregler / Leistung. Änderbar unter „Miner“.") },
              { key: "est", label: tr("Dauer (geschätzt)"), value: pv.estimate_minutes ? `${Math.round(pv.estimate_minutes / 6) / 10} h` : "–", hint: tr("Je Miner, mehrere Miner laufen parallel.") },
            ]} />
          ) : null}
        </>
      ) : null}
      {note ? <Message tone={note.tone}>{note.text}</Message> : null}
      <button type="button" className="btn" disabled={!ready || busy} onClick={() => setConfirm(true)}>{tr("Auto-Tune starten")}</button>
      {confirm ? (
        <Confirm title={tr("Auto-Tune jetzt starten?")} confirmText={tr("Starten")} danger busy={busy} onConfirm={go} onCancel={() => setConfirm(false)}>
          <p>{tr("Die Miner werden gleich über die Herstellervorgaben hinaus betrieben. Bleibe in der Nähe, nutze einen nicht brennbaren Untergrund und einen Rauchmelder. Die Originalwerte werden gesichert und bei Abbruch zurückgeschrieben.")}</p>
          <p>{tr("Bis zu {n} Miner, Ziel: {goal}.", { n: sel.length, goal: tr(GOAL_LABELS[goal] ?? goal) })}</p>
        </Confirm>
      ) : null}
    </Panel>
  );
}

export function Heatmap({ points }: { points: TunePoint[] }) {
  const W = 560, H = 340;
  const m = useMemo(() => heatmap(points, W, H), [points]);
  if (!m.cells.length) return <p className="muted">{tr("Noch keine Messpunkte.")}</p>;
  const pad = 34;
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={tr("Heatmap: Frequenz gegen Spannung")}>
        <rect x={pad} y={pad / 2} width={W - 2 * pad} height={H - 1.5 * pad} fill="none" stroke="var(--border)" />
        {m.fTicks.map((f) => <text key={`f${f}`} x={scale(f, m.fRange[0], m.fRange[1], pad, W - pad)} y={H - 8} textAnchor="middle" fontSize="11" fill="var(--muted)">{f}</text>)}
        {m.vTicks.map((v) => <text key={`v${v}`} x={pad - 6} y={scale(v, m.vRange[0], m.vRange[1], H - pad, pad) + 4} textAnchor="end" fontSize="11" fill="var(--muted)">{v}</text>)}
        <text x={W / 2} y={H - 0} textAnchor="middle" fontSize="11" fill="var(--muted)">{tr("Frequenz (MHz)")}</text>
        <text x={8} y={14} fontSize="11" fill="var(--muted)">{tr("Spannung (mV)")}</text>
        {m.cells.map((c) => (
          <rect key={c.key} x={c.x - c.r} y={c.y - c.r} width={2 * c.r} height={2 * c.r} rx={3} fill={c.fill} stroke={c.stroke} strokeWidth={2} fillOpacity={0.9}>
            <title>{`${c.point.f} MHz / ${c.point.v} mV – ${c.status === "stable" ? tr("stabil") : c.status === "limit" ? tr("Grenze erreicht") : tr("instabil")}${c.point.hash_ghs != null ? ` · ${hashrate(c.point.hash_ghs)} · ${watts(c.point.power_w)} · ${num(c.point.eff_jth, 2)} J/TH` : ""}`}</title>
          </rect>
        ))}
      </svg>
      <figcaption className="muted">{tr("Grün = stabil (je grüner, desto effizienter), orange = Temperatur-/Leistungsgrenze erreicht, rot = instabil, dicker Rand = Dauertest.")}</figcaption>
    </figure>
  );
}

export function EfficiencyCurve({ points, winner }: { points: TunePoint[]; winner: { f: number; v: number } | null }) {
  const W = 560, H = 300, pad = 40;
  const stable = points.filter((p) => p.status === "stable" && p.hash_ghs != null && p.power_w != null);
  if (stable.length < 2) return <p className="muted">{tr("Noch zu wenige stabile Punkte für die Kurve.")}</p>;
  const hs = stable.map((p) => (p.hash_ghs as number) / 1000), ps = stable.map((p) => p.power_w as number);
  const [hLo, hHi, pLo, pHi] = [Math.min(...hs), Math.max(...hs), Math.min(...ps), Math.max(...ps)];
  const X = (p: number) => scale(p, pLo, pHi, pad, W - pad / 2), Y = (h: number) => scale(h, hLo, hHi, H - pad, pad / 2);
  const front = paretoFront(points);
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={tr("Effizienzkurve: Hashrate gegen Leistung")}>
        <rect x={pad} y={pad / 2} width={W - 1.5 * pad} height={H - 1.5 * pad} fill="none" stroke="var(--border)" />
        <text x={W / 2} y={H - 6} textAnchor="middle" fontSize="11" fill="var(--muted)">{tr("Leistung (W)")}: {num(pLo, 1)} – {num(pHi, 1)}</text>
        <text x={6} y={12} fontSize="11" fill="var(--muted)">{tr("Hashrate (TH/s)")}: {num(hLo, 2)} – {num(hHi, 2)}</text>
        <polyline fill="none" stroke="var(--accent)" strokeWidth={2} points={front.map((p) => `${X(p.power_w as number)},${Y((p.hash_ghs as number) / 1000)}`).join(" ")} />
        {stable.map((p, i) => {
          const win = winner && p.f === winner.f && p.v === winner.v;
          return (
            <circle key={i} cx={X(p.power_w as number)} cy={Y((p.hash_ghs as number) / 1000)} r={win ? 7 : 4} fill={win ? "var(--ok)" : "var(--accent)"} fillOpacity={win ? 1 : 0.55} stroke={win ? "var(--text)" : "none"}>
              <title>{`${p.f} MHz / ${p.v} mV · ${hashrate(p.hash_ghs)} · ${watts(p.power_w)} · ${num(p.eff_jth, 2)} J/TH`}</title>
            </circle>
          );
        })}
      </svg>
      <figcaption className="muted">{tr("Die Linie verbindet die besten Punkte: mehr Hashrate gibt es nur mit mehr Leistung. Der große grüne Punkt ist das Ergebnis.")}</figcaption>
    </figure>
  );
}

function RunDetail({ id }: { id: number }) {
  const { api, reload } = useApp();
  const run = useLoad((a) => a.autotuneRun(id), [id], true);
  const [note, setNote] = useState<Note>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [pick, setPick] = useState<string | null>(null);
  if (run.error) return <Message tone="bad">{run.error}</Message>;
  const r: TuneRun | null = run.data;
  if (!r) return <Loading />;
  const st = STATES[r.state] ?? { text: r.state, tone: "muted" as const };
  const active = ACTIVE.includes(r.state);
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); setNote({ tone: "ok", text: ok }); run.reload(); await reload(); } catch (e) { setNote({ tone: "bad", text: errorText(e) }); }
  };
  const base = r.baseline, w = r.winner;
  return (
    <Panel title={`${tr("Lauf")} #${r.id} · ${r.miner_name}`} actions={<Badge tone={st.tone}>{tr(st.text)}</Badge>}>
      {note ? <Message tone={note.tone}>{note.text}</Message> : null}
      {active ? (
        <>
          <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={r.progress_pct ?? 0}><div style={{ width: `${r.progress_pct ?? 0}%` }} /></div>
          <p>{tr(PHASES[r.phase ?? ""] ?? String(r.phase))}{r.phase_detail ? ` · ${r.phase_detail}` : ""} · {r.progress_pct ?? 0} %</p>
          {r.current ? (
            <Cards cards={[
              { key: "fv", label: tr("Jetzt"), value: `${num(r.current.f, 0)} MHz / ${num(r.current.v, 0)} mV` },
              { key: "h", label: tr("Hashrate"), value: hashrate(r.current.hash), hint: r.current.ratio != null ? tr("{p} % der Sollwert", { p: num(r.current.ratio * 100, 1) }) : undefined },
              { key: "t", label: tr("Temperatur Chip / Regler"), value: `${temp(r.current.temp)} / ${temp(r.current.vr)}` },
              { key: "p", label: tr("Leistung"), value: watts(r.current.power) },
            ]} />
          ) : null}
          <div className="row"><button type="button" className="btn danger" onClick={() => act(() => api.autotuneCancel(r.id), tr("Abbruch angefordert. Die Originalwerte werden zurückgeschrieben."))}>{tr("Abbrechen und Originalwerte zurück")}</button></div>
        </>
      ) : null}
      {r.abort ? <Message tone={r.state === "cancelled" ? "warn" : "bad"}>{r.abort.message}</Message> : null}
      {["unreachable", "recovering", "aborted"].includes(r.state) ? <RescueBox /> : null}
      {r.result && !active ? <Message tone={r.state === "done" ? "ok" : "info"}>{tr(RESULTS[r.result.message] ?? r.result.message)}{r.result.gain ? ` (${tr("Hashrate {h} %, Leistung {p} %", { h: num(r.result.gain.hash_pct, 1), p: num(r.result.gain.power_pct, 1) })})` : ""}</Message> : null}
      {w && base ? (
        <Cards cards={[
          { key: "wf", label: tr("Ergebnis"), value: `${num(w["f"], 0)} MHz / ${num(w["v"], 0)} mV`, tone: "ok" },
          { key: "wh", label: tr("Hashrate"), value: hashrate(w["hash_ghs"]), hint: tr("vorher {x}", { x: hashrate(base["hash_ghs"]) }) },
          { key: "wp", label: tr("Leistung"), value: watts(w["power_w"]), hint: tr("vorher {x}", { x: watts(base["power_w"]) }) },
          { key: "we", label: tr("Effizienz"), value: `${num(w["eff_jth"], 2)} J/TH`, hint: tr("vorher {x}", { x: `${num(base["eff_jth"], 2)} J/TH` }) },
          { key: "wt", label: tr("Temperatur Chip / Regler"), value: `${temp(w["temp_max"])} / ${temp(w["vr_max"])}` },
        ]} />
      ) : null}
      {!active && r.choices.length > 1 ? (
        <>
          <h3>{tr("Weitere Ergebnisse zur Auswahl")}</h3>
          <p className="muted">{tr("Der Sieger nach Punkten ist schon übernommen. Du kannst stattdessen eine sparsamere Einstellung wählen. Der Miner fährt dann in kleinen Schritten dorthin und prüft kurz nach; ist sie nicht stabil, kommen die vorherigen Werte zurück. Punkte ohne Dauertest sind nur kurz gemessen.")}</p>
          <Table head={[{ text: tr("Auswahl") }, { text: "MHz", num: true }, { text: "mV", num: true }, { text: tr("Hashrate"), num: true }, { text: "W", num: true }, { text: "J/TH", num: true }, { text: tr("Chip °C"), num: true }, { text: tr("Geprüft") }, { text: "" }]}
            rows={r.choices.map((c) => [tr(CHOICE_LABELS[c.key] ?? c.key), c.f, c.v, hashrate(c.hash_ghs), num(c.power_w, 1), num(c.eff_jth, 2), num(c.temp_max, 1),
              c.tested === "endurance" ? tr("Dauertest") : tr("Kurzmessung"),
              <button key="b" type="button" className="btn secondary" onClick={() => setPick(c.key)}>{tr("Übernehmen")}</button>])} empty="" />
        </>
      ) : null}
      {pick ? (
        <Confirm title={tr("Diese Einstellung übernehmen?")} confirmText={tr("Übernehmen")} danger onConfirm={async () => {
          const key = pick; setPick(null);
          try { const res = await api.autotuneApply(r.id, key); setNote({ tone: "ok", text: tr("Der Miner fährt jetzt zur gewählten Einstellung.") }); window.location.hash = `#/autotune/${res.run_id}`; await reload(); }
          catch (e) { setNote({ tone: "bad", text: errorText(e) }); }
        }} onCancel={() => setPick(null)}>
          <p>{tr("Der Miner wird in kleinen Schritten auf diese Werte gestellt. Bleibe in der Nähe. Die Schutzgrenzen gelten weiter.")}</p>
        </Confirm>
      ) : null}
      <h3>{tr("Heatmap")}</h3>
      <Heatmap points={r.points} />
      <h3>{tr("Effizienzkurve")}</h3>
      <EfficiencyCurve points={r.points} winner={w ? { f: Number(w["f"]), v: Number(w["v"]) } : null} />
      {r.candidates.length ? (
        <>
          <h3>{tr("Dauertest")}</h3>
          <Table head={[{ text: tr("Einstellung") }, { text: tr("Ergebnis") }, { text: tr("Score"), num: true }, { text: tr("Grund") }]}
            rows={r.candidates.map((c) => [`${c.f} MHz / ${c.v} mV`, c.status === "passed" ? tr("bestanden") : c.status === "failed" ? tr("durchgefallen") : c.status === "running" ? tr("läuft") : tr("wartet"), num(c.score, 3), (c.reason ?? []).join("; ") || "–"])}
            empty="" />
        </>
      ) : null}
      <h3>{tr("Beste Punkte")}</h3>
      <Table head={[{ text: tr("Stufe") }, { text: "MHz", num: true }, { text: "mV", num: true }, { text: tr("Hashrate"), num: true }, { text: "W", num: true }, { text: "J/TH", num: true }, { text: tr("Chip °C"), num: true }, { text: tr("Score"), num: true }]}
        rows={topPoints(r.points).map((p) => [p.stage, p.f, p.v, hashrate(p.hash_ghs), num(p.power_w, 1), num(p.eff_jth, 2), num(p.temp_max, 1), num(p.score ?? 0, 3)])} empty={tr("Noch keine stabilen Punkte.")} />
      <h3>{tr("Daten dieses Laufs")}</h3>
      <p className="muted">
        {tr("Originalwerte: {f} / {v}", { f: mhz(r.original["frequency"]), v: mv(r.original["coreVoltage"]) })} · {tr("Ziel: {g}", { g: tr(GOAL_LABELS[r.goal ?? ""] ?? String(r.goal)) })}
        {r.ambient_c != null ? ` · ${tr("Raumtemperatur {t} °C", { t: String(r.ambient_c) })}` : ""} · {tr("Version {v}", { v: r.version })} · {r.started_at ? dateTime(r.started_at) : ""}
        {r.reference && !r.reference.original_in_use ? ` · ${tr("Start von den Werksdaten")}` : ""}
      </p>
      <details>
        <summary>{tr("Protokoll des Laufs")}</summary>
        <pre className="copy" data-testid="runlog">{r.log.slice(-120).map((l) => `${new Date(l.ts * 1000).toLocaleTimeString()} ${l.level === "warn" ? "! " : ""}${l.msg}`).join("\n")}</pre>
      </details>
      {!active ? (
        <div className="row">
          <button type="button" className="btn secondary" onClick={() => setConfirmDelete(true)}>{tr("Lauf löschen")}</button>
        </div>
      ) : null}
      {confirmDelete ? (
        <Confirm title={tr("Lauf löschen?")} confirmText={tr("Löschen")} onConfirm={async () => { setConfirmDelete(false); await act(() => api.autotuneDelete(r.id), tr("Lauf gelöscht.")); window.location.hash = "#/autotune"; }} onCancel={() => setConfirmDelete(false)}>
          <p>{tr("Der Miner wird dabei nicht verändert.")}</p>
        </Confirm>
      ) : null}
    </Panel>
  );
}

function WatchPanel({ info, miners }: { info: TuneInfo; miners: MinerSummary[] }) {
  const { api, reload } = useApp();
  const [note, setNote] = useState<Note>(null);
  const toggle = async (m: MinerSummary, on: boolean) => {
    try { await api.autotuneWatch(m.id, on); setNote({ tone: "ok", text: on ? tr("Wächter an für {n}.", { n: m.name }) : tr("Wächter aus für {n}.", { n: m.name }) }); await reload(); }
    catch (e) { setNote({ tone: "bad", text: errorText(e) }); }
  };
  return (
    <Panel title={tr("Wächter")}>
      <p className="muted">{tr("Der Wächter prüft laufend die Werte aus der normalen Abfrage. Wird der Miner zu warm, zu stark oder langsamer als erwartet, senkt er die Frequenz um 5 MHz. Ist es lange kühl, geht er vorsichtig wieder hoch, nie über die getestete Obergrenze und nicht über eine Stufe, bei der es zuvor zu warm wurde. Ändert jemand die Frequenz von Hand, schaltet er sich aus.")}</p>
      {note ? <Message tone={note.tone}>{note.text}</Message> : null}
      <Table head={[{ text: tr("Miner") }, { text: tr("Wächter") }, { text: tr("Frequenz"), num: true }, { text: tr("Obergrenze"), num: true }, { text: tr("Letzte Aktion") }, { text: "" }]}
        rows={miners.map((m) => {
          const w = info.watch[String(m.id)];
          const last = w?.events?.length ? w.events[w.events.length - 1] : null;
          return [m.name, w?.enabled ? <Badge key="b" tone="ok">{tr("an")}</Badge> : <Badge key="b" tone="muted">{tr("aus")}</Badge>, mhz(w?.f_set ?? null), mhz(w?.f_ceiling ?? null),
            w?.alarm ? <span key="a" className="tone-bad">{w.alarm}</span> : last ? `${dateTime(last.ts)} · ${last.text}` : "–",
            <button key="t" type="button" className="btn secondary" disabled={!m.online || (m.autotune?.state != null && ACTIVE.includes(m.autotune.state))} onClick={() => toggle(m, !w?.enabled)}>{w?.enabled ? tr("Ausschalten") : tr("Einschalten")}</button>];
        })} empty={tr("Noch keine Miner.")} />
    </Panel>
  );
}

function RunList({ info, selected, onChanged }: { info: TuneInfo; selected: number | null; onChanged: () => void }) {
  const { api } = useApp();
  const [del, setDel] = useState<number | "all" | null>(null);
  const [note, setNote] = useState<Note>(null);
  const done = info.runs.filter((r) => !ACTIVE.includes(r.state));
  const go = async () => {
    const what = del;
    setDel(null);
    try {
      const ids = what === "all" ? done.map((r) => r.id) : [what as number];
      for (const id of ids) await api.autotuneDelete(id);
      setNote({ tone: "ok", text: ids.length === 1 ? tr("Lauf gelöscht.") : tr("{n} Läufe gelöscht.", { n: String(ids.length) }) });
      if (selected != null && ids.includes(selected)) window.location.hash = "#/autotune";
      onChanged();
    } catch (e) { setNote({ tone: "bad", text: errorText(e) }); onChanged(); }
  };
  return (
    <Panel title={tr("Läufe")}>
      {note ? <Message tone={note.tone}>{note.text}</Message> : null}
      <Table head={[{ text: tr("Lauf") }, { text: tr("Miner") }, { text: tr("Status") }, { text: tr("Fortschritt"), num: true }, { text: tr("Ergebnis") }, { text: tr("Start") }, { text: "" }]}
        rows={info.runs.map((r) => {
          const st = STATES[r.state] ?? { text: r.state, tone: "muted" as const };
          const w = r.winner;
          return [<a key="a" href={`#/autotune/${r.id}`} aria-current={selected === r.id ? "true" : undefined}>#{r.id}</a>, r.miner_name, <Badge key="b" tone={st.tone}>{tr(st.text)}</Badge>,
            ACTIVE.includes(r.state) ? `${r.progress ?? 0} %` : "–", w ? `${num(w["f"], 0)} MHz / ${num(w["v"], 0)} mV · ${num(w["eff_jth"], 2)} J/TH` : "–", r.started_at ? dateTime(r.started_at) : "–",
            ACTIVE.includes(r.state) ? "" : <button key="d" type="button" className="btn secondary" aria-label={`${tr("Lauf löschen")} #${r.id}`} onClick={() => setDel(r.id)}>{tr("Löschen")}</button>];
        })} empty={tr("Noch kein Lauf.")} />
      {done.length > 1 ? <div className="row"><button type="button" className="btn secondary" onClick={() => setDel("all")}>{tr("Alle beendeten Läufe löschen")}</button></div> : null}
      {del != null ? (
        <Confirm title={del === "all" ? tr("Alle beendeten Läufe löschen?") : tr("Lauf löschen?")} confirmText={tr("Löschen")} onConfirm={go} onCancel={() => setDel(null)}>
          <p>{tr("Der Miner wird dabei nicht verändert.")}</p>
        </Confirm>
      ) : null}
    </Panel>
  );
}

export function AutoTuneView({ arg }: { arg: string | null }) {
  const { overview, reload } = useApp();
  const info = useLoad((a) => a.autotuneInfo(), [], true);
  const miners = overview?.miners ?? [];
  const runId = arg && /^\d+$/.test(arg) ? Number(arg) : null;
  if (info.error) return <Message tone="bad">{info.error}</Message>;
  if (!info.data) return <Loading />;
  const i = info.data;
  const active = i.runs.filter((r) => ACTIVE.includes(r.state)).map((r) => r.id);
  const shown = runId ? [runId, ...active.filter((id) => id !== runId)] : active;          // laufende Läufe zeigen ihre Statistik automatisch ganz oben
  if (!i.accepted) return <Gate info={i} onDone={() => { info.reload(); void reload(); }} />;
  return (
    <>
      <Message tone="warn">{tr("Nutzung auf eigene Gefahr. Auto-Tune wurde an einem NerdQAxe++ und einem Bitaxe Gamma 601 erprobt, nicht an anderen Modellen, Firmware-Ständen und Aufbauten. Die Schutzgrenzen sind Annahmen und passen nicht zwingend zu deinem Gerät.")}{" "}
        {tr("Zugestimmt am {d} (Version {v}).", { d: dateTime(i.accepted.ts), v: i.accepted.app_version })}</Message>
      {shown.map((id) => <RunDetail key={id} id={id} />)}
      <StartPanel info={i} miners={miners} onStarted={(ids) => { info.reload(); if (ids[0]) window.location.hash = `#/autotune/${ids[0]}`; }} />
      <RunList info={i} selected={runId} onChanged={() => info.reload()} />
      <WatchPanel info={i} miners={miners} />
      <Panel title={tr("Hilfe")}><RescueBox />
        <details><summary>{tr("So arbeitet Auto-Tune")}</summary>
          <ol>
            <li>{tr("Erkennen: Chip, Werksdaten und harte Grenzen für genau diesen Miner.")}</li>
            <li>{tr("Absichern: Setup und Originalwerte werden gesichert.")}</li>
            <li>{tr("Startpunkt messen, dann Grobsuche: je Spannungsstufe die Frequenz in 25-MHz-Stufen hoch, bis es instabil wird oder eine Grenze erreicht ist.")}</li>
            <li>{tr("Feinsuche um die drei besten Punkte (5 MHz, 10 mV).")}</li>
            <li>{tr("Dauertest der drei besten Einstellungen. Die beste, die besteht, wird übernommen.")}</li>
            <li>{tr("Wächter regelt danach bei Hitze nach.")}</li>
          </ol>
          <p className="muted">{tr("Jede Änderung geht in kleinen Schritten (höchstens 25 MHz oder 25 mV je Schreibvorgang). Bei Temperatur-, Leistungs- oder Fehlergrenze geht der Miner sofort zurück und kühlt ab.")}</p>
        </details>
      </Panel>
    </>
  );
}
