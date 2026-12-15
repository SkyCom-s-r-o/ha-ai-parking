"""Structured OpenAI calls; conservative persistent reservation before sending."""
import base64
import json
from .core import normalize

FIELDS=("plate","make","model","color","vehicle_type")
SCHEMA={"type":"object","properties":{k:{"type":["string","null"]} for k in FIELDS},"required":list(FIELDS),"additionalProperties":False}

async def recognize(client, store, executor, cfg, sid, space, day, reason, jpeg):
    if cfg["mode"]=="local" or not cfg.get("api_key"):
        return None
    # Reserve for a high-detail image and bounded output; user-configured prices.
    ceiling=int(5000*cfg["input_price"]+500*cfg["output_price"]+1)
    rid=await executor(store.reserve,sid,space,day,reason,ceiling,int(cfg["daily_limit"]*1e6),int(cfg["monthly_limit"]*1e6),cfg["model"])
    if not rid: return None
    payload={"model":cfg["model"],"store":False,"max_output_tokens":500,
             "input":[{"role":"user","content":[{"type":"input_text","text":"Read only a clearly visible vehicle registration plate in this private parking ROI. Never guess characters. Use null when uncertain. Make, model, color and type are estimates. Return JSON."},{"type":"input_image","image_url":"data:image/jpeg;base64,"+base64.b64encode(jpeg).decode(),"detail":"high"}]}],
             "text":{"format":{"type":"json_schema","name":"parking_vehicle","strict":True,"schema":SCHEMA}}}
    started=time.monotonic()
    cost=inp=out=None
    try:
        async with client.post("https://api.openai.com/v1/responses",json=payload,headers={"Authorization":"Bearer "+cfg["api_key"]},timeout=30,allow_redirects=False) as resp:
            resp.raise_for_status()
            body=await resp.json()
        usage=body["usage"]
        inp,out=usage["input_tokens"],usage["output_tokens"]
        cost=int(inp*cfg["input_price"]+out*cfg["output_price"]+.5)
        texts=[c["text"] for item in body.get("output",[]) for c in item.get("content",[]) if c.get("type")=="output_text"]
        result=json.loads("".join(texts))
        if not isinstance(result,dict):
            await executor(store.finish,rid,"invalid_response",cost,inp,out,time.monotonic()-started,False)
            return None
        result={k:(v[:80] if isinstance(v,str) else None) for k,v in result.items() if k in FIELDS}
        result["plate"]=normalize(result.get("plate"))
        result["source"]="cloud"
        await executor(store.finish,rid,"completed",cost,inp,out,time.monotonic()-started,True)
        return result
    except Exception:
        await executor(store.finish,rid,"unknown_outcome",cost,inp,out,time.monotonic()-started,False)
        return None


# Split roles intentionally do not reuse the combined legacy prompt.
# Ollama Cloud currently does not support structured outputs; parse and validate
# the actual response rather than asking the cloud endpoint for a JSON schema.
import re
import time
from .ai_config import local_url

ROLE_FIELDS={"vehicle":("make","model","color","vehicle_type"),"plate":("plate",)}
PROMPTS={
    "vehicle":'Identify the vehicle in the image. Inspect manufacturer emblem, headlights, grille and body shape. Ignore the license plate. Do not guess uncertain attributes. Return only JSON: {"make":null,"model":null,"color":null,"body_type":null}',
    "plate":'Read the license plate in the image. Return only the visible characters without spaces. Do not guess. Use ? for any unreadable character. Ignore all other text.',
}

def parse_role(role,text):
    if not isinstance(text,str) or len(text)>8000:return None
    text=text.strip()
    if role=="plate":
        # Strict plain-text transcription. Partial or explanatory text is rejected.
        if text.startswith('"') and text.endswith('"'):
            try:text=json.loads(text)
            except ValueError:return None
        if not isinstance(text,str) or not re.fullmatch(r"[A-Za-z0-9 -]{3,15}",text):return None
        plate=normalize(text)
        if not plate or not any(c.isdigit() for c in plate) or not any(c.isalpha() for c in plate):return None
        return {"plate":plate}
    if text.startswith("```"):
        m=re.fullmatch(r"```(?:json)?\s*(.*?)\s*```",text,re.S|re.I)
        if not m:return None
        text=m.group(1)
    try:obj=json.loads(text)
    except (ValueError,TypeError):return None
    if not isinstance(obj,dict):return None
    if "vehicle_type" not in obj and "body_type" in obj:obj["vehicle_type"]=obj["body_type"]
    result={k:v.strip()[:80] for k,v in obj.items() if k in ROLE_FIELDS[role] and isinstance(v,str) and v.strip() and v.strip().lower() not in ("unknown","null","n/a","?","uncertain")}
    return result or None

def role_config(cfg,role,alternate=False):
    if cfg.get(role+"_provider","off")=="off":return None
    key="fallback" if alternate else role
    provider=cfg.get(key+"_provider","off")
    model=cfg.get(key+"_model")
    if provider=="off" or not model:return None
    if provider=="openai":
        url="https://api.openai.com/v1/responses";token=cfg.get("api_key")
        if not token:return None
    elif provider=="ollama_cloud":
        url="https://ollama.com/api/chat";token=cfg.get("ollama_cloud_key")
        if model=="gemma4:cloud":model="gemma4:31b"
        elif model.endswith("-cloud"):model=model[:-6]
        elif model.endswith(":cloud"):model=model[:-6]
        if not token:return None
    elif provider=="ollama_local":
        if "cloud" in model.lower() or "remote" in model.lower():return None
        url=local_url(cfg.get("ollama_url",""))+"/api/chat";token=cfg.get("ollama_local_token")
    else:return None
    return provider,model,url,token,0 if provider=="ollama_local" else cfg[key+"_input_price"],0 if provider=="ollama_local" else cfg[key+"_output_price"]

async def recognize_role(client,store,executor,cfg,sid,space,day,reason,jpeg,role,alternate=False):
    if cfg["mode"]=="local":return None
    spec=role_config(cfg,role,alternate)
    if not spec:return None
    provider,model,url,token,ip,op=spec
    cap=256 if role=="vehicle" else 128
    ceiling=int(5000*ip+cap*op+1) if provider!="ollama_local" else 0
    rid=await executor(store.reserve,sid,space,day,reason,ceiling,int(cfg["daily_limit"]*1e6),int(cfg["monthly_limit"]*1e6),model,provider,role)
    if not rid:return None
    image=base64.b64encode(jpeg).decode("ascii")
    headers={"Authorization":"Bearer "+token} if token else {}
    prompt=PROMPTS[role]
    if provider=="openai":
        payload={"model":model,"store":False,"max_output_tokens":cap,
                 "input":[{"role":"user","content":[{"type":"input_text","text":prompt},
                 {"type":"input_image","image_url":"data:image/jpeg;base64,"+image,"detail":"high"}]}]}
    else:
        payload={"model":model,"stream":False,"think":False,
                 "messages":[{"role":"user","content":prompt,"images":[image]}],
                 "options":{"temperature":0,"num_predict":cap}}
        if provider=="ollama_local":payload["options"]["num_ctx"]=cfg.get("ollama_context",16384)
    started=time.monotonic()
    inp=out=None;cost=None
    try:
        async with client.post(url,json=payload,headers=headers,timeout=120 if provider=="ollama_local" else 30,allow_redirects=False) as resp:
            if resp.status!=200:raise RuntimeError("AI response rejected")
            body=await resp.json()
        if provider=="openai":
            usage=body.get("usage") or {}
            inp,out=usage.get("input_tokens"),usage.get("output_tokens")
            text="".join(c.get("text","") for item in body.get("output",[]) for c in item.get("content",[]) if c.get("type")=="output_text")
            complete=body.get("status")=="completed"
        else:
            inp,out=body.get("prompt_eval_count"),body.get("eval_count")
            text=(body.get("message") or {}).get("content","")
            complete=body.get("done") is True and body.get("done_reason") not in ("length","error")
        if not all(type(v) is int and v>=0 for v in (inp,out)):inp=out=None
        if inp is not None:cost=int(inp*ip+out*op+.5)
        elif provider=="ollama_local":cost=0
        result=parse_role(role,text) if complete else None
        await executor(store.finish,rid,"completed" if result else "invalid_response",cost,inp,out,time.monotonic()-started,bool(result))
        return result
    except Exception:
        await executor(store.finish,rid,"unknown_outcome",cost,inp,out,time.monotonic()-started,False)
        return None
