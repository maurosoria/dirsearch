import os
import sys
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from lib.connection.native import NativeHTTPBackend, NativeRequester
from lib.connection.requester import AsyncRequester, Requester
from lib.core.exceptions import RequestException
from lib.core.filter_config import FilterConfig
from lib.core.native_runtime import NATIVE_EXTENSION_VERSION
from lib.core.request_config import RequestConfig
from tests.connection.proxy_server import ProxyTestStack


class TestNativeVerificationCapability(TestCase):
    def test_verify_tls_is_rejected_before_using_an_older_extension(self):
        legacy_extension = SimpleNamespace(__version__=NATIVE_EXTENSION_VERSION)
        with (
            patch.dict(sys.modules, {"dirsearch_native": legacy_extension}),
            self.assertRaisesRegex(RequestException, "--verify-tls.*dirsearch-build-native"),
        ):
            NativeHTTPBackend(RequestConfig(verify_tls=True), filter_config=FilterConfig())


class TestTLSVerification(IsolatedAsyncioTestCase):
    async def assert_tls_policy(self, engine, stack):
        for route, target, proxy in (
            ("direct", stack.https_target, None),
            ("replay", stack.https_target, stack.http_proxy.url),
            ("https proxy", stack.http_target, stack.https_proxy.url),
        ):
            with self.subTest(engine=engine, route=route):
                for verify_tls in (False, True):
                    target.clear_events()
                    config = RequestConfig(
                        verify_tls=verify_tls, timeout=2, max_retries=0,
                        proxies=(proxy,) if route == "https proxy" else (),
                    )
                    if engine == "native":
                        requester = NativeRequester(config, filter_config=FilterConfig())
                    else:
                        requester = AsyncRequester(config) if engine == "async" else Requester(config)
                    requester.set_url(target.url)

                    async def fetch():
                        if engine == "async":
                            if route == "replay":
                                return await requester.replay_request("check", proxy)
                            return await requester.request("check")
                        return requester.request("check", proxy=proxy if route == "replay" else None)

                    try:
                        if verify_tls:
                            with self.assertRaises(RequestException):
                                await fetch()
                            self.assertEqual(target.events, [])
                        else:
                            self.assertEqual((await fetch()).status, 200)
                            self.assertEqual(target.events, [("GET", "/check")])
                    finally:
                        if engine == "async":
                            await requester.close()
                        else:
                            requester.close()

    async def test_threaded_and_async_verify_target_and_proxy_certificates(self):
        with patch.dict(os.environ, {"NO_PROXY": "*", "no_proxy": "*"}), ProxyTestStack() as stack:
            for engine in ("threaded", "async"):
                await self.assert_tls_policy(engine, stack)

    async def test_native_verifies_target_and_proxy_certificates(self):
        try:
            import dirsearch_native
        except ImportError:
            self.skipTest("native extension is not installed")
        if not getattr(dirsearch_native, "TLS_SERVER_VERIFICATION", False):
            self.skipTest("native extension has not been rebuilt with TLS verification")
        with patch.dict(os.environ, {"NO_PROXY": "*", "no_proxy": "*"}), ProxyTestStack() as stack:
            await self.assert_tls_policy("native", stack)
