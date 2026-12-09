// Anwendungszustand: Uebersicht (alle 5 s abgefragt) und der API-Client.
import { createContext, createElement, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiClient, ApiRequestError } from "./lib/api.ts";
import type { Overview } from "./lib/types.ts";
import { tr } from "./lib/i18n.ts";

export const REFRESH_MS = 5000;

export interface AppState {
  api: ApiClient;
  overview: Overview | null;
  error: string | null;
  /** steigt nach jeder Aenderung; Ansichten laden dann neu */
  tick: number;
  reload(): Promise<void>;
}

const Ctx = createContext<AppState | null>(null);
export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("AppProvider fehlt");
  return v;
}

export function AppProvider({ children, baseUrl = "" }: { children: ReactNode; baseUrl?: string }) {
  const api = useMemo(() => new ApiClient({ baseUrl }), [baseUrl]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const reload = useCallback(async () => {
    try { setOverview(await api.overview()); setError(null); setTick((n) => n + 1); }
    catch (e) { setError(e instanceof ApiRequestError ? e.message : tr("Fehler beim Laden")); }
  }, [api]);
  useEffect(() => {
    void reload();
    const t = setInterval(() => { if (!document.hidden) void reload(); }, REFRESH_MS);
    return () => clearInterval(t);
  }, [reload]);
  return createElement(Ctx.Provider, { value: { api, overview, error, tick, reload } }, children);
}

/** Laedt Daten einmal und danach bei jedem tick. */
export function useLoad<T>(fn: (api: ApiClient) => Promise<T>, deps: unknown[] = [], everyTick = false): { data: T | null; error: string | null; reload: () => void } {
  const { api, tick } = useApp();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [n, setN] = useState(0);
  useEffect(() => {
    let alive = true;
    fn(api).then((d) => { if (alive) { setData(d); setError(null); } }, (e) => { if (alive) setError(e instanceof Error ? e.message : String(e)); });
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, n, everyTick ? tick : 0, ...deps]);
  return { data, error, reload: () => setN((x) => x + 1) };
}
