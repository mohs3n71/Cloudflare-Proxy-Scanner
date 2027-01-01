import unittest
from unittest.mock import patch
from io import BytesIO

from proxy_tester.mihomo import configuration, subscription


class MihomoTests(unittest.TestCase):
    def test_subscription_only_imports_nodes(self):
        raw = b"mixed-port: 80\nproxies: [{name: One, type: socks5, server: localhost, port: 8081}]"
        with patch("urllib.request.urlopen", return_value=BytesIO(raw)):
            nodes = subscription("https://example.org/sub")
        config = configuration(nodes, "One", 7890)
        self.assertEqual(config["mixed-port"], 7890)
        self.assertEqual(config["rules"], ["MATCH,One"])
        self.assertNotIn("dialer-proxy", config["proxies"][0])

    def test_auto_chain_only_tests_exits(self):
        nodes = {name: {"name": name} for name in ("A", "B")}
        config = configuration(nodes, None, 7890, 1080)
        group, = config["proxy-groups"]
        self.assertEqual(group["type"], "url-test")
        self.assertEqual(group["proxies"], ["A", "B"])
        first, second, entry = config["proxies"]
        self.assertEqual(entry["port"], 1080)
        for node in (first, second):
            self.assertEqual(node["dialer-proxy"], entry["name"])
        self.assertNotIn("dialer-proxy", nodes["A"])

    def test_restore_subscription(self):
        import tempfile
        from pathlib import Path
        from proxy_tester.mihomo import Mihomo, load_preferences
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mihomo.json"
            path.write_text("invalid")
            self.assertEqual(load_preferences(path), {})
            with patch("proxy_tester.mihomo.PREFERENCES", path):
                runner = Mihomo.__new__(Mihomo)
                runner.url = MagicMock()
                runner.interval = MagicMock()
                runner.auto = MagicMock()
                runner.choice = MagicMock()
                runner.chain_enabled = MagicMock()
                runner.chain_enabled.get.return_value = False
                runner.exit = MagicMock()
                runner.update = MagicMock()
                runner.url.get.return_value = "https://example.org/sub"
                runner.interval.get.return_value = "23"
                runner.choice.get.return_value = "B"
                runner.auto.get.return_value = True
                runner.exit.get.return_value = "Lowest ping"
                runner.save()
                runner.restore()
                runner.url.set.assert_called_once_with("https://example.org/sub")
                runner.interval.set.assert_called_once_with("23")
                runner.choice.set.assert_called_once_with("B")
                runner.auto.set.assert_called_once_with(True)
                runner.exit.set.assert_called_once_with("Lowest ping")
                runner.chain_enabled.set.assert_called_once_with(False)
                runner.update.assert_called_once()

    def test_shadowsocks_list_preserves_duplicate_labels(self):
        import base64
        token = base64.urlsafe_b64encode(b"aes-128-gcm:test:pass").decode().rstrip("=")
        body = "".join(f"ss://{token}@example.org:{port}#New%20York\n" for port in (443, 8443))
        with patch("urllib.request.urlopen", return_value=BytesIO(body.encode())):
            nodes = subscription("https://example.org/list")
        self.assertEqual(list(nodes), ["New York", "New York (2)"])
        self.assertEqual(nodes["New York (2)"]["port"], 8443)
        self.assertEqual(nodes["New York"]["password"], "test:pass")

class TunChainTests(unittest.TestCase):
    def test_tun_chain_routes_data_and_dns(self):
        import ipaddress
        from unittest.mock import MagicMock
        from proxy_tester.mihomo import Mihomo

        runner = Mihomo.__new__(Mihomo)
        runner.nodes = {"One": {"name": "One", "type": "ss"}}
        runner.launch_core = MagicMock()
        for selection, target in [("One", "One"), (None, "ScannerFastest")]:
            runner.start("Chain", selection, 7890, 1080, "127.0.0.1",
                         ipaddress.ip_address("192.0.2.1"))
            config = runner.launch_core.call_args.args[-1]
            self.assertEqual(config["rules"], ["MATCH," + target])
            self.assertEqual(config["dns"]["nameserver"], ["1.1.1.1#" + target])
            self.assertEqual(config["proxies"][0]["dialer-proxy"], "ScannerEntry")
            self.assertEqual(config["proxies"][-1]["port"], 1080)
            self.assertEqual(config["tun"]["route-exclude-address"], ["192.0.2.1/32"])
