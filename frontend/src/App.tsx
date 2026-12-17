import { useEffect, useState } from "react";
import { AppProvider, useApp } from "./store.tsx";
import { BRAND_NAME, Logo } from "./Logo.tsx";
import { OverviewView } from "./views/Overview.tsx";
import { MinersView } from "./views/Miners.tsx";
import { PoolsView } from "./views/Pools.tsx";
import { SetupsView } from "./views/Setups.tsx";
import { AutoTuneView } from "./views/AutoTune.tsx";
import { LogView } from "./views/Log.tsx";
import { SettingsView } from "./views/Settings.tsx";
import { ProjectView } from "./views/Project.tsx";
import { DONATIONS } from "./lib/donate.ts";
import { getLang, setLang, tr, type Lang } from "./lib/i18n.ts";

const ROUTES = [
  { id: "uebersicht", label: "Übersicht", view: OverviewView }, { id: "miner", label: "Miner", view: MinersView },
  { id: "pools", label: "Pools", view: PoolsView }, { id: "autotune", label: "Auto-Tune", view: AutoTuneView }, { id: "setups", label: "Setups", view: SetupsView },
  { id: "protokoll", label: "Protokoll", view: LogView }, { id: "einstellungen", label: "Einstellungen", view: SettingsView },
  { id: "projekt", label: "Projekt", view: ProjectView },
] as const;

/** "#/miner/3" -> { route: "miner", arg: "3" } */
export function parseHash(hash: string): { route: string; arg: string | null } {
  const [r, arg] = hash.replace(/^#\/?/, "").split("/");
  const route = ROUTES.some((x) => x.id === r) ? (r as string) : "uebersicht";
  return { route, arg: arg ? decodeURIComponent(arg) : null };
}

function Shell() {
  const { error, overview } = useApp();
  const [loc, setLoc] = useState(parseHash(window.location.hash));
  const [lang, setLangState] = useState<Lang>(getLang());
  const switchLang = (l: Lang) => { setLang(l); setLangState(l); document.documentElement.lang = l; };
  useEffect(() => {
    const on = () => setLoc(parseHash(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const View = (ROUTES.find((r) => r.id === loc.route) ?? ROUTES[0]).view;
  const ok = !error && overview;
  return (
    <>
      <header className="app-header">
        <div className="inner top">
          <div className="title">
            <span className="app-name">ControlMyMiner</span>
            <span className="live" title={tr("Verbindung zum Server")}><span className={`dot ${ok ? "ok" : error ? "bad" : "warn"}`} />
              {ok ? tr("Aktualisierung alle 5 s") : error ? tr("Keine Verbindung") : tr("Verbinde …")}</span>
            <span className="lang" role="group" aria-label={tr("Sprache")}>{(["de", "en"] as const).map((l) => <button key={l} type="button" aria-pressed={lang === l} onClick={() => switchLang(l)}>{l.toUpperCase()}</button>)}</span>
          </div>
          <a className="brand" href="#/uebersicht" aria-label={BRAND_NAME}>
            <span className="wordmark"><b>DeepDance</b><i>ControlMyMiner</i></span>
            <Logo size={54} />
          </a>
        </div>
        <div className="inner">
          <nav className="tabs" aria-label={tr("Bereiche")}>
            {ROUTES.map((r) => <a key={r.id} data-tab={r.id} href={`#/${r.id}`} aria-current={r.id === loc.route ? "page" : undefined}>{tr(r.label)}</a>)}
          </nav>
        </div>
      </header>
      <main data-page={loc.route} key={lang}><View arg={loc.arg} /></main>
      <footer className="app-footer">
        {BRAND_NAME} {overview ? `v${overview.version}` : ""} · {tr("Dieses Dashboard hat kein Passwort. Nur im eigenen Heimnetz betreiben und nie ins Internet freigeben.")}
        <div className="donate-line">{tr("Freiwillige Spenden:")} {DONATIONS.map((d) => <span key={d.coin} className="donate-item" data-coin={d.coin}><b>{d.coin}</b> <code className="addr">{d.full}</code></span>)}</div>
      </footer>
    </>
  );
}

export function App({ baseUrl = "" }: { baseUrl?: string }) {
  return <AppProvider baseUrl={baseUrl}><Shell /></AppProvider>;
}
