"""Structured OpenAI calls; conservative persistent reservation before sending."""
import base64
import json
import logging
from .core import normalize

_LOG=logging.getLogger(__name__)

FIELDS=("plate","make","model","color","vehicle_type")
SCHEMA={"type":"object","properties":{k:{"type":["string","null"]} for k in FIELDS},"required":list(FIELDS),"additionalProperties":False}

async def debug_write(store,executor,method,*args):
    # Diagnostic errors must not change recognition outcomes or accounting.
    if not getattr(store,"debug_enabled",False):return
    try:await executor(getattr(store,method),*args)
    except Exception:_LOG.warning("AI Parking diagnostic record could not be saved")

def response_text(text,cfg):
    if not isinstance(text,str):return None
    # Never intentionally persist configured secrets, even if a model echoes one.
    for key in ("api_key","ollama_cloud_key","ollama_local_token","inference_token"):
        secret=cfg.get(key)
        if isinstance(secret,str) and secret:text=text.replace(secret,"[REDACTED]")
    return text[:8192]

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
    prompt=payload["input"][0]["content"][0]["text"]
    await debug_write(store,executor,"debug_add",space,sid,"request",{"role":"combined","provider":"openai","model":cfg["model"],"prompt":prompt,"reason":reason,"status":"pending"},jpeg,rid)
    started=time.monotonic()
    cost=inp=out=None
    text=None;http_status=None
    try:
        async with client.post("https://api.openai.com/v1/responses",json=payload,headers={"Authorization":"Bearer "+cfg["api_key"]},timeout=30,allow_redirects=False) as resp:
            http_status=resp.status
            resp.raise_for_status()
            body=await resp.json()
        usage=body["usage"]
        inp,out=usage["input_tokens"],usage["output_tokens"]
        cost=int(inp*cfg["input_price"]+out*cfg["output_price"]+.5)
        texts=[c["text"] for item in body.get("output",[]) for c in item.get("content",[]) if c.get("type")=="output_text"]
        text="".join(texts)
        result=json.loads(text)
        if not isinstance(result,dict):
            await executor(store.finish,rid,"invalid_response",cost,inp,out,time.monotonic()-started,False)
            await debug_write(store,executor,"debug_finish",rid,{"status":"invalid_response","validation":"invalid_json_object","raw":response_text(text,cfg),"http_status":http_status,"latency":time.monotonic()-started,"input_tokens":inp,"output_tokens":out,"cost":cost})
            return None
        result={k:(v[:80] if isinstance(v,str) else None) for k,v in result.items() if k in FIELDS}
        result["plate"]=normalize(result.get("plate"))
        result["source"]="cloud"
        await executor(store.finish,rid,"completed",cost,inp,out,time.monotonic()-started,True)
        await debug_write(store,executor,"debug_finish",rid,{"status":"completed","validation":"parsed","raw":response_text(text,cfg),"parsed":{k:response_text(v,cfg) for k,v in result.items()},"http_status":http_status,"latency":time.monotonic()-started,"input_tokens":inp,"output_tokens":out,"cost":cost})
        return result
    except Exception as exc:
        await executor(store.finish,rid,"unknown_outcome",cost,inp,out,time.monotonic()-started,False)
        await debug_write(store,executor,"debug_finish",rid,{"status":"unknown_outcome","validation":"request_error","error":type(exc).__name__,"raw":response_text(text,cfg),"http_status":http_status,"latency":time.monotonic()-started,"input_tokens":inp,"output_tokens":out,"cost":cost})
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

def parse_with_reason(role,text):
    if not isinstance(text,str) or len(text)>8000:return None,"invalid_text"
    text=text.strip()
    if not text:return None,"empty_response"
    if role=="plate":
        if text.startswith('"') and text.endswith('"'):
            try:text=json.loads(text)
            except ValueError:return None,"invalid_format"
        if not isinstance(text,str):return None,"invalid_format"
        if "?" in text:return None,"partial_plate"
        # Only normalize a single bare plate, with bounded separators between
        # alphanumeric groups. Never extract a plate from prose or partial OCR.
        if not (re.fullmatch(r"[A-Za-z0-9]{3,12}",text) or re.fullmatch(r"[A-Za-z]{1,3}[ -]?[0-9]{1,5}(?:[ -]?[A-Za-z]{1,3})?",text)):return None,"invalid_format"
        plate=normalize(text)
        if not plate or not any(c.isdigit() for c in plate) or not any(c.isalpha() for c in plate):return None,"invalid_plate"
        return {"plate":plate},"parsed"
    if text.startswith("```"):
        m=re.fullmatch(r"```(?:json)?\s*(.*?)\s*```",text,re.S|re.I)
        if not m:return None,"invalid_json"
        text=m.group(1)
    try:obj=json.loads(text)
    except (ValueError,TypeError):return None,"invalid_json"
    if not isinstance(obj,dict):return None,"invalid_json_object"
    if "vehicle_type" not in obj and "body_type" in obj:obj["vehicle_type"]=obj["body_type"]
    result={k:v.strip()[:80] for k,v in obj.items() if k in ROLE_FIELDS[role] and isinstance(v,str) and v.strip() and v.strip().lower() not in ("unknown","null","n/a","?","uncertain")}
    return (result,"parsed") if result else (None,"no_attributes")

def parse_role(role,text):
    return parse_with_reason(role,text)[0]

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

async def recognize_role(client,store,executor,cfg,sid,space,day,reason,jpeg,role,alternate=False,debug_context=None,diagnostic_result=False):
    async def skipped(why):
        await debug_write(store,executor,"debug_add",space,sid,"decision",{"role":role,"status":"skipped","validation":why,"reason":reason})
        return {"status":"skipped","validation":why} if diagnostic_result else None
    if cfg["mode"]=="local":return await skipped("local_mode")
    spec=role_config(cfg,role,alternate)
    if not spec:return await skipped("provider_not_configured")
    provider,model,url,token,ip,op=spec
    cap=256 if role=="vehicle" else 128
    ceiling=int(5000*ip+cap*op+1) if provider!="ollama_local" else 0
    rid=await executor(store.reserve,sid,space,day,reason,ceiling,int(cfg["daily_limit"]*1e6),int(cfg["monthly_limit"]*1e6),model,provider,role)
    if not rid:return await skipped("budget_or_attempt_limit")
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
    meta={"role":role,"provider":provider,"model":model,"reason":reason,"prompt":prompt,"status":"pending","alternate":alternate}
    if debug_context:meta.update({k:v for k,v in debug_context.items() if k in ("capture_at","bbox","confidence","plate","method","source_record")})
    await debug_write(store,executor,"debug_add",space,sid,"request",meta,jpeg,rid)
    started=time.monotonic()
    inp=out=None;cost=None;text=None;http_status=None;done_reason=None
    try:
        async with client.post(url,json=payload,headers=headers,timeout=120 if provider=="ollama_local" else 30,allow_redirects=False) as resp:
            http_status=resp.status
            if resp.status!=200:raise RuntimeError("AI response rejected")
            body=await resp.json()
        if provider=="openai":
            usage=body.get("usage") or {}
            inp,out=usage.get("input_tokens"),usage.get("output_tokens")
            text="".join(c.get("text","") for item in body.get("output",[]) for c in item.get("content",[]) if c.get("type")=="output_text")
            done_reason=body.get("status")
            complete=done_reason=="completed"
        else:
            inp,out=body.get("prompt_eval_count"),body.get("eval_count")
            text=(body.get("message") or {}).get("content","")
            done_reason=body.get("done_reason")
            complete=body.get("done") is True and done_reason not in ("length","error")
        if not all(type(v) is int and v>=0 for v in (inp,out)):inp=out=None
        if inp is not None:cost=int(inp*ip+out*op+.5)
        elif provider=="ollama_local":cost=0
        result,validation=parse_with_reason(role,text) if complete else (None,"incomplete_response")
        status="completed" if result else "invalid_response"
        latency=time.monotonic()-started
        await executor(store.finish,rid,status,cost,inp,out,latency,bool(result))
        info={"status":status,"validation":validation,"raw":response_text(text,cfg),
              "parsed":{k:response_text(v,cfg) for k,v in result.items()} if result else None,
              "http_status":http_status,"done_reason":response_text(done_reason,cfg),"latency":latency,
              "input_tokens":inp,"output_tokens":out,"cost":cost}
        await debug_write(store,executor,"debug_finish",rid,info)
        return {**info,"id":rid} if diagnostic_result else result
    except Exception as exc:
        latency=time.monotonic()-started
        await executor(store.finish,rid,"unknown_outcome",cost,inp,out,latency,False)
        info={"status":"unknown_outcome","validation":"http_error" if http_status and http_status!=200 else "request_error","error":type(exc).__name__,"http_status":http_status,"raw":response_text(text,cfg),"latency":latency,"input_tokens":inp,"output_tokens":out,"cost":cost}
        await debug_write(store,executor,"debug_finish",rid,info)
        return {**info,"id":rid} if diagnostic_result else None
