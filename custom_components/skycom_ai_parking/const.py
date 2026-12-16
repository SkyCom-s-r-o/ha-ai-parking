VERSION = "0.5.1"
from .ai_config import PROFILE_DEFAULTS, CONNECTION_DEFAULTS

DOMAIN = "skycom_ai_parking"
PLATFORMS = ["sensor", "binary_sensor", "switch", "button", "event", "image"]
DEFAULTS = {**PROFILE_DEFAULTS, **CONNECTION_DEFAULTS, "model": "gpt-5.4-mini", "daily_limit": 0.1,
            "monthly_limit": 1.0, "input_price": 0.75, "output_price": 4.5,
            "debug_enabled": False, "debug_hours": 24, "history_days": 90, "photo_days": 30, "photos": False,
            "departure_ai": False, "inference_url": "", "empty_interval": 3, "occupied_interval": 15, "trigger_interval": 15, "arrival_seconds": 5, "departure_seconds": 10}

# Hostname of the bundled local add-on on the Supervisor network.
DEFAULT_INFERENCE_URL = "http://local-skycom-ai-parking-inference:8099"

# Supervisor derives the repository prefix from SHA-1 of the lowercase URL.
import hashlib
REPOSITORY_URL = "https://github.com/SkyCom-s-r-o/ha-ai-parking"
DEFAULT_INFERENCE_URLS = (DEFAULT_INFERENCE_URL,) + tuple(
    "http://" + hashlib.sha1(url.lower().encode(), usedforsecurity=False).hexdigest()[:8] + "-skycom-ai-parking-inference:8099"
    for url in (REPOSITORY_URL, REPOSITORY_URL + ".git", REPOSITORY_URL + "#main", REPOSITORY_URL + "/")
)
