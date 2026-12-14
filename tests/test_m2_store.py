"""SQLite store: WAL, forward-only migrations, persistence-mode detection, restart persistence."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import _m2
from _support import catalog

from processguard.server.orchestrator import Orchestrator
from processguard.server.store import Store, StorageError


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "data"

    def tearDown(self):
        self.tmp.cleanup()

    def test_wal_and_migrations(self):
        s = Store(self.dir)
        self.assertEqual(s.journal_mode, "wal")
        self.assertEqual(s.applied_now, ["0001_init", "0002_meta"])
        self.assertEqual(s.schema_versions(), ["0001_init", "0002_meta"])
        s.close()
        s2 = Store(self.dir)
        self.assertEqual(s2.applied_now, [])  # idempotent: nothing re-applied
        self.assertEqual(s2.q("PRAGMA foreign_keys")[0][0], 1)
        s2.close()

    def test_requires_data_dir(self):
        old = os.environ.pop("PG_DATA_DIR", None)
        try:
            with self.assertRaises(StorageError):
                Store()
        finally:
            if old is not None:
                os.environ["PG_DATA_DIR"] = old

    def test_persistence_durable_when_mounted(self):
        s = Store(self.dir, mount_check=lambda p: True)
        self.assertEqual(s.persistence["mode"], "durable")
        self.assertEqual(s.persistence["boots"], 1)
        s.close()
        s = Store(self.dir, mount_check=lambda p: True)
        self.assertEqual((s.persistence["mode"], s.persistence["boots"]), ("durable", 2))
        s.close()

    def test_persistence_ephemeral_when_not_mounted(self):
        s = Store(self.dir, mount_check=lambda p: False)
        self.assertEqual(s.persistence["mode"], "ephemeral")
        self.assertIn("PG_DATA_DIR is not a mount point", s.persistence["reasons"])
        s.close()

    def test_persistence_ephemeral_when_marker_lost(self):
        Store(self.dir, mount_check=lambda p: True).close()
        (self.dir / ".instance_marker").unlink()
        s = Store(self.dir, mount_check=lambda p: True)
        self.assertEqual(s.persistence["mode"], "ephemeral")
        self.assertTrue(any("marker missing" in r for r in s.persistence["reasons"]))
        s.close()

    def test_memory_is_ephemeral(self):
        self.assertEqual(Store(":memory:").persistence["mode"], "ephemeral")

    def test_restart_keeps_completed_analysis(self):
        s = Store(self.dir)
        o = Orchestrator(s, catalog())
        aid = _m2.run_text(o, "Keep ammonia violations at or below 5 days and minimize aeration electricity.")
        before = (s.get(aid), s.events(aid), s.claims(aid), s.llm_calls(aid), o.bundle(aid))
        s.close()
        s2 = Store(self.dir)
        o2 = Orchestrator(s2, catalog())
        after = (s2.get(aid), s2.events(aid), s2.claims(aid), s2.llm_calls(aid), o2.bundle(aid))
        self.assertEqual(before, after)
        self.assertEqual(after[0]["state"], "COMPLETED")
        self.assertEqual(o2.resume_incomplete(), {})
        s2.close()

    def test_failed_migration_rolls_back(self):
        s = Store(self.dir)
        s.close()
        con = sqlite3.connect(self.dir / "processguard.db")
        con.execute("DELETE FROM schema_migrations WHERE version='0002_meta'")
        con.commit()
        con.close()
        with self.assertRaises(sqlite3.OperationalError):  # meta table already exists -> transaction rolled back
            Store(self.dir)
        con = sqlite3.connect(self.dir / "processguard.db")
        self.assertEqual([r[0] for r in con.execute("SELECT version FROM schema_migrations")], ["0001_init"])
        con.close()


if __name__ == "__main__":
    unittest.main()
