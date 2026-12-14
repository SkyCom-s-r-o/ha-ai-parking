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

    def prepare(self, data, polygon, masks):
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
        return image.crop(bounds)

    threshold=.45

    def vehicle(self, image, debug=False):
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
        return bool(np.any(valid))

    def read_plate(self,image):
        import numpy as np
        from fast_alpr import ALPR
        if self.alpr is None:
            self.alpr=ALPR(detector_model="yolo-v9-t-384-license-plate-end2end",ocr_model="cct-s-v2-global-model")
        results=self.alpr.predict(np.ascontiguousarray(np.asarray(image)[:,:,::-1]))
        found=[]
        for r in results:
            if r.ocr is None: continue
            conf=r.ocr.confidence
            if not isinstance(conf,(float,int)): conf=float(np.min(conf))
            found.append((r.ocr.text,float(conf)))
        return found[0] if len(found)==1 else (None,None)

    def jpeg(self,image):
        buffer=BytesIO(); image.save(buffer,format="JPEG",quality=88)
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
    def __init__(self, root, url):
        super().__init__(root)
        self.url=url.rstrip("/")

    def _post(self, path, image):
        import json
        from urllib.request import Request, urlopen
        from urllib.error import HTTPError, URLError
        request=Request(self.url+path,data=self.jpeg(image),headers={"Content-Type":"image/jpeg"},method="POST")
        try:
            with urlopen(request,timeout=20) as resp:
                return json.loads(resp.read())
        except HTTPError as exc:
            try: detail=json.loads(exc.read()).get("error")
            except Exception: detail=None
            raise RuntimeError("Inference service error: "+str(detail or exc.code)) from exc
        except (URLError,TimeoutError,OSError) as exc:
            raise RuntimeError("Inference service unreachable") from exc

    def vehicle(self, image):
        return bool(self._post("/vehicle",image)["present"])

    def read_plate(self, image):
        body=self._post("/plate",image)
        plate,conf=body.get("plate"),body.get("confidence")
        return (plate,float(conf)) if plate and conf is not None else (None,None)

    def healthy(self):
        from urllib.request import urlopen
        try:
            with urlopen(self.url+"/health",timeout=3) as resp: return resp.status==200
        except Exception: return False


def local_runtime_available():
    import importlib.util
    return importlib.util.find_spec("onnxruntime") is not None and importlib.util.find_spec("fast_alpr") is not None
