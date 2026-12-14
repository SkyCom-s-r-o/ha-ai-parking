"""Single hub; individual parking spaces are managed in the custom panel."""
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers import selector
from .const import DOMAIN, DEFAULTS

class Flow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION=1
    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="AI Parking by SkyCom",data={**DEFAULTS,**user_input})
        return self.async_show_form(step_id="user",data_schema=vol.Schema({
            vol.Required("name",default="Parking"):selector.TextSelector(),
            vol.Required("camera"):selector.EntitySelector(selector.EntitySelectorConfig(domain=["camera"])),
            vol.Optional("trigger"):selector.EntitySelector(selector.EntitySelectorConfig(domain=["binary_sensor"])),
        }))
