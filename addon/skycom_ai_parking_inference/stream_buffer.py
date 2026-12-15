"""Opt-in RTSP capture; compressed frames are bounded and RAM-only."""
from collections import deque
import os
import re
import threading
import time
from urllib.parse import urlsplit

os.environ.setdefault("OPENCV_LOG_LEVEL","SILENT")
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS","rtsp_transport;tcp")

class Stream:
    def __init__(self, name, url, fps=2):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}",name): raise ValueError("Invalid stream name")
        if urlsplit(url).scheme not in ("rtsp","rtsps"): raise ValueError("RTSP URL required")
        self.name,self.url=name,url
        self.fps=max(2,min(5,int(fps)))
        self.frames=deque()
        self.total=0
        self.lock=threading.Lock()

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
                while cap.isOpened():
                    ok,raw=cap.read()
                    if not ok: break
                    now=time.time()
                    if now-last<1/self.fps: continue
                    last=now
                    ok,encoded=cv2.imencode(".jpg",raw,[cv2.IMWRITE_JPEG_QUALITY,90])
                    if ok: self.append(now,encoded.tobytes())
            except Exception:
                pass # Never log RTSP credentials.
            finally:
                if cap is not None: cap.release()
                with self.lock:
                    self.frames.clear();self.total=0
            time.sleep(3)

    def append(self, at, jpeg):
        if len(jpeg)>4*1024*1024: return
        with self.lock:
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
