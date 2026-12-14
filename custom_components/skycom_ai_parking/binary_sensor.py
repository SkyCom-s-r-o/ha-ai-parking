from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from .entities import ParkingEntity

async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([ParkingBinary(w,k,n) for w in entry.runtime_data.spaces.values() for k,n in [("occupied","Occupied"),("camera_available","Camera available")]])

class ParkingBinary(ParkingEntity,BinarySensorEntity):
    def __init__(self,w,k,n):
        super().__init__(w,k,n); self.key=k
        self._attr_device_class=BinarySensorDeviceClass.OCCUPANCY if k=="occupied" else BinarySensorDeviceClass.CONNECTIVITY
    @property
    def available(self):
        return self.key=="camera_available" or self.worker.machine.state!="unknown"
    @property
    def is_on(self):
        return self.worker.available if self.key=="camera_available" else self.worker.current is not None
