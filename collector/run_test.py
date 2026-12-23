#!/usr/bin/env python3
"""Run one internet speed test and store the result in SQLite.

Intended to be triggered by a systemd timer. Exits non-zero if the test failed
(a failed measurement is still recorded with ok=0), so systemd surfaces the
problem. Overlapping runs are prevented with an flock on the database directory.
"""

from __future__ import annotations

import fcntl
import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from speedtracker import db  # noqa: E402
from speedtracker.speedtest import SpeedtestError, run_speedtest  # noqa: E402

log = logging.getLogger("speedtracker.collector")


def db_path() -> Path:
    return Path(
        os.environ.get("SPEEDTRACKER_DB", str(ROOT / "data" / "speed.db"))
    ).resolve()


def acquire_lock(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    handle = open(directory / ".collector.lock", "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )

    path = db_path()
    lock = acquire_lock(path.parent)
    if lock is None:
        log.warning("another collector run is in progress; skipping")
        return 0

    try:
        conn = db.connect(str(path))
        db.init_db(conn)
    except Exception:
        log.exception("could not open database at %s", path)
        return 1

    try:
        measurement = run_speedtest(timeout=int(os.environ.get("SPEEDTEST_TIMEOUT", "120")))
        db.insert_measurement(
            conn,
            download_mbps=measurement.download_mbps,
            upload_mbps=measurement.upload_mbps,
            latency_ms=measurement.latency_ms,
            jitter_ms=measurement.jitter_ms,
            server=measurement.server,
            ok=True,
        )
        log.info(
            "ok provider=%s down=%.2fMbps up=%.2fMbps latency=%sms server=%s",
            measurement.provider,
            measurement.download_mbps,
            measurement.upload_mbps,
            measurement.latency_ms,
            measurement.server,
        )
        return 0
    except SpeedtestError as exc:
        db.insert_measurement(conn, ok=False, error=str(exc))
        log.error("speed test failed: %s", exc)
        return 1
    except Exception as exc:  # noqa: BLE001 - never lose the run silently
        db.insert_measurement(conn, ok=False, error=f"unexpected: {exc}")
        log.exception("unexpected failure during speed test")
        return 1
    finally:
        conn.close()
        lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
