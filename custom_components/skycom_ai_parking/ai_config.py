"""Global credentials and bounded per-space AI profiles."""
import math
import re
from urllib.parse import urlsplit

PROVIDERS=("off","openai","ollama_cloud","ollama_local")
PROFILE_DEFAULTS={
    "mode":"local","ai_strategy":"legacy",
    "vehicle_provider":"ollama_cloud","vehicle_model":"gemma4:31b",
    "vehicle_input_price":.14,"vehicle_output_price":.40,
    "plate_provider":"ollama_cloud","plate_model":"gemma4:31b",
    "plate_input_price":.14,"plate_output_price":.40,
    "plate_padding":.30,"plate_min_width":600,
    "fallback_provider":"off","fallback_model":"gemma4:31b",
    "fallback_input_price":.14,"fallback_output_price":.40,
}
CONNECTION_DEFAULTS={"ollama_url":"http://localhost:11434","ollama_context":16384}
SECRET_KEYS=("api_key","ollama_cloud_key","ollama_local_token")

def profile(cfg, override=None):
    return {**cfg, **{k:v for k,v in (override or {}).items() if k in PROFILE_DEFAULTS}}

def profile_values(data):
    result={}
    for k,default in PROFILE_DEFAULTS.items():
        if k not in data:continue
        v=data[k]
        if k=="mode":
            if v not in ("local","eco","enhanced","cloud"):raise ValueError("Invalid mode")
        elif k=="ai_strategy":
            if v not in ("legacy","split"):raise ValueError("Invalid AI strategy")
        elif k.endswith("_provider"):
            if v not in PROVIDERS:raise ValueError("Invalid AI provider")
        elif k.endswith("_model"):
            v=str(v).strip()
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,149}",v):raise ValueError("Invalid model")
        elif k=="plate_padding":
            v=float(v)
            if not math.isfinite(v) or not 0<=v<=.50:raise ValueError("Plate padding must be 0–0.5")
        elif k=="plate_min_width":
            v=float(v)
            if not math.isfinite(v) or not v.is_integer() or not 0<=v<=1024:raise ValueError("Plate width must be 0–1024 pixels")
            v=int(v)
        else:
            v=float(v)
            if not math.isfinite(v) or not 0<=v<=10000:raise ValueError("Invalid AI token price")
        result[k]=v
    return result

def validate_profile(cfg):
    for role in ("vehicle","plate","fallback"):
        provider=cfg.get(role+"_provider","off")
        model=cfg.get(role+"_model","")
        if provider=="ollama_local" and ("cloud" in model.lower() or "remote" in model.lower()):
            raise ValueError("Use Ollama Cloud for cloud model tags")
        if provider in ("openai","ollama_cloud") and (cfg[role+"_input_price"]<=0 or cfg[role+"_output_price"]<=0):
            raise ValueError("Cloud token prices must be positive")
    return cfg

def local_url(value):
    value=str(value).strip().rstrip("/")
    url=urlsplit(value)
    if len(value)>250 or url.scheme not in ("http","https") or not url.hostname or url.username or url.password or url.query or url.fragment or url.path not in ("","/"):
        raise ValueError("Ollama URL must be a trusted HTTP(S) server origin")
    # Explicit cloud provider must be used for the public Ollama service.
    if url.hostname.lower().rstrip(".")=="ollama.com" or url.hostname.lower().rstrip(".").endswith(".ollama.com"):
        raise ValueError("Use Ollama Cloud for ollama.com")
    return value
