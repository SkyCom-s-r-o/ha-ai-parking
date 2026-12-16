"""Opt-in local diagnostic journal. Never stores HTTP headers, keys or endpoint URLs."""
import json
import time
import uuid
import base64

MAX_ROWS=200
MAX_BYTES=32*1024*1024
MAX_IMAGE=4*1024*1024
MAX_TEXT=8192

class DebugStore:
    def debug_config(self,enabled,hours):
        with self.lock,self.db:
            self.debug_enabled=bool(enabled)
            self.debug_hours=max(1,min(168,int(hours)))
            self._debug_purge(time.time())

    def _debug_purge(self,now):
        if not self.debug_enabled:
            self.db.execute("DELETE FROM debug_records")
            return
        self.db.execute("DELETE FROM debug_records WHERE created<?",(now-self.debug_hours*3600,))
        self.db.execute("DELETE FROM debug_records WHERE id IN (SELECT id FROM debug_records ORDER BY created DESC,rowid DESC LIMIT -1 OFFSET ?)",(MAX_ROWS,))
        size=self.db.execute("SELECT COALESCE(SUM(length(image)+length(meta)),0) FROM debug_records").fetchone()[0]
        if size>MAX_BYTES:
            for r in self.db.execute("SELECT id,length(image)+length(meta) FROM debug_records ORDER BY created,rowid").fetchall():
                self.db.execute("DELETE FROM debug_records WHERE id=?",(r[0],))
                size-=r[1]
                if size<=MAX_BYTES:break

    def debug_purge(self):
        with self.lock,self.db:self._debug_purge(time.time())

    def debug_add(self,space,sid,kind,meta,jpeg=b"",rid=None):
        with self.lock,self.db:
            if not self.debug_enabled:return None
            if len(jpeg)>MAX_IMAGE:jpeg=b""
            # Fixed schema at call sites; serialize only diagnostic values.
            encoded=json.dumps(meta,ensure_ascii=False,allow_nan=False)
            if len(encoded.encode("utf-8"))>65536:return None
            key=rid or str(uuid.uuid4())
            self.db.execute("INSERT INTO debug_records(id,space,session,kind,created,meta,image) VALUES(?,?,?,?,?,?,?)",
                            (key,space,sid,kind,time.time(),encoded,jpeg))
            self._debug_purge(time.time())
            return key

    def debug_finish(self,rid,meta):
        with self.lock,self.db:
            if not self.debug_enabled:return
            row=self.db.execute("SELECT meta FROM debug_records WHERE id=?",(rid,)).fetchone()
            if not row:return
            data=json.loads(row[0]);data.update(meta)
            encoded=json.dumps(data,ensure_ascii=False,allow_nan=False)
            if len(encoded.encode("utf-8"))<=65536:
                self.db.execute("UPDATE debug_records SET meta=? WHERE id=?",(encoded,rid))
            self._debug_purge(time.time())

    def debug_list(self,space=None):
        with self.lock,self.db:
            self._debug_purge(time.time())
            sql="SELECT id,space,session,kind,created,meta,length(image)>0 AS has_image FROM debug_records"
            rows=self.rows(sql+(" WHERE space=?" if space else "")+" ORDER BY created DESC,rowid DESC LIMIT 200",(space,) if space else ())
            out=[]
            for row in rows:
                m=json.loads(row.pop("meta"))
                row.update({k:m.get(k) for k in ("role","provider","model","status","validation","capture_at","plate","confidence","bbox","ambiguous")})
                out.append(row)
            return out

    def debug_detail(self,key):
        with self.lock,self.db:
            self._debug_purge(time.time())
            r=self.db.execute("SELECT * FROM debug_records WHERE id=?",(key,)).fetchone()
            if not r:return None
            out=dict(r);out["meta"]=json.loads(out["meta"])
            out["image"]=base64.b64encode(out["image"]).decode("ascii")
            return out

    def debug_clear(self):
        with self.lock,self.db:self.db.execute("DELETE FROM debug_records")
