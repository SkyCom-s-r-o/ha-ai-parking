"""AI Parking integration."""
from pathlib import Path
from .const import DOMAIN, PLATFORMS, VERSION

async def async_setup_entry(hass,entry):
    from homeassistant.components import panel_custom
    from homeassistant.components.http import StaticPathConfig
    from .runtime import Hub
    from . import api

    hub=Hub(hass,entry)
    entry.runtime_data=hub
    hass.data[DOMAIN]=hub
    await hub.start()
    if not hass.data.get(DOMAIN+"_registered"):
        await hass.http.async_register_static_paths([StaticPathConfig("/skycom_ai_parking_static",str(Path(__file__).parent/"frontend"),False)])
        api.register(hass)
        hass.data[DOMAIN+"_registered"]=True
    await panel_custom.async_register_panel(hass,webcomponent_name="skycom-ai-parking-panel",
        frontend_url_path="skycom_ai_parking",sidebar_title="AI Parking",sidebar_icon="mdi:parking",
        module_url="/skycom_ai_parking_static/parking.js?v="+VERSION,require_admin=True)
    await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)
    return True

async def async_unload_entry(hass,entry):
    from homeassistant.components import frontend
    if not await hass.config_entries.async_unload_platforms(entry,PLATFORMS): return False
    await entry.runtime_data.stop()
    frontend.async_remove_panel(hass,"skycom_ai_parking")
    hass.data.pop(DOMAIN,None)
    return True
