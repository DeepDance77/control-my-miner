// Datentypen der API (siehe backend/cmm/service.py).
export type Tone = "ok" | "warn" | "bad" | "info" | "muted";

export interface PoolRef { url: string; port: number | string; user?: string | null; name: string | null }
export interface Limits { max_frequency: number; max_core_voltage: number; max_temp: number; max_vr_temp: number; max_power: number }

export interface MinerSummary {
  id: number; name: string; host: string; online: boolean; last_seen: number | null; error: string | null;
  hashrate_ghs: number | null; temp: number | null; vr_temp: number | null; power: number | null; efficiency_jth: number | null;
  shares_accepted: number | null; shares_rejected: number | null; best_diff: string | number | null; best_session_diff: string | number | null;
  uptime: number | null; frequency: number | null; core_voltage: number | null; core_voltage_actual: number | null; fan_rpm: number | null;
  asic: string | null; asic_count: number | null; board: string | null; firmware: string | null; hostname: string | null;
  using_fallback: boolean; pool: PoolRef | null; main_pool: PoolRef | null; fallback_pool: PoolRef | null; has_fallback_setting: boolean;
  overclock_enabled: number | boolean | null; tuning_active: boolean; tuning_backup: Record<string, number> | null;
  limits: Limits; custom_limits: Partial<Limits>; default_limits: Limits; violations: string[];
  profile: "esp-pools" | "nerdqaxe" | "flat" | null; can_clear_fallback: boolean; pool_change_needs_restart: boolean;
  dual_pool: { mode: number; active_mode: number; balance: number } | null; found_blocks: number | null;
  current_a: number | null; max_current_a: number | null;
  autotune?: { state: string | null; phase: string | null; run_id: number | null; progress: number | null; watch: { enabled: boolean; f_set: number | null; alarm: string | null } | null };
}
export interface MinerDetail extends MinerSummary { info: Record<string, unknown> }

export interface Overview {
  version: string; miners: MinerSummary[]; pool_count: number; poll_seconds: number; now: number;
  totals: { miners: number; online: number; hashrate_ghs: number; power: number };
}

export interface Coin { code: string; name: string; checked: boolean; default_port: number | null; default_name: string | null; can_fetch_address: boolean }
export interface Pool { id: number; name: string; coin: string; url: string; port: number; user: string; tls: boolean; password_set: boolean; created_at: number }
export interface PoolInput { name: string; coin: string; url: string; port: number | string; user: string; password?: string | null; tls: boolean }

export interface WriteResult { ok: boolean; changed: Record<string, [unknown, unknown]>; not_applied: Record<string, [unknown, unknown]>; restarted: boolean; restart_needed: boolean }
export interface AssignResult { results: Array<Partial<WriteResult> & { miner_id: number; name: string; ok: boolean; error?: string }> }

export interface Snapshot { id: number; miner_id: number | null; miner_name: string; name: string; created_at: number; data?: Record<string, unknown> }
export interface CompareResult { a: string; b: string; differences: number; rows: Array<{ key: string; a: unknown; b: unknown; same: boolean }> }
export interface Change { id: number; ts: number; miner_id: number | null; miner_name: string | null; action: string; ok: boolean; detail: Record<string, unknown> }
export interface ScanResult { found: Array<{ host: string; hostname: string | null; asic: string | null; firmware: string | null; board: string | null; known: boolean }>; scanned: number; seconds: number }
export interface Settings { poll_seconds: number; scan_cidr: string | null }
export interface ApiErrorBody { error?: string; message?: string; details?: Record<string, string> }

// ---- Auto-Tune (siehe backend/cmm/autotune.py)
export interface DisclaimerText { title: string; paragraphs: string[]; checkbox: string; type_prompt: string; phrase: string; precedence: string; expert_title: string; expert_text: string; expert_prompt: string; expert_phrase: string }
export interface TunePoint {
  f: number; v: number; stage: "baseline" | "coarse" | "fine" | "endurance"; status: "stable" | "unstable" | "limit"; reason?: string[];
  hash_ghs?: number | null; power_w?: number | null; eff_jth?: number | null; temp_max?: number | null; vr_max?: number | null; ratio?: number | null;
  err_pct?: number | null; reject_pct?: number | null; score?: number; ts: number;
}
export interface TuneCandidate { f: number; v: number; score: number; status: "pending" | "running" | "passed" | "failed"; reason?: string[] }
export interface TuneBrief {
  id: number; miner_id: number; miner_name: string; state: string; phase: string | null; phase_detail: string | null; goal: string | null;
  created_at: number | null; started_at: number | null; finished_at: number | null; progress: number | null;
  winner: Record<string, number | null> | null; result: { message: string; gain: { hash_pct: number; power_pct: number; eff_pct: number | null } | null } | null;
  abort: { code: string; message: string } | null; baseline: Record<string, number | null> | null;
  current: { f: number | null; v: number | null; temp: number | null; vr: number | null; power: number | null; hash: number | null; ratio: number | null; ts: number } | null; points: number;
}
export interface TuneChoice { key: "winner" | "low" | "mid"; f: number; v: number; hash_ghs: number; power_w: number; eff_jth: number | null; temp_max: number | null; vr_max: number | null; ratio: number | null; score: number | null; tested: "endurance" | "short" }
export interface TuneRun extends Omit<TuneBrief, "points" | "progress"> {
  progress_pct: number | null; choices: TuneChoice[]; params: Record<string, unknown>; limits: Limits; ranges: { f_min: number; f_max: number; v_min: number; v_max: number; hard: { f_min: number; f_max: number; v_min: number; v_max: number } };
  original: Record<string, number | null>; reference: { f: number; v: number; original_in_use: boolean } | null; points: TunePoint[]; candidates: TuneCandidate[];
  log: Array<{ ts: number; level: string; msg: string }>; ambient_c: number | null; version: string; firmware: { asic: string | null; board: string | null; version: string | null };
}
export interface WatchState { enabled: boolean; f_set: number | null; f_ceiling: number | null; alarm: string | null; blocked_f: number | null; blocked_until: number | null; events: Array<{ ts: number; text: string }> | null }
export interface TuneInfo {
  text_version: string; accepted: { ts: number; iso: string; app_version: string; lang: string } | null; disclaimer: Record<"de" | "en", DisclaimerText>;
  runs: TuneBrief[]; watch: Record<string, WatchState>; goals: string[]; presets: string[]; max_parallel: number;
}
export interface TunePreview {
  miner_id: number; name: string; asic: string | null; board: string | null; firmware: string | null; limits: Limits;
  problems: string[]; warnings: string[]; ranges?: TuneRun["ranges"]; stock?: { f: number; v: number }; current?: { f: unknown; v: unknown };
  needs_overclock_enable?: boolean; estimate_minutes?: number;
}
export interface TuneStartBody {
  miner_ids: number[]; goal: string; watt_limit?: number | null; preset: string; endurance_minutes: number; ambient_c?: number | null;
  f_min?: number | null; f_max?: number | null; v_min?: number | null; v_max?: number | null; power_min?: number | null; power_max?: number | null; enable_overclock: boolean; watch_after: boolean;
  expert: boolean; expert_phrase?: string; lang: string;
}
export interface TuneStartResult { results: Array<{ miner_id: number; name: string; ok: boolean; run_id?: number; problems?: string[] }> }
