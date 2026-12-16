"""Opt-in RTSP capture; compressed frames are bounded and RAM-only."""
from collections import deque
import os
import sys
import re
import threading
import time
from datetime import datetime,timezone
from urllib.parse import urlsplit

os.environ.setdefault("OPENCV_LOG_LEVEL","SILENT")
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS","rtsp_transport;tcp")

class DecoderDiagnostics:
    """Process-wide native stderr counters, not a per-camera or per-frame metric.

    Capture only categorized messages. Never retain or expose raw native output,
    which can contain RTSP credentials. Keep Python stderr separate.
    """
    def __init__(self):
        self.lock=threading.Lock()
        self.counts={"macroblock":0,"cabac":0,"nal":0,"other":0}
        self.last={}
        self.started=False

    def record(self,line):
        line=line.lower()
        kind=("macroblock" if b"error while decoding mb" in line else
              "cabac" if b"cabac" in line and (b"failed" in line or b"error" in line) else
              "nal" if b"nal" in line and (b"error" in line or b"invalid" in line) else "other")
        now=time.time()
        with self.lock:
            self.counts[kind]+=1
            self.last[kind]=now
            return kind,self.counts[kind],now

    def status(self):
        with self.lock:
            return {"scope":"process","enabled":self.started,"counts":dict(self.counts),"last_at":dict(self.last)}

    def start(self):
        if self.started:return
        original=os.dup(2)
        reader,writer=os.pipe()
        sys.stderr.flush()
        sys.stderr=os.fdopen(os.dup(original),"w",buffering=1)
        def drain():
            with os.fdopen(reader,"rb") as pipe,os.fdopen(original,"wb",buffering=0) as out:
                while True:
                    line=pipe.readline(8192)
                    if not line:break
                    kind,n,at=self.record(line)
                    if n==1 or n%100==0:
                        stamp=datetime.fromtimestamp(at,timezone.utc).isoformat()
                        try:out.write(f"{stamp} Native decoder/stderr {kind}: {n} messages\n".encode())
                        except OSError:pass
        threading.Thread(target=drain,daemon=True,name="decoder-diagnostics").start()
        os.dup2(writer,2)
        os.close(writer)
        self.started=True


class Stream:
    def __init__(self, name, url, fps=2):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}",name): raise ValueError("Invalid stream name")
        if urlsplit(url).scheme not in ("rtsp","rtsps"): raise ValueError("RTSP URL required")
        self.name,self.url=name,url
        self.fps=max(2,min(5,int(fps)))
        self.frames=deque()
        self.total=0
        self.lock=threading.Lock()
        self.events=deque(maxlen=50)
        self.connected=False;self.connected_at=None;self.last_at=None
        self.connections=0;self.read_errors=0;self.width=None;self.height=None

    def event(self,kind):
        at=time.time()
        with self.lock:
            self.events.append({"at":at,"event":kind})
            if kind=="connected":
                self.connected=True;self.connected_at=at;self.connections+=1
            if kind in ("read_failed","open_failed","disconnected","capture_error"):
                self.connected=False
            if kind=="read_failed":self.read_errors+=1
        print(datetime.fromtimestamp(at,timezone.utc).isoformat()+" RTSP "+self.name+" "+kind,flush=True)

    def status(self):
        with self.lock:
            return {"name":self.name,"connected":self.connected,"connected_at":self.connected_at,
                    "last_at":self.last_at,"connections":self.connections,"read_errors":self.read_errors,
                    "width":self.width,"height":self.height,"fps":self.fps,"transport":"tcp",
                    "buffer_frames":sum(1 for at,_ in self.frames if at>=time.time()-30),
                    "events":list(self.events)}

    def start(self):
        threading.Thread(target=self.run,daemon=True,name="capture-"+self.name).start()

    def run(self):
        import cv2
        while True:
            cap=None
            try:
                cap=cv2.VideoCapture(self.url,cv2.CAP_FFMPEG,
                    [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,5000,cv2.CAP_PROP_READ_TIMEOUT_MSEC,5000])
                last=0
                self.event('connected' if cap.isOpened() else 'open_failed')
                while cap.isOpened():
                    ok,raw=cap.read()
                    if not ok:
                        self.event('read_failed');break
                    with self.lock:self.height,self.width=raw.shape[:2]
                    now=time.time()
                    if now-last<1/self.fps: continue
                    last=now
                    ok,encoded=cv2.imencode(".jpg",raw,[cv2.IMWRITE_JPEG_QUALITY,95])
                    if ok: self.append(now,encoded.tobytes())
            except Exception:
                self.event('capture_error') # Never log RTSP credentials.
            finally:
                if cap is not None: cap.release()
                self.event('disconnected')
                # Preserve recent evidence across short reconnects; age filtering remains mandatory.
            time.sleep(3)

    def append(self, at, jpeg):
        if len(jpeg)>4*1024*1024: return
        with self.lock:
            self.last_at=at
            self.frames.append((at,jpeg));self.total+=len(jpeg)
            while self.frames and (self.frames[0][0]<at-30 or self.total>64*1024*1024 or len(self.frames)>160):
                self.total-=len(self.frames.popleft()[1])

    def between(self, since, until, limit):
        with self.lock:
            now=time.time()
            data=[x for x in self.frames if max(since,now-30)<=x[0]<=until]
        if limit==1: return data[-1:]
        if len(data)>limit:
            data=[data[round(i*(len(data)-1)/(limit-1))] for i in range(limit)]
        return data

def streams_from_options(options):
    streams={}
    for cfg in options.get("streams",[])[:4]:
        s=Stream(cfg["name"],cfg["url"],cfg.get("fps",2))
        if s.name in streams: raise ValueError("Duplicate stream name")
        streams[s.name]=s
    return streams
