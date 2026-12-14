from homeassistant.components.event import EventEntity
from .entities import ParkingEntity
async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([ParkingEvent(w,"activity","Parking activity") for w in entry.runtime_data.spaces.values()])
class ParkingEvent(ParkingEntity,EventEntity):
    _attr_event_types=["arrival","departure","replacement"]
    seen=None
    async def async_added_to_hass(self):
        def changed():
            event=self.worker.last_event
            if event and event!=self.seen:
                self.seen=event
                self._trigger_event(event["type"],{"session_id":event["session_id"]})
                self.async_write_ha_state()
        self.worker.listeners.add(changed)
        self.async_on_remove(lambda:self.worker.listeners.discard(changed))
