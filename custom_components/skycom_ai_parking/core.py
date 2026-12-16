"""Persistence and deterministic parking state machine; no HA dependency."""
from __future__ import annotations
import json
import re
import sqlite3
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from threading import RLock

def normalize(text):
    if not isinstance(text, str):
        return None
    plate = re.sub(r"[ -]", "", text.upper())
    return plate if re.fullmatch(r"[A-Z0-9]{3,12}", plate) else None

def consensus(results, threshold=.90):
    valid = [(normalize(p), float(c)) for p, c in results if c is not None and c >= threshold]
    counts = Counter(p for p, _ in valid if p)
    if len(counts) != 1:
        return None, None
    plate, count = counts.most_common(1)[0]
    return (plate, min(c for p, c in valid if p == plate)) if count >= 2 else (None, None)

from .debug_store import DebugStore

class Store(DebugStore):
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS sessions (
          id TEXT PRIMARY KEY, space TEXT NOT NULL, arrival REAL NOT NULL,
          departure REAL, plate TEXT, make TEXT, model TEXT, color TEXT,
          vehicle_type TEXT, confidence REAL, source TEXT,
          arrival_uncertain INTEGER DEFAULT 0, departure_uncertain INTEGER DEFAULT 0,
          arrival_lower REAL, departure_lower REAL, last_seen REAL NOT NULL,
          arrival_photo TEXT, departure_photo TEXT);
        CREATE UNIQUE INDEX IF NOT EXISTS one_open ON sessions(space) WHERE departure IS NULL;
        CREATE TABLE IF NOT EXISTS usage (
          id TEXT PRIMARY KEY, session TEXT, space TEXT NOT NULL, day TEXT NOT NULL,
          reason TEXT NOT NULL, state TEXT NOT NULL, cost INTEGER NOT NULL,
          created REAL NOT NULL, model TEXT, input_tokens INTEGER, output_tokens INTEGER);
        CREATE TABLE IF NOT EXISTS vehicles (
          plate TEXT PRIMARY KEY, name TEXT NOT NULL, make TEXT, model TEXT, color TEXT,
          category TEXT);
        CREATE TABLE IF NOT EXISTS gaps (space TEXT NOT NULL, start REAL NOT NULL, end REAL);
        CREATE TABLE IF NOT EXISTS audit (session TEXT NOT NULL, at REAL NOT NULL, fields TEXT);
        UPDATE usage SET state='unknown_outcome' WHERE state='reserved';
        """)
        # Additive migration; preserve earlier sessions and usage.
        cols={r[1] for r in self.db.execute("PRAGMA table_info(sessions)")}
        for name in ("confirmed_at","identified_at","arrival_photo_at"):
            if name not in cols:
                self.db.execute("ALTER TABLE sessions ADD COLUMN "+name+" REAL")
        usage_cols={r[1] for r in self.db.execute("PRAGMA table_info(usage)")}
        for name,kind in (("provider","TEXT"),("task","TEXT"),("latency","REAL"),("valid","INTEGER")):
            if name not in usage_cols:self.db.execute("ALTER TABLE usage ADD COLUMN "+name+" "+kind)
        self.db.execute("""CREATE TABLE IF NOT EXISTS debug_records (
            id TEXT PRIMARY KEY, space TEXT NOT NULL, session TEXT, kind TEXT NOT NULL,
            created REAL NOT NULL, meta TEXT NOT NULL, image BLOB NOT NULL)""")
        self.debug_enabled=False
        self.debug_hours=24
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("PRAGMA user_version=4")
        self.db.commit()

    def rows(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def current(self, space):
        rows = self.rows("SELECT * FROM sessions WHERE space=? AND departure IS NULL", (space,))
        return rows[0] if rows else None

    def transition(self, space, now, action, uncertain=False, lower=None, plate=None):
        with self.lock, self.db:
            old = self.current(space)
            if action in ("departure", "replacement") and old:
                self.db.execute("UPDATE sessions SET departure=?, departure_uncertain=?, departure_lower=? WHERE id=?",
                                (now, int(uncertain), lower, old["id"]))
            if action in ("arrival", "replacement") and (not old or action == "replacement"):
                sid = str(uuid.uuid4())
                self.db.execute("INSERT INTO sessions(id,space,arrival,last_seen,arrival_uncertain,arrival_lower,plate) VALUES(?,?,?,?,?,?,?)",
                                (sid,space,now,now,int(uncertain),lower,plate))
                return sid
            return old["id"] if old else None

    def touch(self, sid, now):
        with self.lock, self.db:
            self.db.execute("UPDATE sessions SET last_seen=MAX(last_seen,?) WHERE id=?", (now,sid))

    def gap(self, space, now, opened):
        with self.lock, self.db:
            if opened:
                if not self.rows("SELECT 1 FROM gaps WHERE space=? AND end IS NULL",(space,)):
                    self.db.execute("INSERT INTO gaps VALUES(?,?,NULL)",(space,now))
            else:
                self.db.execute("UPDATE gaps SET end=? WHERE space=? AND end IS NULL",(now,space))

    def identify(self, sid, values, manual=False):
        allowed = {"plate","make","model","color","vehicle_type","confidence","source","arrival_photo","departure_photo","confirmed_at","identified_at","arrival_photo_at"}
        values = {k:v for k,v in values.items() if k in allowed}
        if "plate" in values:
            values["plate"] = normalize(values["plate"])
        if not values:
            return
        with self.lock, self.db:
            if manual:
                values["source"]="manual"
                if values.get("plate"):values["identified_at"]=time.time()
                self.db.execute("INSERT INTO audit VALUES(?,?,?)",(sid,time.time(),json.dumps(list(values))))
            else:
                old=self.rows("SELECT * FROM sessions WHERE id=?",(sid,))
                if not old:
                    return
                if old[0]["source"]=="manual":
                    values={k:v for k,v in values.items() if k in ("arrival_photo","departure_photo","arrival_photo_at","confirmed_at")}
                    if not values:return
                if old[0]["plate"] and values.get("source")=="cloud_consensus":
                    return
            self.db.execute("UPDATE sessions SET "+",".join(k+"=?" for k in values)+" WHERE id=?",
                            (*values.values(),sid))

    def identify_current(self, space, sid, values):
        """Atomically bind asynchronous evidence to the current session."""
        with self.lock, self.db:
            row=self.current(space)
            if not row or row["id"]!=sid: return False
            if row["source"]=="manual": return False
            if row["plate"] and values.get("plate") and row["plate"]!=normalize(values["plate"]):
                return False
            values=dict(values)
            if row["plate"] and values.get("source")=="cloud":values["source"]="local+cloud" if row["source"]=="local" else row["source"]
            if row["identified_at"]: values.pop("identified_at",None)
            self.identify(sid,values)
            return True

    def totals(self, day):
        rows=self.rows("SELECT COALESCE(SUM(CASE WHEN day=? THEN cost ELSE 0 END),0) AS today, COALESCE(SUM(cost),0) AS month, SUM(CASE WHEN day=? THEN 1 ELSE 0 END) AS calls FROM usage WHERE substr(day,1,7)=?",(day,day,day[:7]))
        return rows[0]

    def reserve(self, sid, space, day, reason, cost, daily, monthly, model, provider="openai", task="combined"):
        with self.lock,self.db:
            if reason != "manual":
                count=self.rows("SELECT COUNT(*) AS n FROM usage WHERE session=? AND reason "+("=?" if reason=="departure" else "IN ('arrival','retry')"),(sid,reason) if reason=="departure" else (sid,))[0]["n"]
                if count >= (1 if reason=="departure" else 2):
                    return None
                if reason=="retry":
                    last=self.rows("SELECT MAX(created) AS t FROM usage WHERE session=? AND reason IN ('arrival','retry')",(sid,))[0]["t"]
                    if last and time.time()-last < 15:
                        return None
            totals=self.totals(day)
            if cost>0 and (totals["today"]+cost>daily or totals["month"]+cost>monthly):
                return None
            rid=str(uuid.uuid4())
            self.db.execute("INSERT INTO usage(id,session,space,day,reason,state,cost,created,model,provider,task) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(rid,sid,space,day,reason,"reserved",cost,time.time(),model,provider,task))
            return rid

    def finish(self, rid, state, cost=None, input_tokens=None, output_tokens=None, latency=None, valid=None):
        with self.lock,self.db:
            self.db.execute("UPDATE usage SET state=?,cost=COALESCE(?,cost),input_tokens=?,output_tokens=?,latency=?,valid=? WHERE id=?",(state,cost,input_tokens,output_tokens,latency,valid,rid))

    def usage_breakdown(self,day):
        return self.rows("""SELECT space,COALESCE(provider,'openai') AS provider,model,COALESCE(task,'combined') AS task,
            COUNT(*) AS calls,SUM(cost)/1000000.0 AS cost,SUM(input_tokens) AS input_tokens,SUM(output_tokens) AS output_tokens,
            AVG(latency) AS latency,SUM(valid) AS valid FROM usage WHERE substr(day,1,7)=?
            GROUP BY space,provider,model,task ORDER BY cost DESC""",(day[:7],))

    def history(self, space=None, limit=100, offset=0, query=""):
        where=["1=1"]; args=[]
        if space:
            where.append("space=?"); args.append(space)
        if query:
            where.append("(plate LIKE ? OR make LIKE ? OR model LIKE ?)")
            args.extend(["%"+query+"%"]*3)
        return self.rows("SELECT * FROM sessions WHERE "+" AND ".join(where)+" ORDER BY arrival DESC LIMIT ? OFFSET ?",(*args,min(max(limit,1),1000),max(0,offset)))

    def delete(self, sid):
        with self.lock,self.db:
            row=self.rows("SELECT * FROM sessions WHERE id=? AND departure IS NOT NULL",(sid,))
            if not row:
                return []
            self.db.execute("DELETE FROM debug_records WHERE session=?",(sid,))
            self.db.execute("DELETE FROM audit WHERE session=?",(sid,))
            self.db.execute("UPDATE usage SET session=NULL WHERE session=?",(sid,))
            self.db.execute("DELETE FROM sessions WHERE id=?",(sid,))
            return [row[0][k] for k in ("arrival_photo","departure_photo") if row[0][k]]

    def purge(self, now, history_days, photo_days):
        paths=[]
        with self.lock,self.db:
            if history_days:
                for r in self.rows("SELECT id FROM sessions WHERE departure<?",(now-history_days*86400,)):
                    paths.extend(self.delete(r["id"]))
                self.db.execute("DELETE FROM gaps WHERE end<?",(now-history_days*86400,))
            if photo_days:
                for col in ("arrival_photo","departure_photo"):
                    for r in self.rows(f"SELECT id,{col} AS path FROM sessions WHERE {col} IS NOT NULL AND COALESCE(departure,arrival)<?",(now-photo_days*86400,)):
                        paths.append(r["path"])
                        self.db.execute(f"UPDATE sessions SET {col}=NULL WHERE id=?",(r["id"],))
        return paths

    def checkpoint(self):
        with self.lock:
            self.db.commit()
            if self.db.execute('PRAGMA wal_checkpoint(FULL)').fetchone()[0]:raise RuntimeError('SQLite checkpoint busy')

    def close(self):
        with self.lock:
            self.db.close()

class Machine:
    def __init__(self, store, space, arrival=5, departure=10):
        self.store,self.space=store,space
        self.arrival,self.departure=arrival,departure
        self.state="unknown"
        self.pending=None
        self.since=0
        self.count=0
        self.recovering=True
        self.last_observation=None

    def observe(self, occupied, now, plate=None):
        old=self.store.current(self.space)
        if occupied is None:
            self.store.gap(self.space, self.last_observation or now, True)
            self.state="unknown"; self.pending=None; self.count=0; self.recovering=True
            return None
        if self.recovering:
            self.store.gap(self.space,self.last_observation or (old["last_seen"] if old else now),True)
        plate=normalize(plate)
        action=("arrival" if occupied and not old else "departure" if not occupied and old else
                "replacement" if occupied and old and plate and old["plate"] and plate!=old["plate"] else None)
        if not action:
            self.pending=None; self.count=0
            self.state="occupied" if occupied else "empty"
            if old and occupied: self.store.touch(old["id"],now)
            self.store.gap(self.space,now,False)
            self.recovering=False; self.last_observation=now
            return None
        key=(action,plate if action=="replacement" else None)
        if self.pending!=key:
            self.pending=key; self.since=now; self.count=1
        else:
            self.count+=1
        self.state="departure_pending" if action=="departure" else "arrival_pending"
        required=self.departure if action=="departure" else self.arrival
        if self.count<3 or now-self.since<required:
            return None
        lower=(old["last_seen"] if old else self.last_observation) if self.recovering else None
        sid=self.store.transition(self.space,self.since,action,self.recovering,lower,plate)
        self.store.gap(self.space,now,False)
        self.state="empty" if action=="departure" else "occupied"
        self.pending=None; self.count=0; self.recovering=False; self.last_observation=now
        return action,sid
