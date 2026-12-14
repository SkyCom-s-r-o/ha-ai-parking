from homeassistant.components.switch import SwitchEntity
from .entities import ParkingEntity
async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([Monitor(w,"enabled","Monitor enabled") for w in entry.runtime_data.spaces.values()])
class Monitor(ParkingEntity,SwitchEntity):
    @property
    def is_on(self): return self.worker.enabled
    async def async_turn_on(self,**kwargs): self.set_enabled(True)
    async def async_turn_off(self,**kwargs): self.set_enabled(False)
    def set_enabled(self,value):
        w=self.worker; w.enabled=value; w.cfg["enabled"]=value
        hub=w.hub
        hub.hass.config_entries.async_update_entry(hub.entry,options={**hub.entry.options,"spaces":[v.cfg for v in hub.spaces.values()]})
        w.wake.set(); w.notify()
