"""SQLite storage for internet speed measurements.

Timestamps are stored as UTC ISO-8601 strings ("YYYY-MM-DDTHH:MM:SSZ"), which
sort lexicographically and are understood by SQLite's strftime().
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

SCHEMA_VERSION = 1

MEASUREMENT_COLUMNS = (
    "ts",
    "download_mbps",
    "upload_mbps",
    "latency_ms",
    "jitter_ms",
    "server",
    "ok",
    "error",
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_from_epoch(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: str) -> sqlite3.Connection:
    """Open a connection with the pragmas this app relies on.

    WAL lets the web server read while the collector writes.
    """
    conn = sqlite3.connect(path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create or migrate the schema. Safe to call on every startup."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 1:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS measurements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                download_mbps REAL,
                upload_mbps REAL,
                latency_ms REAL,
                jitter_ms REAL,
                server TEXT,
                ok INTEGER NOT NULL DEFAULT 1,
                error TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_measurements_ts ON measurements(ts)"
        )
        conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    conn.commit()


def insert_measurement(
    conn: sqlite3.Connection,
    *,
    ts: Optional[str] = None,
    download_mbps: Optional[float] = None,
    upload_mbps: Optional[float] = None,
    latency_ms: Optional[float] = None,
    jitter_ms: Optional[float] = None,
    server: Optional[str] = None,
    ok: bool = True,
    error: Optional[str] = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO measurements
            (ts, download_mbps, upload_mbps, latency_ms, jitter_ms, server, ok, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ts or utc_now(),
            download_mbps,
            upload_mbps,
            latency_ms,
            jitter_ms,
            server,
            1 if ok else 0,
            error,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


_RANGE_RE = None


def parse_range(value: str) -> Optional[timedelta]:
    """Parse a range like '6h', '24h', '7d', '30d', '90d'.

    Returns None for 'all' (or anything unrecognized), meaning no lower bound.
    """
    import re

    global _RANGE_RE
    if _RANGE_RE is None:
        _RANGE_RE = re.compile(r"^(\d+)\s*([smhdw])$")
    value = (value or "").strip().lower()
    if value in ("", "all"):
        return None
    match = _RANGE_RE.match(value)
    if not match:
        return None
    amount, unit = int(match.group(1)), match.group(2)
    seconds = amount * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]
    return timedelta(seconds=seconds)


NICE_BUCKETS = (
    60,
    300,
    900,
    1800,
    3600,
    10800,
    21600,
    43200,
    86400,
    604800,
)


def auto_bucket(span_seconds: Optional[float], target_points: int = 400) -> Optional[int]:
    """Pick a bucket size that yields roughly `target_points` points.

    Returns None for very short spans where raw samples are already sparse
    enough (the caller then skips aggregation).
    """
    if span_seconds is None or span_seconds <= 0:
        return None
    if span_seconds <= target_points * 60:
        return None
    ideal = span_seconds / target_points
    for bucket in NICE_BUCKETS:
        if bucket >= ideal:
            return bucket
    return NICE_BUCKETS[-1]


def query_measurements(
    conn: sqlite3.Connection,
    *,
    from_ts: Optional[str] = None,
    to_ts: Optional[str] = None,
    bucket: Optional[int] = None,
    limit: int = 10000,
) -> list[dict[str, Any]]:
    """Return measurements, optionally aggregated into time buckets.

    Failed measurements are excluded from aggregates but are still available
    through `latest()` metadata; charts only show successful samples.
    """
    clauses = ["ok = 1"]
    params: list[Any] = []
    if from_ts:
        clauses.append("ts >= ?")
        params.append(from_ts)
    if to_ts:
        clauses.append("ts <= ?")
        params.append(to_ts)
    where = " AND ".join(clauses)

    if bucket and bucket > 0:
        rows = conn.execute(
            f"""
            SELECT
                (CAST(strftime('%s', ts) AS INTEGER) / ?) * ? AS bucket_ts,
                AVG(download_mbps) AS download_mbps,
                AVG(upload_mbps) AS upload_mbps,
                AVG(latency_ms) AS latency_ms,
                AVG(jitter_ms) AS jitter_ms,
                COUNT(*) AS samples
            FROM measurements
            WHERE {where}
            GROUP BY bucket_ts
            ORDER BY bucket_ts
            LIMIT ?
            """,
            [bucket, bucket, *params, limit],
        ).fetchall()
        return [
            {
                "ts": iso_from_epoch(row["bucket_ts"]),
                "download_mbps": row["download_mbps"],
                "upload_mbps": row["upload_mbps"],
                "latency_ms": row["latency_ms"],
                "jitter_ms": row["jitter_ms"],
                "samples": row["samples"],
            }
            for row in rows
        ]

    rows = conn.execute(
        f"""
        SELECT ts, download_mbps, upload_mbps, latency_ms, jitter_ms
        FROM measurements
        WHERE {where}
        ORDER BY ts
        LIMIT ?
        """,
        [*params, limit],
    ).fetchall()
    return [dict(row) for row in rows]


def latest(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return the most recent successful sample and the most recent failure."""
    ok_row = conn.execute(
        "SELECT * FROM measurements WHERE ok = 1 ORDER BY ts DESC LIMIT 1"
    ).fetchone()
    fail_row = conn.execute(
        "SELECT * FROM measurements WHERE ok = 0 ORDER BY ts DESC LIMIT 1"
    ).fetchone()
    total = conn.execute("SELECT COUNT(*) FROM measurements").fetchone()[0]
    first = conn.execute("SELECT MIN(ts) FROM measurements").fetchone()[0]
    return {
        "last_ok": dict(ok_row) if ok_row else None,
        "last_failure": dict(fail_row) if fail_row else None,
        "total": total,
        "first_ts": first,
    }


def range_bounds(
    conn: sqlite3.Connection, from_ts: Optional[str]
) -> tuple[Optional[str], Optional[float]]:
    """Return (lower_bound, span_seconds) for auto-bucketing."""
    upper = conn.execute("SELECT MAX(ts) FROM measurements WHERE ok = 1").fetchone()[0]
    lower = from_ts or conn.execute(
        "SELECT MIN(ts) FROM measurements WHERE ok = 1"
    ).fetchone()[0]
    if not lower or not upper:
        return from_ts, None
    try:
        low_dt = datetime.strptime(lower, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
        high_dt = datetime.strptime(upper, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return from_ts, None
    return from_ts, (high_dt - low_dt).total_seconds()
