#!/usr/bin/env python3
"""Local web app serving the speed history and its JSON API.

Pure standard library, so it runs under a bare NixOS python3 without a
virtualenv. Listens on 0.0.0.0 by default so other machines on the LAN can
view it; set SPEEDTRACKER_HOST=127.0.0.1 to restrict it to this host.

Endpoints:
  GET /                      chart UI
  GET /static/<file>         static assets
  GET /api/measurements      ?range=6h|24h|7d|30d|all, ?from=&to=, ?bucket=SECONDS
  GET /api/latest            last success, last failure, totals
  GET /api/health            liveness check
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from speedtracker import db  # noqa: E402

STATIC_DIR = Path(__file__).resolve().parent / "static"
log = logging.getLogger("speedtracker.web")

DB_PATH = Path(
    os.environ.get("SPEEDTRACKER_DB", str(ROOT / "data" / "speed.db"))
).resolve()
HOST = os.environ.get("SPEEDTRACKER_HOST", "0.0.0.0")
PORT = int(os.environ.get("SPEEDTRACKER_PORT", "8765"))


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "SpeedTracker/1.0"

    def log_message(self, fmt: str, *args) -> None:
        log.info("%s - %s", self.address_string(), fmt % args)

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message: str, status: int = 400) -> None:
        self._send_json({"error": message}, status=status)

    def _serve_static(self, url_path: str) -> None:
        relative = url_path[len("/static/") :] if url_path.startswith("/static/") else "index.html"
        if relative in ("", "/"):
            relative = "index.html"
        candidate = (STATIC_DIR / relative).resolve()
        if STATIC_DIR not in candidate.parents and candidate != STATIC_DIR:
            self._send_error_json("not found", 404)
            return
        if not candidate.is_file():
            self._send_error_json("not found", 404)
            return
        content = candidate.read_bytes()
        content_type = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in (
            "application/javascript",
            "application/json",
        ):
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def _api_measurements(self, query: dict[str, list[str]]) -> None:
        def first(name: str, default: str | None = None) -> str | None:
            values = query.get(name)
            return values[0] if values else default

        range_value = first("range", "24h")
        from_param = first("from")
        to_param = first("to")

        if range_value and range_value.lower() != "all" and db.parse_range(range_value) is None:
            self._send_error_json("range must be one of 6h, 24h, 7d, 30d, all, or an Ns/Nm/Nh/Nd/Nw span")
            return

        try:
            from_dt = parse_iso(from_param) if from_param else None
            to_dt = parse_iso(to_param) if to_param else None
        except ValueError:
            self._send_error_json("from/to must be ISO-8601 UTC, e.g. 2026-01-01T00:00:00Z")
            return

        if from_dt is None:
            delta = db.parse_range(range_value or "24h")
            if delta is not None:
                from_dt = (to_dt or datetime.now(timezone.utc)) - delta

        from_ts = iso_utc(from_dt) if from_dt else None
        to_ts = iso_utc(to_dt) if to_dt else None

        bucket_param = first("bucket")
        bucket: int | None
        if bucket_param:
            try:
                bucket = int(bucket_param)
            except ValueError:
                self._send_error_json("bucket must be an integer number of seconds")
                return
            if bucket <= 0:
                bucket = None
        else:
            bucket = None

        try:
            limit = int(first("limit", "10000") or "10000")
        except ValueError:
            limit = 10000

        conn = db.connect(str(DB_PATH))
        try:
            db.init_db(conn)
            _, span = db.range_bounds(conn, from_ts)
            if bucket is None:
                bucket = db.auto_bucket(span)
            points = db.query_measurements(
                conn,
                from_ts=from_ts,
                to_ts=to_ts,
                bucket=bucket,
                limit=max(1, min(limit, 100000)),
            )
            meta = db.latest(conn)
        finally:
            conn.close()

        self._send_json(
            {
                "points": points,
                "meta": {
                    "range": range_value,
                    "from": from_ts,
                    "to": to_ts,
                    "bucket": bucket,
                    "point_count": len(points),
                    "total_samples": meta["total"],
                    "first_ts": meta["first_ts"],
                    "last_ok": meta["last_ok"],
                    "last_failure": meta["last_failure"],
                },
            }
        )

    def _api_latest(self) -> None:
        conn = db.connect(str(DB_PATH))
        try:
            db.init_db(conn)
            payload = db.latest(conn)
        finally:
            conn.close()
        self._send_json(payload)

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path in ("/", "/index.html"):
                self._serve_static("index.html")
            elif path.startswith("/static/"):
                self._serve_static(path)
            elif path == "/api/measurements":
                self._api_measurements(parse_qs(parsed.query))
            elif path == "/api/latest":
                self._api_latest()
            elif path == "/api/health":
                self._send_json({"ok": True})
            else:
                self._send_error_json("not found", 404)
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001 - keep the server alive
            log.exception("request failed: %s", exc)
            try:
                self._send_error_json("internal server error", 500)
            except Exception:
                pass


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(str(DB_PATH))
    db.init_db(conn)
    conn.close()

    server = ThreadingHTTPServer((HOST, PORT), Handler)
    log.info("serving http://%s:%d/ (database: %s)", HOST, PORT, DB_PATH)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("shutting down")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
