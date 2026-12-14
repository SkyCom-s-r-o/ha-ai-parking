from homeassistant.components.button import ButtonEntity
from .entities import ParkingEntity
async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([ParkingButton(w,k,n) for w in entry.runtime_data.spaces.values() for k,n in [("analyze","Analyze now"),("refresh","Refresh occupancy")]])
class ParkingButton(ParkingEntity,ButtonEntity):
    def __init__(self,w,k,n):super().__init__(w,k,n);self.key=k
    async def async_press(self):
        if self.key=="refresh":self.worker.wake.set()
        else:await self.worker.manual()
