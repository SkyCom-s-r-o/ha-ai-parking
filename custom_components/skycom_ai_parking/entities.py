"""Shared push entity base."""
from homeassistant.helpers.entity import Entity, DeviceInfo
from .const import DOMAIN

class ParkingEntity(Entity):
    _attr_should_poll=False
    _attr_has_entity_name=True
    def __init__(self,worker,key,label):
        self.worker=worker
        self._attr_unique_id=worker.id+"_"+key
        self._attr_name=label
        self._attr_device_info=DeviceInfo(identifiers={(DOMAIN,worker.id)},name=worker.name,manufacturer="SkyCom",model="AI Parking")
    async def async_added_to_hass(self):
        self.worker.listeners.add(self.async_write_ha_state)
        self.async_on_remove(lambda:self.worker.listeners.discard(self.async_write_ha_state))
