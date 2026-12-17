// API-Client fuer das Backend. fetch ist austauschbar (Tests).
import { tr } from "./i18n.ts";
import type {
  ApiErrorBody, AssignResult, Change, Coin, CompareResult, MinerDetail, MinerSummary, Overview, Pool, PoolInput, ScanResult, Settings,
  Snapshot, TuneInfo, TunePreview, TuneRun, TuneStartBody, TuneStartResult, WatchState, WriteResult,
} from "./types.ts";

export class ApiRequestError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: Record<string, string>) {
    super(message);
    this.name = "ApiRequestError";
  }
}

type Query = Record<string, string | number | undefined | null>;

export class ApiClient {
  private readonly base: string;
  private readonly doFetch: typeof fetch;
  constructor(opts: { baseUrl?: string; fetch?: typeof fetch } = {}) {
    this.base = (opts.baseUrl ?? "").replace(/\/$/, "");
    this.doFetch = opts.fetch ?? ((...a) => fetch(...a));
  }

  async request<T>(method: string, path: string, body?: unknown, query?: Query, timeoutMs = 20000): Promise<T> {
    let url = this.base + path;
    if (query) {
      const qs = new URLSearchParams();
      for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
      if (qs.toString()) url += "?" + qs.toString();
    }
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    let res: Response;
    try {
      res = await this.doFetch(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal: ctrl.signal });
    } catch (e) {
      throw e instanceof DOMException && e.name === "AbortError"
        ? new ApiRequestError(0, "timeout", tr("Zeitüberschreitung"))
        : new ApiRequestError(0, "network", tr("Keine Verbindung zu ControlMyMiner"));
    } finally {
      clearTimeout(timer);
    }
    let data: unknown = null;
    try { data = await res.json(); } catch { data = null; }
    if (!res.ok) {
      const err = (data ?? {}) as ApiErrorBody;
      throw new ApiRequestError(res.status, err.error ?? "http_error", err.message ?? tr("Fehler {status}", { status: res.status }), err.details);
    }
    return data as T;
  }

  overview() { return this.request<Overview>("GET", "/api/overview"); }
  miner(id: number) { return this.request<MinerDetail>("GET", `/api/miners/${id}`); }
  addMiner(host: string, name?: string) { return this.request<MinerSummary>("POST", "/api/miners", { host, name: name || undefined }); }
  updateMiner(id: number, patch: { name?: string; limits?: Record<string, number | null> }) { return this.request<MinerSummary>("PATCH", `/api/miners/${id}`, patch); }
  deleteMiner(id: number) { return this.request<{ ok: boolean }>("DELETE", `/api/miners/${id}`); }
  refresh(id: number) { return this.request<MinerDetail>("POST", `/api/miners/${id}/refresh`); }
  restart(id: number) { return this.request<{ ok: boolean }>("POST", `/api/miners/${id}/restart`); }
  setTuning(id: number, frequency: number, coreVoltage: number, enableOverclock = false) {
    return this.request<WriteResult>("POST", `/api/miners/${id}/tuning`, { frequency, core_voltage: coreVoltage, enable_overclock: enableOverclock });
  }
  setDualPool(id: number, mode: number, balance: number, restart: boolean) {
    return this.request<WriteResult>("POST", `/api/miners/${id}/dual-pool`, { mode, balance, restart }, undefined, 30000);
  }
  resetTuning(id: number) { return this.request<WriteResult>("POST", `/api/miners/${id}/tuning/reset`); }

  coins() { return this.request<Coin[]>("GET", "/api/coins"); }
  poolAddress(coin: string, host: string) { return this.request<{ address: string; source: string; name: string }>("GET", `/api/pool-address?coin=${encodeURIComponent(coin)}&host=${encodeURIComponent(host)}`); }
  pools() { return this.request<Pool[]>("GET", "/api/pools"); }
  createPool(p: PoolInput) { return this.request<Pool>("POST", "/api/pools", p); }
  updatePool(id: number, p: PoolInput) { return this.request<Pool>("PUT", `/api/pools/${id}`, p); }
  deletePool(id: number) { return this.request<{ ok: boolean }>("DELETE", `/api/pools/${id}`); }
  assign(minerIds: number[], mainPoolId: number | null, fallbackPoolId: number | null, restart: boolean) {
    return this.request<AssignResult>("POST", "/api/assign", { miner_ids: minerIds, main_pool_id: mainPoolId, fallback_pool_id: fallbackPoolId, restart }, undefined, 60000);
  }

  snapshots(minerId?: number) { return this.request<Snapshot[]>("GET", "/api/snapshots", undefined, { miner_id: minerId }); }
  takeSnapshot(minerId: number, name: string) { return this.request<Snapshot>("POST", `/api/miners/${minerId}/snapshots`, { name }); }
  deleteSnapshot(id: number) { return this.request<{ ok: boolean }>("DELETE", `/api/snapshots/${id}`); }
  restoreSnapshot(id: number, minerId: number, restart: boolean) { return this.request<WriteResult>("POST", `/api/snapshots/${id}/restore`, { miner_id: minerId, restart }); }
  compare(a: string, b: string, all = false) { return this.request<CompareResult>("GET", "/api/compare", undefined, { a, b, all: all ? 1 : undefined }); }
  changes(minerId?: number, limit = 200) { return this.request<Change[]>("GET", "/api/changes", undefined, { miner_id: minerId, limit }); }

  suggestNetwork() { return this.request<{ cidr: string; guessed: boolean }>("GET", "/api/scan/suggest"); }
  scan(cidr: string) { return this.request<ScanResult>("POST", "/api/scan", { cidr }, undefined, 120000); }
  autotuneInfo() { return this.request<TuneInfo>("GET", "/api/autotune"); }
  autotuneAck(phrase: string, lang: string) { return this.request<{ accepted: unknown }>("POST", "/api/autotune/ack", { checkbox: true, phrase, lang }); }
  autotunePreview(q: Record<string, string | number | undefined | null>) { return this.request<TunePreview>("GET", "/api/autotune/preview", undefined, q); }
  autotuneStart(b: TuneStartBody) { return this.request<TuneStartResult>("POST", "/api/autotune/start", b, undefined, 60000); }
  autotuneRun(id: number) { return this.request<TuneRun>("GET", `/api/autotune/runs/${id}`); }
  autotuneCancel(id: number) { return this.request<{ ok: boolean }>("POST", `/api/autotune/runs/${id}/cancel`); }
  autotuneApply(id: number, choice: string) { return this.request<{ run_id: number }>("POST", `/api/autotune/runs/${id}/apply`, { choice }, undefined, 60000); }
  autotuneDelete(id: number) { return this.request<{ ok: boolean }>("DELETE", `/api/autotune/runs/${id}`); }
  autotuneWatch(minerId: number, enabled: boolean) { return this.request<{ watch: WatchState | null }>("PUT", `/api/miners/${minerId}/autotune-watch`, { enabled }); }

  settings() { return this.request<Settings>("GET", "/api/settings"); }
  updateSettings(s: Partial<Settings>) { return this.request<Settings>("PUT", "/api/settings", s); }
}
