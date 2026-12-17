"""SQLite-Speicher: Miner, Pool-Bibliothek, Setups (Schnappschuesse), Aenderungsprotokoll, Einstellungen."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS miners (
  id INTEGER PRIMARY KEY, host TEXT NOT NULL UNIQUE, name TEXT NOT NULL, added_at REAL NOT NULL,
  info TEXT, last_seen REAL, last_error TEXT, limits TEXT, tuning_backup TEXT, guard_hits INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pools (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, coin TEXT NOT NULL, url TEXT NOT NULL, port INTEGER NOT NULL,
  user TEXT NOT NULL, password TEXT NOT NULL DEFAULT '', tls INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY, miner_id INTEGER, miner_name TEXT NOT NULL, name TEXT NOT NULL, created_at REAL NOT NULL, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS changes (
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, miner_id INTEGER, miner_name TEXT, action TEXT NOT NULL, ok INTEGER NOT NULL, detail TEXT
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS autotune_runs (
  id INTEGER PRIMARY KEY, miner_id INTEGER NOT NULL, state TEXT NOT NULL, created_at REAL NOT NULL, data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS autotune_runs_miner ON autotune_runs(miner_id, id);
CREATE TABLE IF NOT EXISTS autotune_watch (miner_id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS changes_ts ON changes(ts);
"""
MAX_CHANGES = 5000


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL") if path != ":memory:" else None
            self.db.executescript(SCHEMA)
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(miners)")}
            if "baseline" not in cols:      # ab 0.2.0: Takt/Spannung beim Hinzufuegen, Grundlage der Grenz-Vorschlaege
                self.db.execute("ALTER TABLE miners ADD COLUMN baseline TEXT")

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple = ()) -> dict | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def run(self, sql: str, args: tuple = ()) -> int:
        with self.lock:
            cur = self.db.execute(sql, args)
            return cur.lastrowid or cur.rowcount

    # ------------------------------------------------------------ Miner
    @staticmethod
    def _miner(row: dict | None) -> dict | None:
        if row is None:
            return None
        for k in ("info", "limits", "tuning_backup", "baseline"):
            row[k] = json.loads(row[k]) if row.get(k) else None
        return row

    def miners(self) -> list[dict]:
        return [self._miner(r) for r in self.q("SELECT * FROM miners ORDER BY name COLLATE NOCASE, id")]  # type: ignore[misc]

    def miner(self, mid: int) -> dict | None:
        return self._miner(self.one("SELECT * FROM miners WHERE id=?", (mid,)))

    def miner_by_host(self, host: str) -> dict | None:
        return self._miner(self.one("SELECT * FROM miners WHERE host=?", (host,)))

    def add_miner(self, host: str, name: str, info: dict | None, baseline: dict | None = None) -> int:
        return self.run("INSERT INTO miners(host,name,added_at,info,last_seen,baseline) VALUES(?,?,?,?,?,?)",
                        (host, name, time.time(), json.dumps(info) if info else None, time.time() if info else None,
                         json.dumps(baseline) if baseline else None))

    def update_miner(self, mid: int, **fields: Any) -> None:
        if not fields:
            return
        cols, vals = [], []
        for k, v in fields.items():
            cols.append(f"{k}=?")
            vals.append(json.dumps(v) if k in ("info", "limits", "tuning_backup", "baseline") and v is not None else v)
        self.run(f"UPDATE miners SET {', '.join(cols)} WHERE id=?", (*vals, mid))

    def delete_miner(self, mid: int) -> None:
        self.run("DELETE FROM miners WHERE id=?", (mid,))
        self.run("DELETE FROM autotune_watch WHERE miner_id=?", (mid,))

    # ------------------------------------------------------------ Pools
    def pools(self) -> list[dict]:
        return self.q("SELECT * FROM pools ORDER BY coin, name COLLATE NOCASE")

    def pool(self, pid: int) -> dict | None:
        return self.one("SELECT * FROM pools WHERE id=?", (pid,))

    def save_pool(self, p: dict, pid: int | None = None) -> int:
        vals = (p["name"], p["coin"], p["url"], p["port"], p["user"], p["password"], 1 if p["tls"] else 0)
        if pid is None:
            return self.run("INSERT INTO pools(name,coin,url,port,user,password,tls,created_at) VALUES(?,?,?,?,?,?,?,?)",
                            (*vals, time.time()))
        self.run("UPDATE pools SET name=?,coin=?,url=?,port=?,user=?,password=?,tls=? WHERE id=?", (*vals, pid))
        return pid

    def delete_pool(self, pid: int) -> None:
        self.run("DELETE FROM pools WHERE id=?", (pid,))

    # ------------------------------------------------------------ Setups
    def snapshots(self, miner_id: int | None = None) -> list[dict]:
        sql = "SELECT id,miner_id,miner_name,name,created_at FROM snapshots"
        rows = self.q(sql + (" WHERE miner_id=?" if miner_id else "") + " ORDER BY created_at DESC", (miner_id,) if miner_id else ())
        return rows

    def snapshot(self, sid: int) -> dict | None:
        row = self.one("SELECT * FROM snapshots WHERE id=?", (sid,))
        if row:
            row["data"] = json.loads(row["data"])
        return row

    def add_snapshot(self, miner_id: int, miner_name: str, name: str, data: dict) -> int:
        return self.run("INSERT INTO snapshots(miner_id,miner_name,name,created_at,data) VALUES(?,?,?,?,?)",
                        (miner_id, miner_name, name, time.time(), json.dumps(data)))

    def delete_snapshot(self, sid: int) -> None:
        self.run("DELETE FROM snapshots WHERE id=?", (sid,))

    # ------------------------------------------------------------ Protokoll
    def log(self, miner: dict | None, action: str, ok: bool, detail: dict | None = None) -> None:
        self.run("INSERT INTO changes(ts,miner_id,miner_name,action,ok,detail) VALUES(?,?,?,?,?,?)",
                 (time.time(), miner["id"] if miner else None, miner["name"] if miner else None, action, 1 if ok else 0,
                  json.dumps(detail or {})))
        self.run("DELETE FROM changes WHERE id <= (SELECT MAX(id) FROM changes) - ?", (MAX_CHANGES,))

    def changes(self, miner_id: int | None = None, limit: int = 200) -> list[dict]:
        sql = "SELECT * FROM changes" + (" WHERE miner_id=?" if miner_id else "") + " ORDER BY id DESC LIMIT ?"
        rows = self.q(sql, ((miner_id, limit) if miner_id else (limit,)))
        for r in rows:
            r["detail"] = json.loads(r["detail"]) if r["detail"] else {}
            r["ok"] = bool(r["ok"])
        return rows

    # ------------------------------------------------------------ Auto-Tune
    def save_run(self, run: dict) -> int:
        blob = json.dumps(run)
        with self.lock:
            if not run.get("id"):
                rid = self.run("INSERT INTO autotune_runs(miner_id,state,created_at,data) VALUES(?,?,?,?)",
                               (run["miner_id"], run["state"], run.get("created_at") or time.time(), blob))
                run["id"] = rid
                self.run("UPDATE autotune_runs SET data=? WHERE id=?", (json.dumps(run), rid))
                self.run("DELETE FROM autotune_runs WHERE miner_id=? AND id NOT IN "
                         "(SELECT id FROM autotune_runs WHERE miner_id=? ORDER BY id DESC LIMIT 30)", (run["miner_id"], run["miner_id"]))
                return rid
            self.run("UPDATE autotune_runs SET state=?, data=? WHERE id=?", (run["state"], blob, run["id"]))
            return run["id"]

    def runs(self, miner_id: int | None = None, states: tuple | None = None, limit: int = 30) -> list[dict]:
        sql, args = "SELECT data FROM autotune_runs", []
        cond = []
        if miner_id:
            cond.append("miner_id=?")
            args.append(miner_id)
        if states:
            cond.append("state IN (%s)" % ",".join("?" * len(states)))
            args.extend(states)
        if cond:
            sql += " WHERE " + " AND ".join(cond)
        sql += " ORDER BY id DESC LIMIT ?"
        return [json.loads(r["data"]) for r in self.q(sql, (*args, limit))]

    def get_run(self, rid: int) -> dict | None:
        row = self.one("SELECT data FROM autotune_runs WHERE id=?", (rid,))
        return json.loads(row["data"]) if row else None

    def delete_run(self, rid: int) -> None:
        self.run("DELETE FROM autotune_runs WHERE id=?", (rid,))

    def watch(self, miner_id: int) -> dict | None:
        row = self.one("SELECT data FROM autotune_watch WHERE miner_id=?", (miner_id,))
        return json.loads(row["data"]) if row else None

    def watches(self) -> list[dict]:
        return [{**json.loads(r["data"]), "miner_id": r["miner_id"]} for r in self.q("SELECT miner_id,data FROM autotune_watch")]

    def save_watch(self, miner_id: int, data: dict) -> None:
        self.run("INSERT INTO autotune_watch(miner_id,data) VALUES(?,?) ON CONFLICT(miner_id) DO UPDATE SET data=excluded.data",
                 (miner_id, json.dumps(data)))

    def delete_watch(self, miner_id: int) -> None:
        self.run("DELETE FROM autotune_watch WHERE miner_id=?", (miner_id,))

    # ------------------------------------------------------------ Einstellungen
    def settings(self) -> dict:
        return {r["key"]: json.loads(r["value"]) for r in self.q("SELECT key,value FROM settings")}

    def set_setting(self, key: str, value: Any) -> None:
        self.run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, json.dumps(value)))
