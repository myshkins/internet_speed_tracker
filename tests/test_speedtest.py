import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from speedtracker import speedtest


class ParseTest(unittest.TestCase):
    def test_parse_librespeed(self):
        payload = {
            "download": 912.5,  # Mbps, as reported by --json
            "upload": 94.25,
            "ping": 12.345,
            "jitter": 1.234,
            "server": {"name": "Libre Server", "url": "https://example.test/"},
        }
        result = speedtest.parse_librespeed(payload)
        self.assertEqual(result.download_mbps, 912.5)
        self.assertEqual(result.upload_mbps, 94.25)
        self.assertEqual(result.latency_ms, 12.345)
        self.assertEqual(result.jitter_ms, 1.234)
        self.assertEqual(result.server, "Libre Server")
        self.assertEqual(result.provider, "librespeed")

    def test_parse_librespeed_falls_back_to_server_url(self):
        result = speedtest.parse_librespeed(
            {"download": 1.0, "upload": 1.0, "server": {"url": "https://x.test"}}
        )
        self.assertEqual(result.server, "https://x.test")

    def test_parse_librespeed_accepts_single_element_list(self):
        payload = [
            {
                "download": 234.56,
                "upload": 45.67,
                "ping": 12.34,
                "jitter": 1.56,
                "server": {"name": "Array Server", "url": "https://a.test/"},
            }
        ]
        result = speedtest.parse_librespeed(payload)
        self.assertEqual(result.download_mbps, 234.56)
        self.assertEqual(result.upload_mbps, 45.67)
        self.assertEqual(result.latency_ms, 12.34)
        self.assertEqual(result.jitter_ms, 1.56)
        self.assertEqual(result.server, "Array Server")

    def test_parse_librespeed_list_picks_fastest_download(self):
        payload = [
            {"download": 10.0, "upload": 5.0, "server": {"name": "Slow"}},
            {"download": 300.0, "upload": 20.0, "server": {"name": "Fast"}},
        ]
        result = speedtest.parse_librespeed(payload)
        self.assertEqual(result.download_mbps, 300.0)
        self.assertEqual(result.server, "Fast")

    def test_parse_librespeed_empty_list_raises(self):
        with self.assertRaises(speedtest.SpeedtestError):
            speedtest.parse_librespeed([])

    def test_parse_ookla(self):
        payload = {
            "download": {"bandwidth": 12_500_000},  # bytes/s -> 100 Mbps
            "upload": {"bandwidth": 2_500_000},  # bytes/s -> 20 Mbps
            "ping": {"latency": 12.5, "jitter": 1.2},
            "server": {"name": "Test Server", "location": "Testville"},
        }
        result = speedtest.parse_ookla(payload)
        self.assertEqual(result.download_mbps, 100.0)
        self.assertEqual(result.upload_mbps, 20.0)
        self.assertEqual(result.latency_ms, 12.5)
        self.assertEqual(result.jitter_ms, 1.2)
        self.assertEqual(result.server, "Test Server (Testville)")
        self.assertEqual(result.provider, "ookla")

    def test_parse_speedtest_cli(self):
        payload = {
            "download": 100_000_000,  # bits/s -> 100 Mbps
            "upload": 50_000_000,
            "ping": 9.0,
            "server": {"name": "Other Server", "country": "Elsewhere"},
        }
        result = speedtest.parse_speedtest_cli(payload)
        self.assertEqual(result.download_mbps, 100.0)
        self.assertEqual(result.upload_mbps, 50.0)
        self.assertEqual(result.latency_ms, 9.0)
        self.assertIsNone(result.jitter_ms)
        self.assertEqual(result.server, "Other Server (Elsewhere)")
        self.assertEqual(result.provider, "speedtest-cli")

    def test_missing_fields_default_to_zero(self):
        result = speedtest.parse_ookla({})
        self.assertEqual(result.download_mbps, 0.0)
        self.assertEqual(result.upload_mbps, 0.0)
        self.assertIsNone(result.latency_ms)
        self.assertIsNone(result.server)

    def test_provider_can_be_forced(self):
        import os
        from unittest import mock

        for provider in ("librespeed", "ookla", "speedtest-cli"):
            with mock.patch.dict(os.environ, {"SPEEDTEST_PROVIDER": provider}):
                self.assertEqual(speedtest.detect_provider(), provider)

    def test_auto_prefers_librespeed(self):
        from unittest import mock

        with mock.patch.dict("os.environ", {"SPEEDTEST_PROVIDER": "auto"}):
            with mock.patch(
                "shutil.which",
                side_effect=lambda name: f"/usr/bin/{name}",
            ):
                self.assertEqual(speedtest.detect_provider(), "librespeed")


if __name__ == "__main__":
    unittest.main()
