import importlib.util
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location("parking_core",Path(__file__).parents[1]/"custom_components/skycom_ai_parking/core.py")
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)

class ParkingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"db.sqlite"
        self.store=core.Store(self.path)
        self.machine=core.Machine(self.store,"a")
    def tearDown(self):
        self.store.close();self.tmp.cleanup()
    def arrival(self):
        for t in (100,103,106): self.machine.observe(True,t)
        return self.store.current("a")
    def test_arrival_debounce(self):
        self.machine.observe(True,100);self.machine.observe(False,101)
        self.assertIsNone(self.store.current("a"))
        self.assertEqual(self.arrival()["arrival"],100)
    def test_24_hour_stable(self):
        old=self.arrival()
        for t in range(120,86500,15): self.machine.observe(True,t)
        self.assertEqual(self.store.current("a")["id"],old["id"])
        self.assertEqual(len(self.store.history()),1)
        self.assertEqual(self.store.totals("2026-12-14")["month"],0)
    def test_departure(self):
        old=self.arrival()
        for t in (120,125,131): self.machine.observe(False,t)
        self.assertIsNone(self.store.current("a"))
        self.assertEqual(self.store.history()[0]["departure"],120)
    def test_occlusion(self):
        old=self.arrival()
        self.machine.observe(False,120);self.machine.observe(None,121);self.machine.observe(True,130)
        self.assertEqual(old["id"],self.store.current("a")["id"])
    def test_restart(self):
        old=self.arrival();self.store.close()
        self.store=core.Store(self.path)
        self.machine=core.Machine(self.store,"a")
        self.machine.observe(True,150)
        self.assertEqual(old["id"],self.store.current("a")["id"])
    def test_restart_departure(self):
        old=self.arrival();self.machine=core.Machine(self.store,"a")
        for t in (200,205,211):self.machine.observe(False,t)
        self.assertEqual(self.store.history()[0]["departure_uncertain"],1)
    def test_replacement(self):
        old=self.arrival();self.store.identify(old["id"],{"plate":"XX123XX"})
        for t in (120,123,126):self.machine.observe(True,t,"XX456XX")
        self.assertEqual(len(self.store.history()),2)
        self.assertEqual(self.store.current("a")["plate"],"XX456XX")
    def test_budget_restart(self):
        old=self.arrival()
        rid=self.store.reserve(old["id"],"a","2026-12-14","arrival",100,200,200,"test")
        self.assertTrue(rid);self.store.close();self.store=core.Store(self.path)
        self.assertEqual(self.store.rows("SELECT state FROM usage")[0]["state"],"unknown_outcome")
        self.assertIsNone(self.store.reserve(old["id"],"a","2026-12-14","manual",101,200,200,"test"))
    def test_attempt_cap(self):
        sid=self.arrival()["id"]
        for _ in range(2):self.assertTrue(self.store.reserve(sid,"a","2026-12-14","arrival",1,100,100,"test"))
        self.assertIsNone(self.store.reserve(sid,"a","2026-12-14","arrival",1,100,100,"test"))
    def test_ocr(self):
        self.assertEqual(core.consensus([("XX123XX",.99),("XX 123 XX",.95)]),("XX123XX",.95))
        self.assertEqual(core.consensus([("XX123XX",.99),("XX456XX",.95)]),(None,None))
        self.assertIsNone(core.normalize("XX?123"))
    def test_manual_protection(self):
        sid=self.arrival()["id"]
        self.store.identify(sid,{"plate":"XX123XX"},True)
        self.store.identify(sid,{"plate":"XX456XX"})
        self.assertEqual(self.store.current("a")["plate"],"XX123XX")
    def test_retention(self):
        sid=self.arrival()["id"]
        self.store.purge(10000000,90,30)
        self.assertEqual(self.store.current("a")["id"],sid)
    def test_multi_space(self):
        self.arrival();m=core.Machine(self.store,"b")
        for t in (100,103,106):m.observe(True,t)
        self.assertEqual(len(self.store.history()),2)
    def test_unique(self):
        sid=self.arrival()["id"]
        self.assertEqual(self.store.transition("a",200,"arrival"),sid)

    def test_conflicting_cloud_does_not_replace_local(self):
        sid=self.arrival()["id"]
        self.store.identify(sid,{"plate":"XX123XX","source":"local"})
        self.store.identify(sid,{"plate":"XX456XX","source":"cloud_consensus"})
        self.assertEqual(self.store.current("a")["plate"],"XX123XX")
    def test_manual_can_keep_photo(self):
        sid=self.arrival()["id"]
        self.store.identify(sid,{"plate":"XX123XX"},True)
        self.store.identify(sid,{"departure_photo":"photo.jpg"})
        self.assertEqual(self.store.current("a")["departure_photo"],"photo.jpg")
    def test_distinct_session_limits(self):
        a=self.arrival()["id"]
        self.assertTrue(self.store.reserve(a,"a","2026-12-14","arrival",100,500,500,"test"))
        self.assertTrue(self.store.reserve(a,"a","2026-12-14","arrival",100,500,500,"test"))
        self.assertIsNone(self.store.reserve(a,"a","2026-12-14","retry",100,500,500,"test"))
        self.assertTrue(self.store.reserve(a,"a","2026-12-14","departure",100,500,500,"test"))
        self.assertIsNone(self.store.reserve(a,"a","2026-12-14","departure",100,500,500,"test"))

    def test_async_evidence_cannot_cross_sessions(self):
        old=self.arrival()["id"]
        self.store.transition("a",120,"departure")
        sid=self.store.transition("a",130,"arrival")
        self.assertFalse(self.store.identify_current("a",old,{"plate":"XX123XX","identified_at":140}))
        self.assertIsNone(self.store.current("a")["plate"])
        self.assertTrue(self.store.identify_current("a",sid,{"plate":"XX456XX","identified_at":141}))
        self.assertFalse(self.store.identify_current("a",sid,{"plate":"XX123XX","identified_at":142}))
        self.assertEqual(self.store.current("a")["identified_at"],141)

    def test_timing_migration_preserves_existing_session(self):
        sid=self.arrival()["id"]
        with self.store.lock,self.store.db:
            for name in ("confirmed_at","identified_at","arrival_photo_at"):
                self.store.db.execute("ALTER TABLE sessions DROP COLUMN "+name)
            self.store.db.execute("PRAGMA user_version=1")
        self.store.close()
        self.store=core.Store(self.path)
        self.assertEqual(self.store.current("a")["id"],sid)
        self.assertIsNone(self.store.current("a")["confirmed_at"])
        self.assertEqual(self.store.rows("PRAGMA user_version")[0]["user_version"],2)
