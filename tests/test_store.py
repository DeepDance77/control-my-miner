import os
import sqlite3
import tempfile
import unittest

import helpers  # noqa: F401  (Pfade)
from cmm.store import Store


class StoreTest(unittest.TestCase):
    def test_upgrade_from_0_1_adds_baseline(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "db.sqlite")
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE miners (id INTEGER PRIMARY KEY, host TEXT NOT NULL UNIQUE, name TEXT NOT NULL, added_at REAL NOT NULL, "
                       "info TEXT, last_seen REAL, last_error TEXT, limits TEXT, tuning_backup TEXT, guard_hits INTEGER NOT NULL DEFAULT 0)")
            db.execute("INSERT INTO miners(host,name,added_at) VALUES('1.2.3.4','alt',0)")
            db.commit()
            db.close()
            s = Store(path)
            m = s.miners()[0]
            self.assertIsNone(m["baseline"])
            s.update_miner(m["id"], baseline={"frequency": 680})
            self.assertEqual(s.miner(m["id"])["baseline"], {"frequency": 680})
            s.close()


if __name__ == "__main__":
    unittest.main()
