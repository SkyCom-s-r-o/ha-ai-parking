"""Guard the public dashboard against accidental disclosure and format drift."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import yaml


ROOT=Path(__file__).parents[1]/"examples"


class DashboardTests(unittest.TestCase):
    def test_formats_match(self):
        source=yaml.safe_load((ROOT/"ai-parking-dashboard.yaml").read_text(encoding="utf-8"))
        target=json.loads((ROOT/"dashboard.json").read_text(encoding="utf-8"))
        self.assertEqual(source,target)
        self.assertEqual(len(source["views"]),3)
        self.assertEqual(sum(len(s["cards"]) for v in source["views"] for s in v["sections"]),42)

    def test_generator(self):
        generated=subprocess.check_output([sys.executable,str(ROOT/"dashboard_generator.py")],text=True,encoding="utf-8")
        self.assertEqual(json.loads(generated),json.loads((ROOT/"dashboard.json").read_text(encoding="utf-8")))

    def test_example_entities(self):
        for name in ("ai-parking-dashboard.yaml","dashboard.json","dashboard_generator.py"):
            content=(ROOT/name).read_text(encoding="utf-8")
            self.assertNotRegex(content.lower(),r"pristresok|driveway|reolink|2560×1440")
