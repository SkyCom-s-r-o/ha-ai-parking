"""Run inside the official HA Core container to check real imports and flow schema."""
import asyncio
import sys
from unittest.mock import AsyncMock, patch
sys.path.insert(0,"/workspace")
from custom_components.skycom_ai_parking.config_flow import Flow

async def main():
    flow=Flow()
    flow.context={}
    with patch.object(Flow,"async_set_unique_id",new_callable=AsyncMock), patch.object(Flow,"_abort_if_unique_id_configured"):
        result=await flow.async_step_user()
    assert result["step_id"]=="user"
    assert result["data_schema"]({"name":"Parking","camera":"camera.test"})["camera"]=="camera.test"
    from custom_components.skycom_ai_parking import api, runtime
    assert api.request is not None and runtime.Hub is not None
    print("HA config flow and runtime imports OK")

asyncio.run(main())
