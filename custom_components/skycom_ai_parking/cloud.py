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
    try:
        async with client.post("https://api.openai.com/v1/responses",json=payload,headers={"Authorization":"Bearer "+cfg["api_key"]},timeout=30) as resp:
            resp.raise_for_status()
            body=await resp.json()
        usage=body["usage"]
        inp,out=usage["input_tokens"],usage["output_tokens"]
        await executor(store.finish,rid,"completed",int(inp*cfg["input_price"]+out*cfg["output_price"]+.5),inp,out)
        texts=[c["text"] for item in body.get("output",[]) for c in item.get("content",[]) if c.get("type")=="output_text"]
        result=json.loads("".join(texts))
        if not isinstance(result,dict): return None
        result={k:(v[:80] if isinstance(v,str) else None) for k,v in result.items() if k in FIELDS}
        result["plate"]=normalize(result.get("plate"))
        result["source"]="cloud"
        return result
    except Exception:
        await executor(store.finish,rid,"unknown_outcome")
        return None
