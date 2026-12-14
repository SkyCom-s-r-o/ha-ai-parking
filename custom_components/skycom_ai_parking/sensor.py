from datetime import datetime, timezone
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from .entities import ParkingEntity

FIELDS={"status":"Status","plate":"License plate","make":"Vehicle make","model":"Vehicle model","color":"Vehicle color","vehicle_type":"Vehicle type","arrival":"Arrival time","duration":"Parking duration","source":"Identification source","confidence":"Plate confidence"}

async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([ParkingSensor(w,k,n) for w in entry.runtime_data.spaces.values() for k,n in FIELDS.items()])

class ParkingSensor(ParkingEntity,SensorEntity):
    def __init__(self,w,key,label):
        super().__init__(w,key,label); self.key=key
        if key=="arrival": self._attr_device_class=SensorDeviceClass.TIMESTAMP
        if key=="duration": self._attr_native_unit_of_measurement="min"
    @property
    def native_value(self):
        if self.key=="status": return self.worker.machine.state
        row=self.worker.current
        if not row:return None
        if self.key=="arrival":return datetime.fromtimestamp(row["arrival"],timezone.utc)
        if self.key=="duration":return round((datetime.now(timezone.utc).timestamp()-row["arrival"])/60,1)
        return row.get(self.key)
