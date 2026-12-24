"""Run a speed test and normalize the result.

Three providers are supported:

* librespeed    - LibreSpeed's FOSS Go client (`librespeed-cli --json`)
* ookla         - the official Ookla CLI (`speedtest --format=json ...`)
* speedtest-cli - the Python CLI (`speedtest-cli --json`)

All are parsed into a dict with Mbps and millisecond values. The provider is
auto-detected from PATH unless SPEEDTEST_PROVIDER forces one. Auto-detection
prefers LibreSpeed, then Ookla, then the Python client.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, asdict
from typing import Optional

DEFAULT_TIMEOUT = 120


class SpeedtestError(RuntimeError):
    pass


@dataclass
class Measurement:
    download_mbps: float
    upload_mbps: float
    latency_ms: Optional[float]
    jitter_ms: Optional[float]
    server: Optional[str]
    provider: str

    def as_dict(self) -> dict:
        return asdict(self)


def _number(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    return float(value)


def detect_provider() -> Optional[str]:
    forced = os.environ.get("SPEEDTEST_PROVIDER", "auto").strip().lower()
    if forced in ("librespeed", "ookla", "speedtest-cli"):
        return forced
    if shutil.which("librespeed-cli"):
        return "librespeed"
    if shutil.which("speedtest"):
        return "ookla"
    if shutil.which("speedtest-cli"):
        return "speedtest-cli"
    return None


def _bits_per_second_to_mbps(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    return float(value) / 1_000_000.0


def _bytes_per_second_to_mbps(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    return float(value) * 8.0 / 1_000_000.0


def _select_librespeed_report(payload):
    # librespeed-cli --json prints a JSON array with one report per tested
    # server (a single auto-selected server is still a one-element array).
    # A bare object is accepted too, for older output or fake clients.
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list):
        reports = [item for item in payload if isinstance(item, dict)]
        if not reports:
            raise SpeedtestError("librespeed returned no usable results")
        return max(reports, key=lambda item: _number(item.get("download")) or 0.0)
    raise SpeedtestError(
        "unexpected librespeed output: expected a JSON object or array, "
        f"got {type(payload).__name__}"
    )


def parse_librespeed(payload) -> Measurement:
    payload = _select_librespeed_report(payload)
    server = payload.get("server") or {}
    server_label = server.get("name") or server.get("url") or None
    # LibreSpeed's --json output already reports speeds in Mbps.
    return Measurement(
        download_mbps=_number(payload.get("download")) or 0.0,
        upload_mbps=_number(payload.get("upload")) or 0.0,
        latency_ms=payload.get("ping"),
        jitter_ms=payload.get("jitter"),
        server=server_label,
        provider="librespeed",
    )


def parse_ookla(payload: dict) -> Measurement:
    download = payload.get("download") or {}
    upload = payload.get("upload") or {}
    ping = payload.get("ping") or {}
    server = payload.get("server") or {}
    server_label = None
    if server:
        name = server.get("name") or "unknown"
        location = server.get("location") or server.get("country") or ""
        server_label = f"{name} ({location})".strip()
    return Measurement(
        download_mbps=_bytes_per_second_to_mbps(download.get("bandwidth")) or 0.0,
        upload_mbps=_bytes_per_second_to_mbps(upload.get("bandwidth")) or 0.0,
        latency_ms=ping.get("latency"),
        jitter_ms=ping.get("jitter"),
        server=server_label,
        provider="ookla",
    )


def parse_speedtest_cli(payload: dict) -> Measurement:
    server = payload.get("server") or {}
    server_label = None
    if server:
        name = server.get("name") or server.get("sponsor") or "unknown"
        country = server.get("country") or ""
        server_label = f"{name} ({country})".strip()
    return Measurement(
        download_mbps=_bits_per_second_to_mbps(payload.get("download")) or 0.0,
        upload_mbps=_bits_per_second_to_mbps(payload.get("upload")) or 0.0,
        latency_ms=payload.get("ping"),
        jitter_ms=None,
        server=server_label,
        provider="speedtest-cli",
    )


def _run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
        )
    except FileNotFoundError as exc:
        raise SpeedtestError(f"command not found: {cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise SpeedtestError(f"speed test timed out after {timeout}s") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise SpeedtestError(
            f"{cmd[0]} exited with {exc.returncode}: {detail[:500]}"
        ) from exc


def run_speedtest(
    provider: Optional[str] = None, timeout: int = DEFAULT_TIMEOUT
) -> Measurement:
    provider = provider or detect_provider()

    if provider == "librespeed":
        cmd = ["librespeed-cli", "--json"]
        servers = os.environ.get("LIBRESPEED_SERVER", "").replace(",", " ").split()
        for server in servers:
            cmd.extend(["--server", server])
        proc = _run(cmd, timeout)
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise SpeedtestError(
                f"could not parse librespeed output: {exc}"
            ) from exc
        return parse_librespeed(payload)

    if provider == "ookla":
        proc = _run(
            [
                "speedtest",
                "--format=json",
                "--accept-license",
                "--accept-gdpr",
                "--progress=no",
            ],
            timeout,
        )
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise SpeedtestError(f"could not parse ookla output: {exc}") from exc
        return parse_ookla(payload)

    if provider == "speedtest-cli":
        proc = _run(["speedtest-cli", "--json"], timeout)
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise SpeedtestError(
                f"could not parse speedtest-cli output: {exc}"
            ) from exc
        return parse_speedtest_cli(payload)

    raise SpeedtestError(
        "no speed test provider found; install `librespeed-cli`, the Ookla "
        "`speedtest` CLI, or `speedtest-cli`, or set "
        "SPEEDTEST_PROVIDER=librespeed|ookla|speedtest-cli"
    )
