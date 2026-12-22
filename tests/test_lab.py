import json
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scripts import lab


class Lab(unittest.TestCase):
    def test_control(self):
        self.assertEqual(lab.expected(), dict(count=1000, total=4388500,
            sha256="f44a5c5e3e3a2ec70f7aebe2915716f62ec662af5ea4b05d1b53e0208f974728"))

    def test_sql_api(self):
        rows = "\n".join(f"{i}|order-{i}|{17*i%10000}" for i in range(1,1001))
        with patch.object(lab, "sql", return_value=rows) as sql, patch.object(lab, "k") as k:
            k.return_value = json.dumps(lab.expected())
            self.assertEqual(lab.measure("unit"), lab.expected())
            k.return_value = "{}"
            with self.assertRaisesRegex(RuntimeError, "API"):
                lab.measure("unit")
            sql.return_value = rows.replace("order-1|", "order-X|")
            with self.assertRaisesRegex(RuntimeError, "SQL"):
                lab.measure("unit")

    def test_reject_incomplete(self):
        with patch.object(lab, "save"), patch.object(lab, "get") as get, patch.object(lab, "v"):
            for status, items in [({"phase": "PartiallyFailed"}, []),
                                  ({"phase": "Completed"}, []),
                                  ({"phase": "Completed", "warnings": 1}, []),
                                  ({"phase": "Completed"}, [{"spec":{"volume":"vault"},
                                                             "status":{"phase":"Failed"}}])]:
                get.side_effect = [{"status":status}, {"items":items}]
                with self.assertRaises(RuntimeError):
                    lab.completed("backup","unit","podvolumebackups","backup")

    def test_delete_blocked(self):
        with tempfile.TemporaryDirectory() as d, patch.object(lab,"STATE",Path(d)), \
                patch.object(lab,"baseline",return_value={}), patch.object(lab,"k") as k:
            Path(d,"manual").write_text("manual-1")
            Path(d,"manual-1").write_text(json.dumps(lab.expected()))
            with self.assertRaisesRegex(RuntimeError,"Source changed"):
                lab.delete()
            k.assert_not_called()

    def test_delete_requires_schedule(self):
        with tempfile.TemporaryDirectory() as d, patch.object(lab, "STATE", Path(d)), \
                patch.object(lab, "baseline", return_value=lab.expected()), \
                patch.object(lab, "completed"), patch.object(lab, "k") as k, \
                patch.object(lab, "get", return_value={"status":{"phase":"Available"}}):
            Path(d, "manual").write_text("manual-1")
            Path(d, "manual-1").write_text(json.dumps(lab.expected()))
            with self.assertRaisesRegex(RuntimeError, "Scheduled"):
                lab.delete()
            k.assert_not_called()

    def test_wrong_cluster(self):
        with tempfile.TemporaryDirectory() as d, patch.object(lab,"STATE",Path(d)), \
                patch.object(lab,"RUN",Path(d)/"run"), patch.object(lab,"get") as g, \
                patch.object(lab,"report"), patch.object(lab,"k") as k, \
                patch("sys.argv",["lab","delete-app"]):
            Path(d,"uid").write_text("first")
            g.return_value = {"metadata":{"uid":"another"}}
            with self.assertRaises(SystemExit):
                lab.main()
            k.assert_not_called()

    def test_sqlite_roundtrip(self):
        import sqlite3
        with sqlite3.connect(":memory:") as source, sqlite3.connect(":memory:") as dest:
            source.executescript("""CREATE TABLE orders(id INTEGER PRIMARY KEY, label TEXT, cents INTEGER);
            WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<1000)
            INSERT INTO orders SELECT i,'order-'||i,i*17%10000 FROM n;""")
            source.backup(dest)
            query = "SELECT id,label,cents FROM orders ORDER BY id"
            fmt = lambda db: "".join("%s|%s|%s\n"%row for row in db.execute(query))
            self.assertEqual(fmt(source),fmt(dest))
            self.assertEqual(hashlib.sha256(fmt(dest).encode()).hexdigest(),lab.expected()["sha256"])
            dest.execute("UPDATE orders SET cents=cents+1 WHERE id=1")
            self.assertNotEqual(fmt(source),fmt(dest))
