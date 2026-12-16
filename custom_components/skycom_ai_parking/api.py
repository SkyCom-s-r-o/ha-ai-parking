"""Admin-only WebSocket API; no public photo routes or credentials."""
import base64
import csv
import io
import re
import time
import uuid
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
from homeassistant.components import websocket_api, camera
from homeassistant.util import dt as dt_util
from .const import DOMAIN,DEFAULTS
from .core import normalize
from .cloud import recognize_role
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .ai_config import PROFILE_DEFAULTS,SECRET_KEYS,profile_values,validate_profile,profile,local_url

def polygon(value):
    if not isinstance(value,list) or not 3<=len(value)<=30: raise ValueError("Invalid polygon")
    for p in value:
        if not isinstance(p,list) or len(p)!=2 or not all(isinstance(v,(int,float)) and 0<=v<=1 for v in p): raise ValueError("Invalid coordinate")
    area=abs(sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(value,value[1:]+value[:1])))/2
    if area<.0001: raise ValueError("Empty polygon")
    return value

@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"):"skycom_ai_parking/request",vol.Required("action"):str,vol.Optional("data",default={}):dict})
@websocket_api.async_response
async def request(hass,connection,msg):
    hub=hass.data.get(DOMAIN)
    if not hub: connection.send_error(msg["id"],"not_loaded","AI Parking is not loaded");return
    d=msg["data"]; action=msg["action"]; store=hub.store
    locked=False
    try:
        if action in ("space_save","space_enable","settings","analyze","correct","delete","vehicle_save","vehicle_delete","debug_config","debug_clear","debug_replay"):
            await hub.mutation_lock.acquire()
            locked=True
            if hub.maintenance_pause:raise ValueError("Finish maintenance first")
        if action=="debug_list":
            result=await hub.run(store.debug_list,d.get("space"))
        elif action=="debug_detail":
            result=await hub.run(store.debug_detail,str(d["id"]))
            if not result:raise ValueError("Diagnostic record expired or missing")
        elif action=="debug_config":
            enabled=d.get("enabled");hours=int(d.get("hours",24))
            if type(enabled) is not bool or not 1<=hours<=168:raise ValueError("Invalid debug settings")
            await hub.run(store.debug_config,enabled,hours)
            values={"debug_enabled":enabled,"debug_hours":hours}
            hub.cfg.update(values)
            hass.config_entries.async_update_entry(hub.entry,options={**hub.entry.options,**values})
            result=True
        elif action=="debug_clear":
            if d.get("confirm") is not True:raise ValueError("Confirmation required")
            await hub.run(store.debug_clear);result=True
        elif action=="debug_replay":
            if d.get("confirm") is not True or not store.debug_enabled:raise ValueError("Enable diagnostics and confirm first")
            record=await hub.run(store.debug_detail,str(d["id"]))
            if not record or record["kind"]!="request" or not record["image"]:raise ValueError("Request image unavailable")
            role=record["meta"].get("role")
            if role not in ("plate","vehicle"):raise ValueError("Replay supports split tasks only")
            w=hub.spaces.get(record["space"])
            if not w:raise ValueError("Camera no longer configured")
            cfg=w.ai_config()
            # Only configured primary/fallback routes, never arbitrary endpoint or price.
            alternate=d.get("alternate") is True
            async with hub.ai_lock:
                if hub.maintenance_pause:raise ValueError("Finish maintenance first")
                result=await recognize_role(async_get_clientsession(hass),store,hub.run,cfg,record["session"],w.id,
                    dt_util.now().date().isoformat(),"manual",base64.b64decode(record["image"]),role,alternate,
                    {"source_record":record["id"]},True)
        elif action=="debug_streams":
            async with hub.vision_lock:
                result=await hub.run(hub.vision.stream_status) if hasattr(hub.vision,"stream_status") else {"streams":[],"decoder":None}
        elif action=="system_status":
            result=await hub.lifecycle.status(bool(d.get("health")))
        elif action=="system_config":
            await hub.lifecycle.configure(d);result=True
        elif action=="system_update":
            if d.get("confirm") is not True:raise ValueError("Confirmation required")
            result=await hub.lifecycle.begin(connection.context(msg),str(d.get("target","")))
        elif action=="system_restart":
            if d.get("confirm") is not True:raise ValueError("Confirmation required")
            if hub.lifecycle.data["phase"]!="restart_required":raise ValueError("No pending restart")
            hass.async_create_background_task(hub.lifecycle.restart(connection.context(msg)),"AI Parking HA restart");result=True
        elif action=="system_restart_app":
            if d.get("confirm") is not True:raise ValueError("Confirmation required")
            await hub.lifecycle.restart_app(connection.context(msg));result=True
        elif action=="system_verify":
            result=await hub.lifecycle.verify()
        elif action=="system_recover":
            if d.get("confirm") is not True:raise ValueError("Confirmation required")
            await hub.lifecycle.recover();result=True
        elif action=="status":
            result={"spaces":[w.status() for w in hub.spaces.values()],"usage":await hub.run(store.totals,dt_util.now().date().isoformat()),"settings":{k:hub.cfg[k] for k in DEFAULTS},"credentials":{k:bool(hub.cfg.get(k)) for k in SECRET_KEYS},"ai_usage":await hub.run(store.usage_breakdown,dt_util.now().date().isoformat())}
        elif action=="history":
            result=await hub.run(store.history,d.get("space"),int(d.get("limit",100)),int(d.get("offset",0)),str(d.get("query",""))[:100])
        elif action=="vehicles":
            result=await hub.run(store.rows,"SELECT * FROM vehicles ORDER BY name")
        elif action=="vehicle_save":
            plate=normalize(d.get("plate")); name=str(d.get("name","")).strip()[:100]
            if not plate or not name:raise ValueError("Plate and name required")
            def write():
                with store.lock,store.db:store.db.execute("INSERT INTO vehicles VALUES(?,?,?,?,?,?) ON CONFLICT(plate) DO UPDATE SET name=excluded.name,make=excluded.make,model=excluded.model,color=excluded.color,category=excluded.category",(plate,name,*[str(d.get(k,""))[:100] for k in ("make","model","color","category")]))
            await hub.run(write); result=True
        elif action=="vehicle_delete":
            def write():
                with store.lock,store.db:store.db.execute("DELETE FROM vehicles WHERE plate=?",(normalize(d.get("plate")),))
            await hub.run(write);result=True
        elif action=="correct":
            fields={k:(str(d[k])[:80] if d[k] else None) for k in ("plate","make","model","color","vehicle_type") if k in d}
            await hub.run(store.identify,str(d["id"]),fields,True)
            for w in hub.spaces.values():
                w.current=await hub.run(store.current,w.id);w.notify()
                if w.current and w.current["id"]==str(d["id"]):await w.publish_plate(w.current["id"])
            result=True
        elif action=="delete":
            paths=await hub.run(store.delete,str(d["id"]));await hub.run(hub.remove_photos,paths);result=True
        elif action=="export":
            buffer=io.StringIO(); fields=["id","space","plate","make","model","color","arrival","departure","duration_seconds","arrival_uncertain","departure_uncertain","confirmed_at","identified_at","arrival_photo_at"]
            writer=csv.DictWriter(buffer,fieldnames=fields,extrasaction="ignore");writer.writeheader()
            offset=0
            while True:
                rows=await hub.run(store.history,d.get("space"),1000,offset,str(d.get("query",""))[:100])
                for row in rows:
                    row["duration_seconds"]=round((row["departure"] or time.time())-row["arrival"])
                    for k in ("plate","make","model","color"):
                        if row[k] and row[k][0] in "=+-@\t\r":row[k]="'"+row[k]
                    writer.writerow(row)
                if len(rows)<1000:break
                offset+=1000
            result=buffer.getvalue()
        elif action=="snapshot":
            entity=str(d["camera"])
            if not entity.startswith("camera.") or not hass.states.get(entity):raise ValueError("Invalid camera")
            frame=await camera.async_get_image(hass,entity,timeout=10)
            result=base64.b64encode(frame.content).decode()
        elif action=="photo":
            rows=await hub.run(store.rows,"SELECT arrival_photo,departure_photo FROM sessions WHERE id=?",(str(d["id"]),))
            key="departure_photo" if d.get("kind")=="departure" else "arrival_photo"
            if not rows or not rows[0][key]:raise ValueError("Photo unavailable")
            path=hub.root/"snapshots"/rows[0][key]
            result=base64.b64encode(await hub.run(path.read_bytes)).decode()
        elif action=="space_save":
            if hub.maintenance_pause:raise ValueError("Finish maintenance first")
            cfg={"id":str(d.get("id") or uuid.uuid4()),"name":str(d["name"]).strip()[:80],"camera":str(d["camera"]),"trigger":d.get("trigger") or None,"roi":polygon(d["roi"]),"masks":[polygon(p) for p in d.get("masks",[])],"enabled":True}
            cfg["ocr_roi"]=polygon(d["ocr_roi"]) if d.get("ocr_roi") else None
            cfg["capture_stream"]=str(d.get("capture_stream","")).strip()
            if cfg["capture_stream"] and not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}",cfg["capture_stream"]):
                raise ValueError("Invalid capture stream name")
            if not cfg["name"] or not cfg["camera"].startswith("camera.") or not hass.states.get(cfg["camera"]):raise ValueError("Invalid name or camera")
            if cfg["trigger"] and not cfg["trigger"].startswith("binary_sensor."):raise ValueError("Invalid trigger")
            previous=hub.spaces.get(cfg["id"])
            if previous:cfg["enabled"]=previous.enabled
            override=d.get("ai_override",previous.cfg.get("ai_override") if previous else None)
            if override is not None:
                if not isinstance(override,dict):raise ValueError("Invalid camera AI settings")
                cfg["ai_override"]=profile_values(override)
                validate_profile(profile(hub.cfg,cfg["ai_override"]))
            spaces=[w.cfg for w in hub.spaces.values() if w.id!=cfg["id"]]+[cfg]
            hass.config_entries.async_update_entry(hub.entry,options={**hub.entry.options,"spaces":spaces})
            hass.async_create_task(hass.config_entries.async_reload(hub.entry.entry_id));result=True
        elif action=="space_enable":
            w=hub.spaces[d["id"]];w.enabled=bool(d["enabled"]);w.cfg["enabled"]=w.enabled
            hass.config_entries.async_update_entry(hub.entry,options={**hub.entry.options,"spaces":[v.cfg for v in hub.spaces.values()]})
            w.wake.set();w.notify();result=True
        elif action=="settings":
            if hub.maintenance_pause:raise ValueError("Finish maintenance first")
            values=profile_values(d)
            if "debug_enabled" in d or "debug_hours" in d:raise ValueError("Use debug settings action")
            for k in DEFAULTS:
                if k in PROFILE_DEFAULTS:continue
                if k not in d:continue
                default=DEFAULTS[k]
                if isinstance(default,bool):values[k]=bool(d[k])
                elif isinstance(default,(int,float)):
                    values[k]=type(default)(d[k])
                    if not 0<=values[k]<=(131072 if k=="ollama_context" else 10000):raise ValueError("Invalid setting")
                    if k in ("arrival_seconds","departure_seconds","empty_interval","occupied_interval","trigger_interval") and values[k]<3:raise ValueError("Debounce must be at least three seconds")
                    if k in ("input_price","output_price") and values[k]<=0:raise ValueError("Token price must be positive")
                else:values[k]=str(d[k])[:250]
            if "ollama_url" in values:values["ollama_url"]=local_url(values["ollama_url"])
            if "ollama_context" in values and not 1024<=values["ollama_context"]<=131072:raise ValueError("Invalid Ollama context")
            if values.get("mode",hub.cfg["mode"]) not in ("local","eco","enhanced","cloud"):raise ValueError("Invalid mode")
            for k in SECRET_KEYS:
                if d.get("clear_"+k):values[k]=""
                elif d.get(k):values[k]=str(d[k]).strip()[:4096]
            merged={**hub.cfg,**values}
            validate_profile(merged)
            for w in hub.spaces.values():validate_profile(profile(merged,w.cfg.get("ai_override")))
            if "inference_url" in values and values["inference_url"]:
                from urllib.parse import urlsplit
                url=urlsplit(values["inference_url"])
                if url.scheme not in ("http","https") or not url.hostname or url.username or url.password or url.query or url.fragment:
                    raise ValueError("Invalid inference service URL")
            if d.get("inference_token"):
                values["inference_token"]=str(d["inference_token"])[:512]
            if d.get("clear_inference_token"):
                values["inference_token"]=""
            reconfigure=any(k in values and values[k]!=hub.cfg.get(k) for k in ("inference_url","inference_token"))
            hass.config_entries.async_update_entry(hub.entry,options={**hub.entry.options,**values})
            changed=any(hub.cfg.get(k)!=v for k,v in values.items())
            hub.cfg.update(values)
            if changed:
                for w in hub.spaces.values():w.capture_epoch+=1
            if reconfigure: await hub.configure_vision()
            for w in hub.spaces.values():
                w.machine.arrival=hub.cfg["arrival_seconds"];w.machine.departure=hub.cfg["departure_seconds"]
            result=True
        elif action=="analyze":
            await hub.spaces[d["space"]].manual();result=True
        else:raise ValueError("Unknown action")
        connection.send_result(msg["id"],result)
    except Exception as exc:
        connection.send_error(msg["id"],"request_failed",str(exc) if isinstance(exc,ValueError) else type(exc).__name__)
    finally:
        if locked:hub.mutation_lock.release()

from .photo_view import ArrivalPhotoView

def register(hass):
    websocket_api.async_register_command(hass,request)
    hass.http.register_view(ArrivalPhotoView())
