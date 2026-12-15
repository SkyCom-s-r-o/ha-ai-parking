"""Authenticated, session-specific notification image endpoint."""
from pathlib import Path
from uuid import UUID
from aiohttp import web
from homeassistant.components.http import HomeAssistantView, KEY_HASS, KEY_HASS_USER
from .const import DOMAIN

class ArrivalPhotoView(HomeAssistantView):
    url="/api/skycom_ai_parking/session/{session_id}/arrival"
    name="api:skycom_ai_parking:arrival_photo"
    requires_auth=True

    async def get(self, request, session_id):
        user=request.get(KEY_HASS_USER)
        if not user or not user.is_admin:raise web.HTTPForbidden()
        try:
            if str(UUID(session_id))!=session_id:raise ValueError()
        except ValueError:
            raise web.HTTPNotFound()
        hub=request.app[KEY_HASS].data.get(DOMAIN)
        if not hub:raise web.HTTPNotFound()
        rows=await hub.run(hub.store.rows,"SELECT arrival_photo FROM sessions WHERE id=?",(session_id,))
        if not rows or not rows[0]["arrival_photo"]:raise web.HTTPNotFound()
        def read():
            base=(hub.root/"snapshots").resolve()
            path=(base/rows[0]["arrival_photo"]).resolve()
            if path.parent!=base or path.suffix!=".jpg":return None
            try:return path.read_bytes()
            except OSError:return None
        data=await hub.run(read)
        if data is None:raise web.HTTPNotFound()
        return web.Response(body=data,content_type="image/jpeg",headers={"Cache-Control":"no-store"})
