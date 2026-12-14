from datetime import datetime, timezone
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from .entities import ParkingEntity

FIELDS={"status":"Status","plate":"License plate","make":"Vehicle make","model":"Vehicle model","color":"Vehicle color","vehicle_type":"Vehicle type","arrival":"Arrival time","duration":"Parking duration","source":"Identification source","confidence":"Plate confidence","visits_today":"Visits today","last_departure":"Last departure","last_vehicle":"Last vehicle","last_duration":"Last parking duration","api_calls_today":"API calls today","monthly_cost":"Monthly AI cost"}

async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([ParkingSensor(w,k,n) for w in entry.runtime_data.spaces.values() for k,n in FIELDS.items()])

class ParkingSensor(ParkingEntity,SensorEntity):
    def __init__(self,w,key,label):
        super().__init__(w,key,label); self.key=key
        if key in ("arrival","last_departure"): self._attr_device_class=SensorDeviceClass.TIMESTAMP
        if key in ("duration","last_duration"): self._attr_native_unit_of_measurement="min"
        if key=="monthly_cost": self._attr_native_unit_of_measurement="USD"
    @property
    def native_value(self):
        if self.key=="status": return self.worker.machine.state
        if self.key in self.worker.metrics:
            v=self.worker.metrics[self.key]
            return datetime.fromtimestamp(v,timezone.utc) if self.key=="last_departure" and v else v
        row=self.worker.current
        if not row:return None
        if self.key=="arrival":return datetime.fromtimestamp(row["arrival"],timezone.utc)
        if self.key=="duration":return round((datetime.now(timezone.utc).timestamp()-row["arrival"])/60,1)
        return row.get(self.key)
