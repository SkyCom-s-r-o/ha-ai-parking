from homeassistant.components.image import ImageEntity
from .entities import ParkingEntity
async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([ParkingImage(hass,w,k) for w in entry.runtime_data.spaces.values() for k in ("arrival","departure") if entry.runtime_data.cfg["photos"]])
class ParkingImage(ParkingEntity,ImageEntity):
    def __init__(self,hass,w,key):
        ImageEntity.__init__(self,hass)
        ParkingEntity.__init__(self,w,key+"_photo",key.title()+" photo")
        self.key=key
        self._attr_content_type="image/jpeg"
    async def async_image(self):
        hub=self.worker.hub
        rows=await hub.run(hub.store.rows,f"SELECT {self.key}_photo AS path FROM sessions WHERE space=? AND {self.key}_photo IS NOT NULL ORDER BY arrival DESC LIMIT 1",(self.worker.id,))
        if not rows:return None
        path=hub.root/"snapshots"/rows[0]["path"]
        return await hub.run(path.read_bytes)
