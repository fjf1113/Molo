#!/usr/bin/env python3
"""Unit tests for dynamic RFC1918 LAN endpoint resolution in molo_server.py."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


def _import_server():
    server_dir = os.path.dirname(os.path.abspath(__file__))
    if server_dir not in sys.path:
        sys.path.insert(0, server_dir)
    tmp_home = tempfile.mkdtemp(prefix="molo-lan-ep-test-")
    os.environ["MOLO_HOME"] = tmp_home
    os.environ["MOLO_DATA"] = os.path.join(tmp_home, "data")
    import molo_server  # noqa: E402
    return molo_server


SRV = _import_server()


class TestLanEndpoints(unittest.TestCase):
    def test_is_rfc1918_ipv4_accepts_private_and_rejects_special(self):
        for ok_ip in ("192.168.1.23", "10.0.0.5", "172.16.0.1", "172.31.255.254"):
            self.assertTrue(SRV._is_rfc1918_ipv4(ok_ip), ok_ip)
        for bad_ip in (
            "",
            "127.0.0.1",
            "169.254.12.34",
            "100.78.193.79",   # Tailscale CGNAT
            "198.18.0.1",      # Clash/Surge TUN benchmark
            "172.15.0.1",
            "172.32.0.1",
            "8.8.8.8",
            "MacBook-Air.local",
            "::1",
        ):
            self.assertFalse(SRV._is_rfc1918_ipv4(bad_ip), bad_ip)

    def test_replaces_stale_home_lan_and_preserves_order(self):
        cfg = {
            "endpoints": [
                {"url": "http://192.168.1.20:4450", "name": "Home LAN", "kind": "lan"},
                {"url": "http://MacBook-Air.local:4450", "name": "Home mDNS", "kind": "lan"},
                {"url": "http://100.78.193.79:4450", "name": "Tailscale", "kind": "wan"},
            ]
        }
        res = SRV.build_resolved_endpoints(cfg, "192.168.1.23", port=4450)
        self.assertEqual(
            res,
            [
                {"url": "http://192.168.1.23:4450", "name": "Home LAN", "kind": "lan"},
                {"url": "http://MacBook-Air.local:4450", "name": "Home mDNS", "kind": "lan"},
                {"url": "http://100.78.193.79:4450", "name": "Tailscale", "kind": "wan"},
            ],
        )

    def test_prepends_when_no_home_lan_configured(self):
        cfg = {
            "endpoints": [
                {"url": "http://MacBook-Air.local:4450", "name": "Home mDNS", "kind": "lan"},
                {"url": "http://100.78.193.79:4450", "name": "Tailscale", "kind": "wan"},
            ]
        }
        res = SRV.build_resolved_endpoints(cfg, "192.168.1.23", port=4450)
        self.assertEqual(res[0], {"url": "http://192.168.1.23:4450", "name": "Home LAN", "kind": "lan"})
        self.assertEqual(len(res), 3)

    def test_deduplicates_matching_live_ip_and_keeps_custom_lan_entries(self):
        cfg = {
            "endpoints": [
                {"url": "http://10.1.2.3:4450", "name": "Office LAN", "kind": "lan"},
                {"url": "http://192.168.1.23:4450/", "name": "Home LAN", "kind": "lan"},
                {"url": "http://MacBook-Air.local:4450", "name": "Home mDNS", "kind": "lan"},
            ]
        }
        res = SRV.build_resolved_endpoints(cfg, "192.168.1.23", port=4450)
        self.assertEqual(
            res,
            [
                {"url": "http://192.168.1.23:4450", "name": "Home LAN", "kind": "lan"},
                {"url": "http://10.1.2.3:4450", "name": "Office LAN", "kind": "lan"},
                {"url": "http://MacBook-Air.local:4450", "name": "Home mDNS", "kind": "lan"},
            ],
        )

    def test_preserves_same_name_different_port_https_and_custom_path(self):
        cfg = {
            "endpoints": [
                {"url": "http://192.168.1.20:5555", "name": "Home LAN", "kind": "lan"},
                {"url": "https://192.168.1.20:4450", "name": "Home LAN", "kind": "lan"},
                {"url": "http://192.168.1.20:4450/molo", "name": "Home LAN", "kind": "lan"},
            ]
        }
        res = SRV.build_resolved_endpoints(cfg, "192.168.1.23", port=4450)
        self.assertEqual(res[0], {"url": "http://192.168.1.23:4450", "name": "Home LAN", "kind": "lan"})
        self.assertEqual(res[1:], cfg["endpoints"])

    def test_malformed_urls_do_not_crash_and_are_preserved(self):
        cfg = {
            "endpoints": [
                {"url": "http://192.168.1.20:abc", "name": "Home LAN", "kind": "lan"},
                {"url": "http://192.168.1.20:99999", "name": "Home LAN", "kind": "lan"},
                {"url": "http://[::1", "name": "Broken IPv6", "kind": "lan"},
                {"url": "http://MacBook-Air.local:4450", "name": "Home mDNS", "kind": "lan"},
            ]
        }
        res = SRV.build_resolved_endpoints(cfg, "192.168.1.23", port=4450)
        self.assertEqual(res[0], {"url": "http://192.168.1.23:4450", "name": "Home LAN", "kind": "lan"})
        self.assertEqual(res[1:], cfg["endpoints"])

    def test_rejects_non_rfc1918_live_ip_and_offline_none(self):
        cfg = {
            "endpoints": [
                {"url": "http://192.168.1.23:4450", "name": "Home LAN", "kind": "lan"},
                {"url": "http://100.78.193.79:4450", "name": "Tailscale", "kind": "wan"},
            ]
        }
        self.assertEqual(SRV.build_resolved_endpoints(cfg, None, port=4450), cfg["endpoints"])
        self.assertEqual(SRV.build_resolved_endpoints(cfg, "100.78.193.79", port=4450), cfg["endpoints"])
        self.assertEqual(SRV.build_resolved_endpoints(cfg, "198.18.0.1", port=4450), cfg["endpoints"])

    def test_opt_out_by_config_and_env(self):
        cfg = {
            "auto_lan_endpoint": False,
            "endpoints": [{"url": "http://MacBook-Air.local:4450", "name": "Home mDNS"}],
        }
        self.assertEqual(SRV.build_resolved_endpoints(cfg, "192.168.1.23", port=4450), cfg["endpoints"])

        cfg2 = {"endpoints": [{"url": "http://MacBook-Air.local:4450", "name": "Home mDNS"}]}
        with mock.patch.dict(os.environ, {"MOLO_AUTO_LAN_ENDPOINT": "0"}):
            self.assertEqual(SRV.build_resolved_endpoints(cfg2, "192.168.1.23", port=4450), cfg2["endpoints"])

    def test_concurrent_cold_cache_probes_only_once(self):
        calls = 0

        def slow_detect():
            nonlocal calls
            calls += 1
            time.sleep(0.03)
            return "192.168.1.23"

        SRV._LAN_IP_CACHE = (0.0, None)
        with mock.patch.object(SRV, "detect_lan_ip", side_effect=slow_detect):
            async def run_all():
                return await asyncio.gather(*(SRV._get_cached_lan_ip() for _ in range(12)))

            results = asyncio.run(run_all())
        self.assertEqual(calls, 1)
        self.assertEqual(results, ["192.168.1.23"] * 12)

    def test_detect_lan_ip_skips_special_en0_and_picks_en1_with_minimal_path(self):
        def fake_run(cmd, capture_output=True, text=True, timeout=2):
            self.assertEqual(cmd[0], "/usr/sbin/ipconfig")
            nic = cmd[2]
            out = "169.254.10.20\n" if nic == "en0" else "192.168.1.44\n"
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

        with mock.patch.object(SRV.sys, "platform", "darwin"), \
             mock.patch.object(SRV.os.path, "exists", side_effect=lambda p: p == "/usr/sbin/ipconfig"), \
             mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}), \
             mock.patch("subprocess.run", side_effect=fake_run):
            self.assertEqual(SRV.detect_lan_ip(), "192.168.1.44")

    def test_cli_pair_without_lan_ip_exits_and_does_not_write_loopback(self):
        with mock.patch.dict(os.environ, {"MOLO_PUBLIC_URL": "", "YUYIN_PUBLIC_URL": ""}), \
             mock.patch.object(SRV, "detect_lan_ip", return_value=None), \
             mock.patch.object(SRV, "save_config") as mock_save:
            with self.assertRaises(SystemExit) as cm:
                SRV.cli(["pair"])
            self.assertIn("No RFC1918 LAN IP detected", str(cm.exception))
            mock_save.assert_not_called()

    def test_scene_aux_from_conn_slices_audio_and_charging_and_ignores_speaker(self):
        t0 = 1_700_000_000_000
        runs = [
            {"a": t0, "b": t0 + 10 * 60_000, "s": {"type": "speaker", "out": "", "power": "unplugged"}},
            {"a": t0 + 10 * 60_000, "b": t0 + 40 * 60_000, "s": {"type": "bluetooth", "out": "AirPods Pro", "power": "charging"}},
            {"a": t0 + 40 * 60_000, "b": t0 + 40 * 60_000 + 30_000, "s": {"type": "car", "out": "CarPlay", "power": "unplugged"}},
        ]
        # Overlap with [t0 + 15m, t0 + 45m): AirPods 25m + charging 25m; CarPlay only 30s (< 1m) ignored
        aux = SRV._scene_aux_from_conn(runs, t0 + 15 * 60_000, t0 + 45 * 60_000)
        self.assertEqual(aux, {"audio": {"AirPods Pro": 25}, "charging_min": 25})
        # Pure speaker/unplugged slice returns None
        self.assertIsNone(SRV._scene_aux_from_conn(runs, t0, t0 + 10 * 60_000))
        # Non-string / blank audio output never raises TypeError
        bad_runs = [{"a": t0, "b": t0 + 5 * 60_000, "s": {"type": "bluetooth", "out": 12345, "power": "charging"}}]
        self.assertEqual(SRV._scene_aux_from_conn(bad_runs, t0, t0 + 5 * 60_000), {"charging_min": 5})

    def test_https_only_endpoints_do_not_downgrade_to_plaintext_http_by_default(self):
        cfg = {"endpoints": [{"url": "https://home.example.com", "name": "Internet", "kind": "wan"}]}
        self.assertEqual(SRV.build_resolved_endpoints(cfg, "192.168.1.23", port=4450), cfg["endpoints"])
        cfg_optin = {**cfg, "auto_lan_endpoint": True}
        self.assertEqual(SRV.build_resolved_endpoints(cfg_optin, "192.168.1.23", port=4450)[0]["url"], "http://192.168.1.23:4450")

    def test_opt_out_skips_lan_ip_probe(self):
        with mock.patch.object(SRV, "_get_cached_lan_ip") as mock_probe:
            res = asyncio.run(SRV.resolved_endpoints({"auto_lan_endpoint": False, "endpoints": [{"url": "https://a.invalid", "name": "WAN", "kind": "wan"}]}))
        mock_probe.assert_not_called()
        self.assertEqual(res, [{"url": "https://a.invalid", "name": "WAN", "kind": "wan"}])


if __name__ == "__main__":
    unittest.main()
