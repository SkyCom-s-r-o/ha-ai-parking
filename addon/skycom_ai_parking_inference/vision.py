"""CPU inference; model weights are installed explicitly by an administrator."""
import hashlib
from io import BytesIO
from pathlib import Path

class Vision:
    def __init__(self, root, model="yolox_nano.onnx"):
        self.root=Path(root)
        self.model=model
        self.detector=None
        self.alpr=None
        self.plate_tiling=False

    def prepare(self, data, polygon, masks, crop=True):
        from PIL import Image, ImageDraw, ImageOps
        image=ImageOps.exif_transpose(Image.open(BytesIO(data))).convert("RGB")
        w,h=image.size
        def points(poly):
            return [(round(x*w),round(y*h)) for x,y in poly]
        mask=Image.new("L",image.size,0)
        draw=ImageDraw.Draw(mask)
        draw.polygon(points(polygon),fill=255)
        for private in masks: draw.polygon(points(private),fill=0)
        image=Image.composite(image,Image.new("RGB",image.size),mask)
        bounds=mask.getbbox()
        if not bounds: raise ValueError("Empty ROI")
        return image.crop(bounds) if crop else image

    threshold=.45

    def vehicle(self, image, debug=False, details=False):
        import numpy as np
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise RuntimeError("Local ONNX Runtime unavailable; configure a supported local inference service") from exc
        from PIL import Image
        if self.detector is None:
            path=self.root/self.model
            if not path.is_file(): raise RuntimeError("Vehicle model is not installed")
            opts=ort.SessionOptions(); opts.intra_op_num_threads=2
            self.detector=ort.InferenceSession(str(path),sess_options=opts,providers=["CPUExecutionProvider"])
        size=int(self.detector.get_inputs()[0].shape[2])
        rgb=np.asarray(image)
        h,w=rgb.shape[:2]; ratio=min(size/h,size/w)
        resized=np.asarray(image.resize((max(1,int(w*ratio)),max(1,int(h*ratio))),Image.Resampling.BILINEAR))
        padded=np.full((size,size,3),114,dtype=np.uint8)
        padded[:resized.shape[0],:resized.shape[1]]=resized[:,:,::-1]
        tensor=np.ascontiguousarray(padded.transpose(2,0,1)[None],dtype=np.float32)
        out=self.detector.run(None,{self.detector.get_inputs()[0].name:tensor})[0][0]
        if out.shape!=(sum((size//s)**2 for s in (8,16,32)),85): raise RuntimeError("Unexpected YOLOX output")
        grids=[]; strides=[]
        for s in (8,16,32):
            yy,xx=np.meshgrid(np.arange(size//s),np.arange(size//s),indexing="ij")
            grids.append(np.stack((xx,yy),axis=-1).reshape(-1,2))
            strides.append(np.full((len(grids[-1]),1),s))
        grid=np.concatenate(grids); stride=np.concatenate(strides)
        centers=(out[:,:2]+grid)*stride/ratio
        wh=np.exp(np.clip(out[:,2:4],-10,10))*stride/ratio
        classes=np.argmax(out[:,5:],axis=1)
        scores=out[:,4]*np.max(out[:,5:],axis=1)
        inside=(centers[:,0]>=0)&(centers[:,0]<w)&(centers[:,1]>=0)&(centers[:,1]<h)
        area=wh[:,0]*wh[:,1]/(w*h)
        vehicle=np.isin(classes,[2,3,5,7])
        if debug:
            order=np.argsort(-scores*(vehicle&inside))[:5]
            return [{"class":int(classes[i]),"score":round(float(scores[i]),3),"area":round(float(area[i]),3)} for i in order]
        valid=vehicle&(scores>=self.threshold)&inside&(area>=.025)
        if not details:return bool(np.any(valid))
        # Non-max suppression removes duplicate YOLO boxes, but do not choose
        # arbitrarily between two distinct vehicles in the same masked ROI.
        boxes=[]
        for i in np.argsort(-scores):
            if not valid[i]:continue
            cx,cy=centers[i];bw,bh=wh[i]
            box=[max(0,int(cx-bw/2)),max(0,int(cy-bh/2)),min(w,int(cx+bw/2)),min(h,int(cy+bh/2))]
            if box[2]<=box[0] or box[3]<=box[1]:continue
            def iou(a,b):
                inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
                return inter/max(1,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter)
            if any(iou(box,b)>.45 for b in boxes):continue
            boxes.append(box)
            if len(boxes)>1:break
        return {"present":bool(boxes),"bbox":boxes[0] if len(boxes)==1 else None,"ambiguous":len(boxes)>1}

    def vehicle_details(self,image):
        return self.vehicle(image,details=True)

    def read_plate_details(self,image):
        direct=self._read_plate_once(image)
        direct["method"]="direct"
        w,h=image.size
        if not self.plate_tiling or direct.get("bbox") or direct.get("ambiguous") or direct.get("plate") or max(w,h)<768:
            return direct
        # At most four overlapping tiles, only when direct detection found nothing.
        # All input pixels are from the already masked OCR zone.
        def spans(n):
            return [(0,n)] if n<768 else [(0,int(n*.60)),(int(n*.40),n)]
        found=[]
        def ambiguous():
            return {"plate":None,"confidence":None,"bbox":None,"ambiguous":True,"method":"tiled"}
        def iou(a,b):
            inter=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
            return inter/max(1,(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter)
        for x1,x2 in spans(w):
            for y1,y2 in spans(h):
                result=self._read_plate_once(image.crop((x1,y1,x2,y2)))
                if result.get("ambiguous"):return ambiguous()
                box=result.get("bbox")
                if not box:continue
                result={**result,"bbox":[box[0]+x1,box[1]+y1,box[2]+x1,box[3]+y1],"method":"tiled"}
                found.append(result)
        if not found:return {**direct,"method":"tiled"}
        # Overlap duplicates must agree in both position and any readable text.
        # Tiles from one frame never count as independent evidence.
        for i,a in enumerate(found):
            for b in found[i+1:]:
                if iou(a["bbox"],b["bbox"])<.50:return ambiguous()
                if a.get("plate") and b.get("plate") and a["plate"]!=b["plate"]:return ambiguous()
        return max(found,key=lambda r:(bool(r.get("plate")),r.get("confidence") or 0,(r["bbox"][2]-r["bbox"][0])*(r["bbox"][3]-r["bbox"][1])))

    def _read_plate_once(self,image):
        import numpy as np
        from fast_alpr import ALPR
        if self.alpr is None:
            self.alpr=ALPR(detector_model="yolo-v9-t-384-license-plate-end2end",ocr_model="cct-s-v2-global-model")
        results=self.alpr.predict(np.ascontiguousarray(np.asarray(image)[:,:,::-1]))
        if len(results)!=1:
            return {"plate":None,"confidence":None,"bbox":None,"ambiguous":len(results)>1}
        r=results[0]
        bbox=getattr(getattr(r,"detection",None),"bounding_box",None)
        box=None
        if bbox is not None:
            x1,y1,x2,y2=[int(getattr(bbox,k)) for k in ("x1","y1","x2","y2")]
            w,h=image.size
            box=[max(0,x1),max(0,y1),min(w,x2),min(h,y2)]
            if box[2]<=box[0] or box[3]<=box[1]:box=None
        text,conf=None,None
        if r.ocr is not None:
            text=r.ocr.text
            if r.ocr.confidence is not None and np.size(r.ocr.confidence):
                conf=float(np.min(r.ocr.confidence))
                if not np.isfinite(conf) or not 0<=conf<=1:conf=None
        return {"plate":text,"confidence":conf,"bbox":box,"ambiguous":False}

    def read_plate(self,image):
        d=self.read_plate_details(image)
        return d.get("plate"),d.get("confidence")

    def jpeg(self,image):
        buffer=BytesIO(); image.save(buffer,format="JPEG",quality=88)
        return buffer.getvalue()

    def ocr_jpeg(self,image):
        buffer=BytesIO(); image.save(buffer,format="JPEG",quality=95,subsampling=0)
        return buffer.getvalue()

    def fingerprint(self,image):
        return hashlib.sha256(self.jpeg(image)).hexdigest()

    def visual_signature(self,image):
        import numpy as np
        a=np.asarray(image.convert("L").resize((16,16)),dtype=float)
        return (a-a.mean())/(a.std()+1)

    def distance(self,a,b):
        import numpy as np
        return float(np.mean(np.abs(a-b)))


class RemoteVision(Vision):
    """Same interface, inference delegated to the AI Parking Inference add-on.

    Used where onnxruntime/OpenCV cannot run inside HA Core (HA OS is Alpine/musl).
    Methods stay synchronous because the hub already runs them in the executor.
    """
    def __init__(self, root, url, token=""):
        super().__init__(root)
        self.urls=tuple(u.rstrip("/") for u in ([url] if isinstance(url,str) else url))
        self.url=self.urls[0]
        self.token=token

    def _open(self, request, timeout):
        from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        return build_opener(ProxyHandler({}),NoRedirect()).open(request,timeout=timeout)

    def _post(self, path, image):
        import json
        from urllib.request import Request
        from urllib.error import HTTPError, URLError
        headers={"Content-Type":"image/jpeg"}
        if self.token: headers["Authorization"]="Bearer "+self.token
        data=self.ocr_jpeg(image) if path=="/plate" else self.jpeg(image)
        for url in dict.fromkeys((self.url,*self.urls)):
            request=Request(url+path,data=data,headers=headers,method="POST")
            try:
                with self._open(request,20) as resp:
                    result=json.loads(resp.read(65536))
                self.url=url
                return result
            except HTTPError as exc:
                try: detail=json.loads(exc.read(4096)).get("error")
                except Exception: detail=None
                raise RuntimeError("Inference service error: "+str(detail or exc.code)) from exc
            except (URLError,TimeoutError,OSError):
                continue
        raise RuntimeError("Inference service unreachable")

    def vehicle(self, image):
        value=self._post("/vehicle",image).get("present")
        if type(value) is not bool: raise RuntimeError("Invalid inference response")
        return value

    def vehicle_details(self,image):
        body=self._post("/vehicle_details",image)
        box=body.get("bbox")
        if not isinstance(box,list) or len(box)!=4 or not all(type(v) is int for v in box):
            box=None
        if box and not (0<=box[0]<box[2]<=image.width and 0<=box[1]<box[3]<=image.height):box=None
        return {"present":body.get("present") is True,"bbox":box,"ambiguous":body.get("ambiguous") is True}

    def read_plate_details(self, image):
        import math
        body=self._post("/plate",image)
        plate,conf=body.get("plate"),body.get("confidence")
        conf=float(conf) if conf is not None else None
        if conf is not None and (not math.isfinite(conf) or not 0<=conf<=1):conf=None
        box=body.get("bbox")
        if not isinstance(box,list) or len(box)!=4 or not all(type(v) is int for v in box):
            box=None
        if box and not (0<=box[0]<box[2]<=image.width and 0<=box[1]<box[3]<=image.height):
            box=None
        return {"plate":plate if isinstance(plate,str) else None,"confidence":conf,"bbox":box,
                "ambiguous":body.get("ambiguous") is True,"method":"tiled" if body.get("method")=="tiled" else "direct"}

    def read_plate(self,image):
        d=self.read_plate_details(image)
        return d["plate"],d["confidence"]

    def capture_frames(self, stream, since, until, limit, roi, masks, crop=True):
        """Authenticated bounded batch from the local capture service."""
        import base64, json, math
        from urllib.request import Request
        from urllib.error import URLError
        if not self.token: raise RuntimeError("RTSP capture requires an inference token")
        headers={"Authorization":"Bearer "+self.token,"Content-Type":"application/json"}
        body=json.dumps({"stream":stream,"since":since,"until":until,"limit":limit,
                         "roi":roi,"masks":masks,"crop":crop}).encode()
        for url in dict.fromkeys((self.url,*self.urls)):
            try:
                with self._open(Request(url+"/frames",data=body,headers=headers),8) as response:
                    data=json.loads(response.read(17*1024*1024))
                self.url=url
                out=[]
                for f in data["frames"][:limit]:
                    at=float(f["at"])
                    jpeg=base64.b64decode(f["jpeg"],validate=True)
                    if math.isfinite(at) and since<=at<=until and len(jpeg)<=4*1024*1024:
                        out.append((at,jpeg))
                return sorted(out)
            except (URLError,TimeoutError,OSError,ValueError,KeyError,TypeError):
                continue
        raise RuntimeError("RTSP capture unavailable")

    def health_details(self):
        import json
        from urllib.request import Request
        headers={"Authorization":"Bearer "+self.token} if self.token else {}
        for url in dict.fromkeys((self.url,*self.urls)):
            try:
                with self._open(Request(url+"/health",headers=headers),3) as resp:
                    data=json.loads(resp.read(8192))
                    if resp.status==200:
                        self.url=url
                        return {"ok":data.get("ok") is True,"version":data.get("version"),"protocol":data.get("protocol"),
                                "slug":data.get("slug"),"streams":data.get("streams",0),"detector":data.get("detector")}
            except Exception:pass
        return {"ok":False}

    def stream_status(self):
        import json
        from urllib.request import Request
        if not self.token:return {"streams":[],"decoder":None}
        for url in dict.fromkeys((self.url,*self.urls)):
            try:
                request=Request(url+"/streams",headers={"Authorization":"Bearer "+self.token})
                with self._open(request,3) as resp:
                    data=json.loads(resp.read(65536))
                    if resp.status==200:
                        self.url=url
                        return data if isinstance(data,dict) and isinstance(data.get("streams"),list) else {"streams":[],"decoder":None}
            except Exception:pass
        return {"streams":[],"decoder":None}

    def healthy(self):
        from urllib.request import Request
        headers={"Authorization":"Bearer "+self.token} if self.token else {}
        for url in dict.fromkeys((self.url,*self.urls)):
            try:
                with self._open(Request(url+"/health",headers=headers),3) as resp:
                    if resp.status==200:
                        self.url=url
                        return True
            except Exception: pass
        return False


def local_runtime_available():
    import importlib.util
    return importlib.util.find_spec("onnxruntime") is not None and importlib.util.find_spec("fast_alpr") is not None
