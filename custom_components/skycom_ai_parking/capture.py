"""Bounded RAM-only evidence, using host acquisition timestamps (not camera PTS)."""
from collections import deque
from dataclasses import dataclass
import hashlib
from io import BytesIO

@dataclass(frozen=True)
class Frame:
    at: float
    jpeg: bytes
    digest: str
    quality: float

def frame(at, jpeg):
    from PIL import Image, ImageFilter, ImageStat
    with Image.open(BytesIO(jpeg)) as image:
        grey=image.convert("L")
        grey.thumbnail((320,240))
        sharp=ImageStat.Stat(grey.filter(ImageFilter.FIND_EDGES)).stddev[0]
        light=ImageStat.Stat(grey).mean[0]
    quality=.8*min(sharp/65,1)+.2*max(0,1-abs(light-128)/128)
    return Frame(at,jpeg,hashlib.sha256(jpeg).hexdigest(),quality)

class Buffer:
    def __init__(self, seconds=30, max_bytes=24*1024*1024, max_frames=160):
        self.seconds=seconds
        self.max_bytes=max_bytes
        self.max_frames=max_frames
        self.frames=deque()
        self.bytes=0

    def clear(self):
        self.frames.clear()
        self.bytes=0

    def append(self, item):
        if len(item.jpeg)>self.max_bytes: return
        if self.frames and item.at<self.frames[-1].at: return
        if not self.frames or self.frames[-1].digest!=item.digest:
            self.frames.append(item)
            self.bytes+=len(item.jpeg)
        while self.frames and (self.frames[0].at<item.at-self.seconds or
                self.bytes>self.max_bytes or len(self.frames)>self.max_frames):
            self.bytes-=len(self.frames.popleft().jpeg)

    def between(self, start, end):
        return [f for f in self.frames if start<=f.at<=end]

def candidates(frames, start, end, limit=10):
    """Deduplicate, reserve temporal coverage, then use quality to fill the budget."""
    if limit<=0:return []
    unique={}
    for f in frames:
        if start<=f.at<=end and f.digest not in unique:
            unique[f.digest]=f
    ordered=sorted(unique.values(),key=lambda f:f.at)
    if len(ordered)<=limit: return sorted(ordered,key=lambda f:-f.quality)
    chosen=[]
    groups=min(5,limit)
    for i in range(groups):
        lo=i*len(ordered)//groups
        hi=(i+1)*len(ordered)//groups
        chosen.append(max(ordered[lo:hi],key=lambda f:f.quality))
    for f in sorted(ordered,key=lambda f:-f.quality):
        if len(chosen)>=limit: break
        if f not in chosen: chosen.append(f)
    return sorted(chosen,key=lambda f:-f.quality)
