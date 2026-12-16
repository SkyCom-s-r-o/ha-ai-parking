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

def plate_quality(item, detail):
    """Rank actual plate pixels when available; bbox ratio is not a calibrated angle."""
    from PIL import Image, ImageFilter, ImageStat
    confidence=detail.get("confidence") or 0
    bbox=detail.get("bbox")
    if not bbox:
        return .35*confidence+.30*item.quality
    with Image.open(BytesIO(item.jpeg)) as image:
        plate=image.crop(tuple(bbox)).convert("L")
        w,h=plate.size
        sharp=ImageStat.Stat(plate.filter(ImageFilter.FIND_EDGES)).stddev[0]
        light=ImageStat.Stat(plate).mean[0]
    return (.35*confidence+.25*min(sharp/65,1)+.20*min(w/180,1)+
            .15*min(w/max(h,1)/3,1)+.05*max(0,1-abs(light-128)/128))

def cloud_crop(item, detail):
    """Keep enough context around a detected plate; never invent missing pixels."""
    from PIL import Image
    with Image.open(BytesIO(item.jpeg)) as image:
        box=detail.get("bbox")
        if box:
            x1,y1,x2,y2=box
            dx,dy=(x2-x1)*.25,(y2-y1)*.60
            image=image.crop((max(0,int(x1-dx)),max(0,int(y1-dy)),
                              min(image.width,int(x2+dx)),min(image.height,int(y2+dy))))
        image.thumbnail((1600,1200))
        out=BytesIO();image.save(out,format="JPEG",quality=92)
        return out.getvalue()


def role_crop(item, detail, role, plate_padding=.30, plate_min_width=600):
    """Only send a valid detected object, never the full frame as a fallback."""
    from PIL import Image
    if detail.get("ambiguous") or not detail.get("bbox"):return None
    with Image.open(BytesIO(item.jpeg)) as image:
        box=detail["bbox"]
        if len(box)!=4:return None
        x1,y1,x2,y2=box
        if not (0<=x1<x2<=image.width and 0<=y1<y2<=image.height):return None
        # The source is already masked. Retain plate-edge context without sending
        # the full frame. Deterministic interpolation does not recover new detail.
        padding=max(0,min(.50,float(plate_padding))) if role=="plate" else .05
        dx,dy=(x2-x1)*padding,(y2-y1)*padding
        image=image.crop((max(0,int(x1-dx)),max(0,int(y1-dy)),min(image.width,int(x2+dx)),min(image.height,int(y2+dy))))
        if role=="plate" and (image.width<12 or image.height<5):return None
        if role=="plate":
            target=max(0,min(1024,int(plate_min_width)))
            if target>image.width:
                scale=min(target/image.width,512/image.height)
                if scale>1:image=image.resize((round(image.width*scale),round(image.height*scale)),Image.Resampling.LANCZOS)
        image.thumbnail((1600,1200) if role=="vehicle" else (1024,512))
        out=BytesIO();image.save(out,format="JPEG",quality=95,**({"subsampling":0} if role=="plate" else {}))
        return out.getvalue()
