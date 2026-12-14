DOMAIN = "skycom_ai_parking"
PLATFORMS = ["sensor", "binary_sensor", "switch", "button", "event", "image"]
DEFAULTS = {"mode": "local", "model": "gpt-5.4-mini", "daily_limit": 0.1,
            "monthly_limit": 1.0, "input_price": 0.75, "output_price": 4.5,
            "history_days": 90, "photo_days": 30, "photos": False,
            "departure_ai": False, "inference_url": "", "arrival_seconds": 5, "departure_seconds": 10}

# Hostname of the bundled local add-on on the Supervisor network.
DEFAULT_INFERENCE_URL = "http://local-skycom-ai-parking-inference:8099"
