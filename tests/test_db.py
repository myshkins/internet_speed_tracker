import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from speedtracker import db


class DbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "speed.db")
        self.conn = db.connect(self.path)
        db.init_db(self.conn)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_init_is_idempotent(self):
        db.init_db(self.conn)
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, db.SCHEMA_VERSION)

    def test_insert_and_query(self):
        db.insert_measurement(
            self.conn,
            ts="2026-01-01T00:00:00Z",
            download_mbps=100.0,
            upload_mbps=20.0,
            latency_ms=10.0,
            server="Test (Nowhere)",
        )
        rows = db.query_measurements(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["download_mbps"], 100.0)
        self.assertEqual(rows[0]["ts"], "2026-01-01T00:00:00Z")

    def test_failed_measurements_excluded_from_chart_data(self):
        db.insert_measurement(self.conn, ts="2026-01-01T00:00:00Z", ok=False, error="boom")
        db.insert_measurement(
            self.conn, ts="2026-01-01T00:30:00Z", download_mbps=10.0
        )
        rows = db.query_measurements(self.conn)
        self.assertEqual(len(rows), 1)
        latest = db.latest(self.conn)
        self.assertEqual(latest["last_failure"]["error"], "boom")
        self.assertEqual(latest["last_ok"]["download_mbps"], 10.0)
        self.assertEqual(latest["total"], 2)

    def test_aggregation_by_bucket(self):
        for minute, down in [
            (0, 10.0),
            (5, 20.0),
            (10, 30.0),
            (15, 40.0),
        ]:
            db.insert_measurement(
                self.conn,
                ts=f"2026-01-01T00:{minute:02d}:00Z",
                download_mbps=down,
            )
        rows = db.query_measurements(self.conn, bucket=600)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["download_mbps"], 15.0)
        self.assertEqual(rows[1]["download_mbps"], 35.0)
        self.assertEqual(rows[0]["samples"], 2)

    def test_query_range_bounds(self):
        db.insert_measurement(self.conn, ts="2026-01-01T00:00:00Z", download_mbps=1.0)
        db.insert_measurement(self.conn, ts="2026-01-02T00:00:00Z", download_mbps=2.0)
        rows = db.query_measurements(
            self.conn, from_ts="2026-01-01T12:00:00Z"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["download_mbps"], 2.0)

    def test_range_bounds_span(self):
        db.insert_measurement(self.conn, ts="2026-01-01T00:00:00Z", download_mbps=1.0)
        db.insert_measurement(self.conn, ts="2026-01-02T00:00:00Z", download_mbps=2.0)
        from_ts, span = db.range_bounds(self.conn, None)
        self.assertIsNone(from_ts)
        self.assertEqual(span, 86400)


class RangeTest(unittest.TestCase):
    def test_parse_range(self):
        self.assertEqual(db.parse_range("6h"), timedelta(hours=6))
        self.assertEqual(db.parse_range("7d"), timedelta(days=7))
        self.assertEqual(db.parse_range("30m"), timedelta(minutes=30))
        self.assertIsNone(db.parse_range("all"))
        self.assertIsNone(db.parse_range("garbage"))

    def test_auto_bucket(self):
        self.assertIsNone(db.auto_bucket(None))
        self.assertIsNone(db.auto_bucket(3600))
        self.assertEqual(db.auto_bucket(86400), 300)
        self.assertEqual(db.auto_bucket(30 * 86400), 10800)


if __name__ == "__main__":
    unittest.main()
