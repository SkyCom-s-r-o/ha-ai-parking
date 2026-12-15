"""Regression tests for the arrival notification example (Unix-second payloads)."""
from datetime import datetime, timezone
from pathlib import Path
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "arrival-notification.yaml"
PAYLOAD_TIMES = ("arrival_at", "confirmed_at", "identified_at", "capture_at", "photo_at", "emitted_at")


def _as_timestamp(value, default=None):
    """Mimic Home Assistant: numbers are not valid input, ISO strings are."""
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            pass
    if default is not None:
        return default
    raise ValueError(f"as_timestamp got invalid input '{value}'")


def _timestamp_custom(value, fmt="%Y-%m-%d %H:%M:%S", local=True):
    return datetime.fromtimestamp(float(value), timezone.utc).strftime(fmt)


class ArrivalNotificationExampleTest(unittest.TestCase):
    def test_unix_payload_times_are_not_parsed_with_as_timestamp(self):
        text = EXAMPLE.read_text(encoding="utf-8")
        for field in PAYLOAD_TIMES:
            self.assertIsNone(
                re.search(r"as_timestamp\(\s*ev\." + field, text),
                f"{field} is Unix seconds; as_timestamp() rejects numbers in Home Assistant",
            )

    def test_variables_render_with_unix_seconds(self):
        try:
            import jinja2
        except ImportError:  # pragma: no cover
            self.skipTest("jinja2 not installed")
        env = jinja2.Environment(undefined=jinja2.StrictUndefined)
        env.filters["timestamp_custom"] = _timestamp_custom
        env.filters["float"] = float
        env.globals["as_timestamp"] = _as_timestamp
        automation = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
        variables = automation["actions"][0]["variables"]
        ev = {"arrival_at": 1797323268.79, "photo_at": 1797323275.2, "plate": None}
        for photo_at, expected_photo in ((1797323275.2, "08:27:55"), (None, "—")):
            ev["photo_at"] = photo_at
            rendered = {
                key: env.from_string(value).render(ev=ev)
                for key, value in variables.items()
                if key != "ev"
            }
            self.assertEqual(rendered["arrival_text"], "08:27:48")
            self.assertEqual(rendered["photo_text"], expected_photo)


if __name__ == "__main__":
    unittest.main()
