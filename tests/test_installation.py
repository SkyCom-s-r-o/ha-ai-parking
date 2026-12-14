import ast
import json
from pathlib import Path
import unittest

ROOT=Path(__file__).parents[1]/"custom_components"/"skycom_ai_parking"

class InstallationTests(unittest.TestCase):
    def test_no_mandatory_native_ml_dependencies(self):
        manifest=json.loads((ROOT/"manifest.json").read_text())
        self.assertEqual(manifest["requirements"],[])
    def test_package_import_does_not_import_runtime(self):
        source=ast.parse((ROOT/"__init__.py").read_text())
        for node in source.body:
            if isinstance(node,ast.ImportFrom):
                self.assertNotIn(node.module,("runtime","api","vision"))
                self.assertNotIn("api",[x.name for x in node.names])
    def test_flow_is_native(self):
        source=(ROOT/"config_flow.py").read_text()
        self.assertIn("selector.TextSelector()",source)
        self.assertIn("async_show_form",source)
        self.assertIn("async_create_entry",source)
