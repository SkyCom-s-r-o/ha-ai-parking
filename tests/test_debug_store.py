import tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from custom_components.skycom_ai_parking.core import Store

class DebugTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"db"
        self.store=Store(self.path)
    def tearDown(self):
        self.store.close();self.tmp.cleanup()
    def test_retention_and_restart(self):
        self.store.debug_config(True,1)
        key=self.store.debug_add("a","s","ocr",{"plate":"BA123XY"},b"test")
        self.store.close()
        self.store=Store(self.path)
        self.store.debug_config(True,1)
        self.assertIsNotNone(self.store.debug_detail(key))
        with patch("custom_components.skycom_ai_parking.debug_store.time.time",return_value=time.time()+3700):
            self.assertIsNone(self.store.debug_detail(key))
    def test_row_limit(self):
        self.store.debug_config(True,24)
        with patch("custom_components.skycom_ai_parking.debug_store.MAX_ROWS",3):
            first=self.store.debug_add("a","s","ocr",{})
            for _ in range(3):self.store.debug_add("a","s","ocr",{})
            self.assertEqual(len(self.store.debug_list()),3)
            self.assertIsNone(self.store.debug_detail(first))
    def test_byte_limit(self):
        self.store.debug_config(True,24)
        with patch("custom_components.skycom_ai_parking.debug_store.MAX_BYTES",100):
            first=self.store.debug_add("a","s","ocr",{},b"a"*60)
            self.store.debug_add("a","s","ocr",{},b"b"*60)
            self.assertIsNone(self.store.debug_detail(first))
            self.assertEqual(len(self.store.debug_list()),1)
    def test_disabled_no_capture(self):
        self.assertIsNone(self.store.debug_add("a","s","ocr",{},b"test"))
        self.assertEqual(self.store.debug_list(),[])
