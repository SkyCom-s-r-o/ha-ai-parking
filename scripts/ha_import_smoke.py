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
    from types import SimpleNamespace
    from custom_components.skycom_ai_parking.sensor import ParkingSensor
    worker=SimpleNamespace(id="example",name="Example",error=None,cfg={"camera":"camera.example"},
                           current=None,capture_source="snapshot",capture_error=None,last_frame_at=None,
                           evidence=SimpleNamespace(frames=[]),
                           available=True,enabled=True,last_change=0,last_event=None,
                           hub=SimpleNamespace(vision=SimpleNamespace(url="http://private-host:8099")))
    status=ParkingSensor(worker,"status","Status")
    attrs=status.extra_state_attributes
    assert attrs=={"error":None,"camera":"camera.example","camera_available":True,"enabled":True,
                   "inference":"remote","last_frame_change":None,"last_event":None,
                   "capture_source":"snapshot","capture_error":None,"last_frame_at":None,"buffer_frames":0,
                   "confirmed_at":None,"identified_at":None,"arrival_photo_at":None}
    worker.last_change=1700000000
    worker.last_event={"type":"arrival","session_id":"private-session"}
    worker.error="Inference service unreachable"
    worker.available=False
    attrs=status.extra_state_attributes
    assert attrs["last_frame_change"]=="2023-11-14T22:13:20+00:00"
    assert attrs["last_event"]=="arrival" and attrs["error"]==worker.error
    assert attrs["camera_available"] is False
    assert "private-host" not in str(attrs) and "private-session" not in str(attrs)
    worker.hub.vision=SimpleNamespace()
    assert status.extra_state_attributes["inference"]=="local"
    assert ParkingSensor(worker,"plate","License plate").extra_state_attributes is None
    print("HA config flow, runtime imports and status diagnostics OK")

asyncio.run(main())
