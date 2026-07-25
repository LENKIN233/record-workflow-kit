import io
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.request import ProxyHandler, Request


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from harnesslib import capture, core


class CaptureSecurityTests(unittest.TestCase):
    def test_public_nonstandard_port_is_rejected_before_dns(self):
        with mock.patch("harnesslib.capture.socket.getaddrinfo") as resolver:
            with self.assertRaisesRegex(
                core.HarnessError,
                "只允许 80 或 443",
            ):
                capture.ensure_safe_network_target(
                    "https://example.com:8443/source"
                )
        resolver.assert_not_called()

    def test_private_allowlist_keeps_ephemeral_port_exception(self):
        with mock.patch("harnesslib.capture.socket.getaddrinfo") as resolver:
            capture.ensure_safe_network_target(
                "http://127.0.0.1:49152/source",
                private_host_allowlist={"127.0.0.1"},
            )
        resolver.assert_not_called()

    def test_redirect_rejects_official_domain_escape_before_dns(self):
        handler = capture.SafeRedirectHandler(
            {"records.example.org"},
            allowed_host_suffixes={"example.org"},
            initial_url="https://records.example.org/start",
        )
        with mock.patch("harnesslib.capture.socket.getaddrinfo") as resolver:
            with self.assertRaisesRegex(
                core.HarnessError,
                "跳出允许域名范围",
            ):
                handler.redirect_request(
                    Request("https://records.example.org/start"),
                    None,
                    302,
                    "Found",
                    {},
                    "https://example.com/landing",
                )
        resolver.assert_not_called()
        self.assertEqual(
            handler.redirect_chain,
            ["https://records.example.org/start"],
        )

    def test_redirect_limit_is_explicit_and_chain_is_ordered(self):
        initial = "https://records.example.org/start"
        handler = capture.SafeRedirectHandler(
            {"records.example.org"},
            allowed_host_suffixes={"example.org"},
            initial_url=initial,
            max_redirects=2,
        )
        first = "https://records.example.org/step-one"
        second = "https://records.example.org/step-two"
        handler.redirect_request(
            Request(initial),
            None,
            302,
            "Found",
            {},
            first,
        )
        handler.redirect_request(
            Request(first),
            None,
            302,
            "Found",
            {},
            second,
        )
        with self.assertRaisesRegex(core.HarnessError, "超过上限 2"):
            handler.redirect_request(
                Request(second),
                None,
                302,
                "Found",
                {},
                "https://records.example.org/too-far",
            )
        self.assertEqual(handler.redirect_chain, [initial, first, second])

    def test_repeated_redirect_is_counted_and_preserved(self):
        initial = "https://records.example.org/start"
        handler = capture.SafeRedirectHandler(
            {"records.example.org"},
            initial_url=initial,
            max_redirects=1,
        )
        handler.redirect_request(
            Request(initial),
            None,
            302,
            "Found",
            {},
            initial,
        )
        self.assertEqual(handler.redirect_chain, [initial, initial])
        with self.assertRaisesRegex(core.HarnessError, "超过上限 1"):
            handler.redirect_request(
                Request(initial),
                None,
                302,
                "Found",
                {},
                initial,
            )

    def test_no_redirect_chain_contains_original_once(self):
        initial = "https://records.example.org/start"
        handler = capture.SafeRedirectHandler(
            {"records.example.org"},
            initial_url=initial,
        )
        handler.record_final_url(initial)
        self.assertEqual(handler.redirect_chain, [initial])

    def test_fetch_disables_implicit_proxy_and_returns_redirect_chain(self):
        initial = "https://records.example.org/start"
        final = "https://records.example.org/final"
        captured_handlers = []

        class Response:
            headers = {
                "Content-Length": "4",
                "Content-Type": "text/plain",
            }

            def __init__(self):
                self.buffer = io.BytesIO(b"test")

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, size):
                return self.buffer.read(size)

            def geturl(self):
                return final

        opener = mock.Mock()
        opener.open.return_value = Response()

        def build_opener(*handlers):
            captured_handlers.extend(handlers)
            return opener

        with mock.patch(
            "harnesslib.capture.build_opener",
            side_effect=build_opener,
        ):
            result = capture.fetch_url(
                initial,
                max_bytes=10,
                private_host_allowlist={"records.example.org"},
                allowed_redirect_host_suffixes={"example.org"},
            )

        self.assertIsInstance(captured_handlers[0], ProxyHandler)
        self.assertEqual(captured_handlers[0].proxies, {})
        self.assertEqual(result["final_url"], final)
        self.assertEqual(result["redirect_chain"], [initial, final])


if __name__ == "__main__":
    unittest.main()
