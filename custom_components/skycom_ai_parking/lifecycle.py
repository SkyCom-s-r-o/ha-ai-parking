"""Admin-only lifecycle orchestration through HA's supported services.

Persistent journal prevents duplicate installs and records partial completion.
Only verified AI Parking update entities may be used. No Supervisor token access.
"""
import asyncio
import time
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.components.update import UpdateEntityFeature
from .const import VERSION
from .lifecycle_plan import addon_slug,integration_match,managed_url,plan,version,PROTOCOL

ACTIVE={"backup","addon_install","health","integration_install","restart_app","preparing"}
BLOCKING=ACTIVE|{"restart_required","restarting","failed","interrupted"}
class Lifecycle:
    def __init__(self,hub):
        self.hub=hub;self.hass=hub.hass
        self.storage=Store(self.hass,1,"skycom_ai_parking_lifecycle")
        self.data={"phase":"idle","history":[],"auto":False,"integration_id":"","addon_id":"","target":None}
        self.lock=asyncio.Lock()
        self.task=None;self.scheduler=None;self.stopping=False

    async def start(self):
        old=await self.storage.async_load()
        if isinstance(old,dict):self.data.update(old)
        if self.data["phase"] in ACTIVE:
            await self.mark("interrupted","interrupted")
        self.hub.maintenance_pause=self.data["phase"] in BLOCKING
        self.scheduler=self.hass.async_create_background_task(self.loop(),"AI Parking lifecycle checks")

    async def stop(self):
        self.stopping=True
        if self.scheduler:self.scheduler.cancel();await asyncio.gather(self.scheduler,return_exceptions=True)
        if self.task and not self.task.done():
            # Do not cancel an in-flight Supervisor update. It may keep running.
            await asyncio.gather(self.task,return_exceptions=True)

    async def mark(self,phase,detail=None,**extra):
        self.data.update(phase=phase,detail=detail,updated=time.time(),**extra)
        self.data["history"]=(self.data.get("history",[])+[{"at":time.time(),"phase":phase,"detail":detail,"target":self.data.get("target")}])[-60:]
        await self.storage.async_save(self.data)

    def candidates(self):
        result={"integration":[],"addon":[]}
        registry=er.async_get(self.hass)
        for e in registry.entities.values():
            if e.domain!="update" or e.disabled_by is not None:continue
            s=self.hass.states.get(e.entity_id)
            a=s.attributes if s else {}
            slug=addon_slug(e.unique_id) if e.platform=="hassio" else None
            role="addon" if slug else "integration" if integration_match(e.platform,e.unique_id,a) else None
            if not role:continue
            result[role].append({"id":e.entity_id,"name":str(a.get("title") or a.get("friendly_name") or e.entity_id)[:120],
                "slug":slug,"installed":a.get("installed_version"),"latest":a.get("latest_version"),
                "state":s.state if s else "unavailable","available":bool(s and s.state in ("on","off")),
                "install":bool(int(a.get("supported_features",0)) & int(UpdateEntityFeature.INSTALL)),
                "progress":bool(a.get("in_progress")),"auto_update":a.get("auto_update") is True,
                "specific":bool(int(a.get("supported_features",0)) & int(UpdateEntityFeature.SPECIFIC_VERSION))})
        return result

    def select(self,items,role):
        saved=self.data.get(role+"_id")
        if saved:return next((i for i in items[role] if i["id"]==saved),None)
        return items[role][0] if len(items[role])==1 else None

    async def health(self):
        from .vision import RemoteVision
        if not isinstance(self.hub.vision,RemoteVision):return {"ok":False,"native":True}
        async with self.hub.vision_lock:
            return await self.hub.run(self.hub.vision.health_details)

    def current_plan(self):
        c=self.candidates();i=self.select(c,"integration");a=self.select(c,"addon")
        p=plan(i,a,VERSION)
        if not self.hass.services.has_service("hassio","backup_full"):p={"ok":False,"reason":"backup_unavailable"}
        if any(x and x["auto_update"] for x in (a,i)):p={"ok":False,"reason":"native_auto_update"}
        # Never update an unrelated Supervisor app when using an external inference URL.
        if not managed_url(self.hub.cfg.get("inference_url"),a["slug"] if a else None):p={"ok":False,"reason":"external_inference"}
        return c,i,a,p

    async def status(self,check_health=False):
        c,i,a,p=self.current_plan()
        health=await self.health() if check_health else None
        if health is not None:
            health["checked_at"]=time.time()
            health["compatible"]=bool(health.get("ok") and health.get("protocol")==PROTOCOL and version(health.get("version"))==version(VERSION) and a and health.get("slug")==a["slug"])
        return {"running":VERSION,"phase":self.data["phase"],"detail":self.data.get("detail"),
            "target":self.data.get("target"),"backup":self.data.get("backup"),
            "history":self.data["history"][-20:],"auto":self.data["auto"],"candidates":c,
            "integration":i,"addon":a,"plan":p,"health":health,"paused":self.hub.maintenance_pause,
            "restart_available":self.hass.services.has_service("homeassistant","restart")}

    async def configure(self,d):
        async with self.lock:
            if self.data["phase"] in BLOCKING:raise ValueError("Finish or recover the current update first")
            c=self.candidates()
            for role in ("integration","addon"):
                if role+"_id" in d:
                    value=d[role+"_id"]
                    if value and not any(x["id"]==value for x in c[role]):raise ValueError("Invalid AI Parking update entity")
                    self.data[role+"_id"]=value or ""
            if "auto" in d:
                if type(d["auto"]) is not bool:raise ValueError("Invalid automatic update flag")
                self.data["auto"]=d["auto"]
            await self.storage.async_save(self.data)

    async def service(self,domain,name,data,context=None,response=False):
        return await self.hass.services.async_call(domain,name,data,blocking=True,context=context,return_response=response)

    async def wait_install(self,entity,target,timeout=180):
        for _ in range(max(1,timeout//2)):
            s=self.hass.states.get(entity)
            if s and s.state in ("on","off") and version(s.attributes.get("installed_version"))==version(target) and not s.attributes.get("in_progress"):return
            await asyncio.sleep(2)
        raise RuntimeError("version_not_confirmed")

    async def wait_health(self,target=None):
        for _ in range(45):
            h=await self.health()
            if h.get("ok") and h.get("protocol")==PROTOCOL and (target is None or version(h.get("version"))==version(target)):return
            await asyncio.sleep(2)
        raise RuntimeError("inference_not_ready")

    async def begin(self,context=None,expected=None,automatic=False):
        async with self.lock:
            if self.stopping or self.data["phase"] in BLOCKING or (self.task and not self.task.done()):raise ValueError("Update already active or recovery required")
            c,i,a,p=self.current_plan()
            if not p["ok"]:raise ValueError(p["reason"])
            if not automatic and expected!=p["target"]:raise ValueError("Update target changed; refresh")
            # Verify the running service is the Supervisor app selected by the user.
            h=await self.health()
            if not h.get("ok") or h.get("protocol")!=PROTOCOL or version(h.get("version"))!=version(a["installed"]) or h.get("slug")!=a["slug"]:
                raise ValueError("inference_identity_unverified")
            if automatic and (not self.data["auto"] or not self.hub.spaces or any(w.current or not w.available or w.machine.state!="empty" for w in self.hub.spaces.values() if w.enabled)):return False
            await self.mark("preparing",None,target=p["target"],backup=None,source="auto" if automatic else "manual",integration_selected=i["id"],addon_selected=a["id"],addon_slug=a["slug"])
            self.hub.maintenance_pause=True
            self.task=self.hass.async_create_background_task(self.execute(i,a,p,context),"AI Parking coordinated update")
            return True

    async def execute(self,i,a,p,context):
        try:
            await self.hub.quiesce()
            await self.mark("backup")
            backup=await self.service("hassio","backup_full",{"name":"AI Parking before "+p["target"]},context,True)
            backup_id=(backup.get("backup") or backup.get("slug")) if isinstance(backup,dict) else None
            if not isinstance(backup_id,str) or not backup_id:raise RuntimeError("backup_not_confirmed")
            await self.mark("backup","backup_done",backup=backup_id)
            for role,item in (("addon",a),("integration",i)):
                if role=="integration":
                    h=await self.health()
                    if not h.get("ok") or h.get("protocol")!=PROTOCOL or version(h.get("version"))!=version(p["target"]) or h.get("slug")!=a["slug"]:raise RuntimeError("inference_identity_unverified")
                if not p[role]:continue
                await self.mark(role+"_install")
                # Revalidate target immediately before each install; never select another app.
                fresh=next((x for x in self.candidates()[role] if x["id"]==item["id"]),None)
                if not fresh or not fresh["available"] or fresh["progress"] or fresh["auto_update"] or version(fresh["latest"])!=version(p["target"]):raise RuntimeError("target_changed")
                if version(fresh["installed"])!=version(p["target"]):
                    if fresh["state"]!="on" or not fresh["install"]:raise RuntimeError("target_unavailable")
                    data={"entity_id":item["id"]}
                    if fresh["specific"]:data["version"]=fresh["latest"]
                    await self.service("update","install",data,context)
                    await self.wait_install(item["id"],p["target"],1200 if role=="addon" and a["slug"].startswith("local_") else 180)
                if role=="addon":
                    await self.mark("health")
                    await self.wait_health(p["target"])
                    h=await self.health()
                    if h.get("slug")!=a["slug"]:raise RuntimeError("inference_identity_unverified")
            # Always check the chosen inference instance before staging integration,
            # even if it already had the target version.
            h=await self.health()
            if not h.get("ok") or h.get("protocol")!=PROTOCOL or version(h.get("version"))!=version(p["target"]) or h.get("slug")!=a["slug"]:raise RuntimeError("inference_identity_unverified")
            if p["integration"]:
                await self.mark("restart_required")
            else:
                await self.mark("completed")
                self.hub.resume_monitoring()
        except Exception as exc:
            await self.mark("failed",str(exc) if isinstance(exc,RuntimeError) and str(exc) in ("backup_not_confirmed","target_changed","target_unavailable","version_not_confirmed","inference_not_ready","inference_identity_unverified") else type(exc).__name__)
            # Fail closed. A partly updated pair requires manual recovery.
            self.hub.maintenance_pause=True

    async def restart(self,context=None):
        async with self.lock:
            if self.data["phase"]!="restart_required":raise ValueError("No staged update awaiting restart")
            if not self.hass.services.has_service("homeassistant","restart"):raise ValueError("Restart service unavailable")
            await self.mark("restarting")
            try:
                # The caller schedules this after returning the WS acknowledgement.
                await self.service("homeassistant","restart",{},context)
            except Exception:
                await self.mark("restart_required","restart_failed")

    async def verify(self):
        async with self.lock:
            if self.data["phase"] not in ("restarting","restart_required","interrupted","failed"):return False
            if self.task and not self.task.done():return False
            target=self.data.get("target")
            if not target or version(VERSION)!=version(target):return False
            h=await self.health()
            if not h.get("ok") or h.get("protocol")!=PROTOCOL or version(h.get("version"))!=version(target) or h.get("slug")!=self.data.get("addon_slug"):return False
            c=self.candidates()
            if any(not any(x["id"]==self.data.get(role+"_selected") and x["available"] and version(x["installed"])==version(target) and not x["progress"] for x in c[role]) for role in ("integration","addon")):return False
            await self.mark("completed")
            self.hub.resume_monitoring();return True

    async def recover(self):
        async with self.lock:
            if self.data["phase"] not in ("failed","interrupted"):raise ValueError("No failed update")
            if self.task and not self.task.done():raise ValueError("Update still active")
            c,i,a,_=self.current_plan()
            if not i or not a or i["progress"] or a["progress"] or not i["available"] or not a["available"]:raise ValueError("Check both update entities")
            h=await self.health()
            if not h.get("ok") or h.get("protocol")!=PROTOCOL or h.get("slug")!=a["slug"] or version(h.get("version"))!=version(a["installed"]) or version(i["installed"])!=version(VERSION) or version(a["installed"])!=version(VERSION):raise ValueError("Restore a matching version pair first")
            await self.mark("recovered");self.hub.resume_monitoring()

    async def restart_app(self,context=None):
        async with self.lock:
            if self.data["phase"] in BLOCKING:raise ValueError("Recovery required: use native app settings")
            a=self.select(self.candidates(),"addon")
            if not a or a["progress"] or not a["available"]:raise ValueError("Select the correct inference app")
            if not managed_url(self.hub.cfg.get("inference_url"),a["slug"]):raise ValueError("External inference: use native app settings")
            h=await self.health()
            if h.get("ok") and h.get("slug")!=a["slug"]:raise ValueError("Inference identity mismatch")
            # Slug is derived from the registry, never supplied by the UI.
            await self.mark("restart_app",target=a["installed"],addon_slug=a["slug"])
            self.hub.maintenance_pause=True
            self.task=self.hass.async_create_background_task(self.do_restart_app(a,context),"AI Parking inference restart")

    async def do_restart_app(self,a,context):
        try:
            await self.hub.quiesce()
            if self.hass.services.has_service("hassio","app_restart"):
                await self.service("hassio","app_restart",{"app":a["slug"]},context)
            else:await self.service("hassio","addon_restart",{"addon":a["slug"]},context)
            await self.wait_health(a["installed"])
            h=await self.health()
            if h.get("slug")!=a["slug"]:raise RuntimeError("inference_identity_unverified")
            await self.mark("completed");self.hub.resume_monitoring()
        except Exception as exc:await self.mark("failed",type(exc).__name__)

    async def loop(self):
        await asyncio.sleep(30)
        while not self.stopping:
            try:
                if self.data["phase"] in ("restarting","restart_required","interrupted"):await self.verify()
                elif self.data["auto"] and self.data["phase"] not in BLOCKING:await self.begin(automatic=True)
            except Exception:pass
            await asyncio.sleep(60 if self.data["phase"] in ("restarting","restart_required","interrupted") else 900)
