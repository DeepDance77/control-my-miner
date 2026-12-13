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
