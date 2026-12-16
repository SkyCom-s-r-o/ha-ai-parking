"""Pure tests for safe planning, identity and synchronized releases."""
import unittest
import json
import re
from pathlib import Path
import yaml
from custom_components.skycom_ai_parking.const import VERSION
from custom_components.skycom_ai_parking.lifecycle_plan import plan,version,addon_slug,integration_match,managed_url,TRUSTED_SLUGS,PROTOCOL

def entity(installed="0.5.0",latest="0.6.0",**extra):
    return {"installed":installed,"latest":latest,"available":True,"install":True,
            "progress":False,"state":"on" if version(installed)!=version(latest) else "off",**extra}

class LifecyclePlanTests(unittest.TestCase):
    def test_pair(self):
        self.assertEqual(plan(entity(),entity(),"0.5.0"),{"ok":True,"target":"0.6.0","integration":True,"addon":True,"reason":"ready"})
        self.assertEqual(plan(entity(),entity("0.6.0"),"0.5.0")["addon"],False)
        self.assertEqual(plan(entity("0.6.0"),entity(),"0.6.0")["integration"],False)
    def test_mismatch_and_unavailable(self):
        cases=[
            (entity(),entity(latest="0.7.0"),"0.5.0","different_versions"),
            (entity(installed="main"),entity(),"0.5.0","unknown_version"),
            (entity(latest="0.6.0-beta"),entity(),"0.5.0","unknown_version"),
            (entity("0.6.0"),entity(),"0.5.0","restart_required"),
            (entity(progress=True),entity(),"0.5.0","external_update"),
            (entity(available=False),entity(),"0.5.0","unavailable"),
            (None,entity(),"0.5.0","missing_entities"),
            (entity("0.6.0"),entity("0.6.0"),"0.6.0","up_to_date"),
            (entity("0.5.0","0.4.0"),entity("0.5.0","0.4.0"),"0.5.0","different_versions"),
        ]
        for i,a,r,reason in cases:
            with self.subTest(reason=reason):
                self.assertEqual(plan(i,a,r),{"ok":False,"reason":reason})
    def test_local_addon_source_outdated(self):
        self.assertEqual(plan(entity("0.5.1","0.5.2"),entity("0.5.1","0.5.1",slug="local_skycom_ai_parking_inference"),"0.5.1"),
                         {"ok":False,"reason":"local_addon_files_outdated","target":"0.5.2"})
        self.assertTrue(plan(entity("0.5.1","0.5.2"),entity("0.5.1","0.5.2",slug="local_skycom_ai_parking_inference"),"0.5.1")["ok"])
    def test_entity_identity(self):
        self.assertTrue(integration_match("hacs","1496286874",{}))
        self.assertTrue(integration_match("marketplace","other",{"release_url":"https://github.com/SkyCom-s-r-o/ha-ai-parking/releases/tag/v0.5.0"}))
        self.assertFalse(integration_match("hassio","1496286874",{}))
        self.assertFalse(integration_match("marketplace","wrong",{"release_url":"https://github.com/SkyCom-s-r-o/ha-ai-parking-fake"}))
        self.assertFalse(integration_match("marketplace","wrong",{"release_url":"https://github.com.evil.example/SkyCom-s-r-o/ha-ai-parking"}))
        for slug in TRUSTED_SLUGS:
            self.assertEqual(addon_slug(slug+"_version_latest"),slug)
            self.assertTrue(managed_url("http://"+slug.replace("_","-")+":8099",slug))
        self.assertIsNone(addon_slug("core_ssh_version_latest"))
        self.assertFalse(managed_url("http://untrusted:8099","local_skycom_ai_parking_inference"))
        self.assertTrue(managed_url("","local_skycom_ai_parking_inference"))
    def test_versions_in_sync(self):
        root=Path(__file__).parents[1]
        manifest=json.loads((root/"custom_components/skycom_ai_parking/manifest.json").read_text())
        addon=yaml.safe_load((root/"addon/skycom_ai_parking_inference/config.yaml").read_text())
        server=(root/"addon/skycom_ai_parking_inference/server.py").read_text()
        self.assertEqual(manifest["version"],VERSION)
        self.assertEqual(addon["version"],VERSION)
        self.assertIn('VERSION = "'+VERSION+'"',server)
        self.assertIn("API_PROTOCOL = "+str(PROTOCOL),server)
