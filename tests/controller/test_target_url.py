from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import asyncio
import os
import socket
import threading
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import Mock, patch

from lib.connection.native import NativeHTTPBackend
from lib.connection.requester import AsyncRequester, Requester
from lib.core.run_config import RunConfig
from lib.controller.run_resources import RunResources
from lib.controller.controller import Controller
from lib.core.target_progress import TargetProgress
from lib.core.scan_run_state import ScanRunState
from lib.core.filter_config import FilterConfig
from lib.core.request_config import RequestConfig
from lib.core.target_config import TargetConfig
from lib.core.option_defaults import default_options
from lib.core.exceptions import InvalidURLException, RequestException


PROXY_ENVIRONMENT = {
    name: ""
    for name in (
        "ALL_PROXY",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "all_proxy",
        "http_proxy",
        "https_proxy",
    )
}
IPV6_LOOPBACK_FORMS = ("::1", "0:0:0:0:0:0:0:1")


class IPv6HTTPServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True


class IPv6RequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.targets.append(self.path)
        body = b"ipv6 ok"
        self.send_response(200)
        self.send_header("content-type", "text/plain")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


class LocalIPv6HTTPServer:
    def __enter__(self):
        self.server = IPv6HTTPServer(("::1", 0), IPv6RequestHandler)
        self.server.targets = []
        self.thread = threading.Thread(
            target=lambda: self.server.serve_forever(poll_interval=0.01),
            daemon=True,
        )
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def url_for(self, hostname):
        port = self.server.server_address[1]
        return f"http://[{hostname}]:{port}/"

    @property
    def targets(self):
        return self.server.targets


class TestControllerTargetURL(TestCase):
    def setUp(self):
        self.options = default_options()
        self.options.update(
            {
                "request_backend": "python",
                "scheme": None,
                "ip": None,
                "proxies": [],
                "tor": False,
            }
        )
        self.controller = object.__new__(Controller)
        self.controller._options = self.options
        self.controller.resources = RunResources(interface=Mock(), logger=Mock())
        self.controller.config = RunConfig(target=TargetConfig.from_options(self.options))
        self.controller.run_state = ScanRunState()
        self.controller.target_progress = TargetProgress()
        self.controller.resources.requester = Mock()

    def test_ipv6_target_authority_keeps_literal_brackets(self):
        cases = (
            ("http://[::]/", "http://[::]/"),
            ("http://[::1]/", "http://[::1]/"),
            (
                "http://[0:0:0:0:0:0:0:1]/",
                "http://[0:0:0:0:0:0:0:1]/",
            ),
            (
                "http://[2001:0db8:0000:0000:0000:ff00:0042:8329]/",
                "http://[2001:0db8:0000:0000:0000:ff00:0042:8329]/",
            ),
            (
                "http://[2001:db8::ff00:42:8329]/",
                "http://[2001:db8::ff00:42:8329]/",
            ),
            ("http://[2001:db8::]/", "http://[2001:db8::]/"),
            ("http://[2001:DB8::ABCD]/", "http://[2001:db8::abcd]/"),
            (
                "http://[::ffff:192.0.2.128]/",
                "http://[::ffff:192.0.2.128]/",
            ),
            (
                "http://[64:ff9b::192.0.2.33]/",
                "http://[64:ff9b::192.0.2.33]/",
            ),
            (
                "https://[2001:db8::1]:443/private",
                "https://[2001:db8::1]/",
            ),
            (
                "http://[2001:db8::2]:8080/api",
                "http://[2001:db8::2]:8080/",
            ),
            (
                "http://[fe80::1%25eth0]:8000/",
                "http://[fe80::1%25eth0]:8000/",
            ),
        )

        for target, expected_url in cases:
            with self.subTest(target=target):
                self.controller.resources.requester.reset_mock()

                self.controller.set_target(target)

                self.assertEqual(self.controller.target_progress.url, expected_url)
                self.controller.resources.requester.set_url.assert_called_once_with(
                    expected_url
                )

    def test_scheme_option_keeps_ipv6_literal_brackets(self):
        self.options["scheme"] = "https"
        self.controller.config = replace(self.controller.config, target=TargetConfig.from_options(self.options))

        self.controller.set_target("[2001:db8::1]:8443/private")

        self.assertEqual(self.controller.target_progress.url, "https://[2001:db8::1]:8443/")
        self.controller.resources.requester.set_url.assert_called_once_with(
            "https://[2001:db8::1]:8443/"
        )

    def test_invalid_ports_raise_invalid_url_exception(self):
        targets = (
            "http://example.test:not-a-port/",
            "http://example.test:-1/",
            "http://example.test:65536/",
            "http://example.test:０/",
            "http://example.test:１２/",
            "http://example.test:1０/",
            "http://[::1]:not-a-port/",
            "http://[::1]:０/",
        )

        for request_backend in ("python", "native"):
            self.options["request_backend"] = request_backend
            for target in targets:
                with self.subTest(
                    request_backend=request_backend,
                    target=target,
                ):
                    with self.assertRaisesRegex(
                        InvalidURLException,
                        "Invalid port in target URL",
                    ):
                        self.controller.set_target(target)

    def test_zero_port_raises_invalid_url_exception(self):
        targets = (
            "http://example.test:0/",
            "http://example.test:000/",
            "http://[::1]:0/",
        )

        for request_backend in ("python", "native"):
            self.options["request_backend"] = request_backend
            for target in targets:
                with self.subTest(
                    request_backend=request_backend,
                    target=target,
                ):
                    with self.assertRaisesRegex(
                        InvalidURLException,
                        "Invalid port number: 0",
                    ):
                        self.controller.set_target(target)

    def test_invalid_port_does_not_discard_later_targets(self):
        stack_cases = (
            ("threaded", False, "python"),
            ("async", True, "python"),
            ("native", False, "native"),
        )

        for stack, async_mode, request_backend in stack_cases:
            with self.subTest(stack=stack):
                controller = object.__new__(Controller)
                controller._options = self.options
                controller.resources = RunResources(interface=Mock(), logger=Mock())
                controller.config = RunConfig()
                controller.run_state = ScanRunState()
                controller.target_progress = TargetProgress()
                controller.start_time = 0
                controller.run_state.passed_urls = set()
                controller.target_progress.directories = []
                controller.run_state.jobs_processed = 0
                controller.run_state.errors = 0
                controller.run_state.consecutive_errors = 0
                controller.run_state.old_session = False
                controller.dictionary = Mock()
                controller.output_history = []
                controller.resources.reporter = Mock()
                controller.crawl_target = Mock()
                controller.start = Mock()
                requester = Mock()

                run_options = {
                    "urls": [
                        "http://bad.example:not-a-port/",
                        "https://good.example/",
                    ],
                    "request_backend": request_backend,
                    "async_mode": async_mode,
                    "subdirs": [""],
                    "session_file": None,
                }

                with (
                    patch.dict(self.options, run_options),
                    patch.dict("sys.modules", {"dirsearch_native": None}),
                    patch(
                        "lib.connection.requester.Requester",
                        return_value=requester,
                    ),
                    patch(
                        "lib.connection.requester.AsyncRequester",
                        return_value=requester,
                    ),
                    patch("lib.core.fuzzer.Fuzzer", return_value=Mock()),
                    patch("lib.core.fuzzer.AsyncFuzzer", return_value=Mock()),
                    patch("lib.core.fuzzer.NativeFuzzer", return_value=Mock()),
                    patch.object(controller.resources, "interface") as interface,
                ):
                    try:
                        controller._prepare_config(self.options)
                        controller._run_targets()
                    finally:
                        if isinstance(controller.resources.loop, asyncio.AbstractEventLoop):
                            controller.resources.loop.close()

                target_start_time = controller.start.call_args.args[0]
                self.assertIsInstance(target_start_time, float)
                controller.crawl_target.assert_called_once_with(target_start_time)
                controller.start.assert_called_once_with(target_start_time)
                controller.resources.reporter.prepare.assert_called_once_with(
                    "https://good.example/"
                )
                interface.error.assert_called_once()
                self.assertIn(
                    "Invalid port in target URL",
                    interface.error.call_args.args[0],
                )

    def test_threaded_requester_reaches_ipv6_literal(self):
        with patch.dict(os.environ, PROXY_ENVIRONMENT):
            with LocalIPv6HTTPServer() as server:
                requester = Requester(RequestConfig.from_options(self.options))
                self.controller.resources.requester = requester
                try:
                    for hostname in IPV6_LOOPBACK_FORMS:
                        with self.subTest(hostname=hostname):
                            self.controller.set_target(server.url_for(hostname))
                            response = requester.request("ipv6-check")
                            self.assertEqual(response.status, 200)
                finally:
                    requester.close()

        self.assertEqual(server.targets, ["/ipv6-check", "/ipv6-check"])

    def test_native_requester_reaches_ipv6_literal(self):
        self.options["request_backend"] = "native"
        try:
            backend = NativeHTTPBackend(
                RequestConfig.from_options(self.options),
                filter_config=FilterConfig.from_options(self.options),
            )
        except RequestException as error:
            self.skipTest(str(error))

        with patch.dict(os.environ, PROXY_ENVIRONMENT):
            with LocalIPv6HTTPServer() as server:
                requester = Requester(RequestConfig.from_options(self.options))
                self.controller.resources.requester = requester
                try:
                    for hostname in IPV6_LOOPBACK_FORMS:
                        with self.subTest(hostname=hostname):
                            self.controller.set_target(server.url_for(hostname))
                            results = list(backend.scan(requester._url, ["ipv6-check"]))
                            self.assertIsNone(results[0][2])
                            self.assertEqual(results[0][1].status, 200)
                finally:
                    requester.close()

        self.assertEqual(server.targets, ["/ipv6-check", "/ipv6-check"])


class TestAsyncControllerTargetURL(IsolatedAsyncioTestCase):
    def setUp(self):
        self.options = default_options()
        self.options.update(
            {
                "request_backend": "python",
                "scheme": None,
                "ip": None,
                "proxies": [],
                "tor": False,
            }
        )
        self.controller = object.__new__(Controller)
        self.controller._options = self.options
        self.controller.resources = RunResources(interface=Mock(), logger=Mock())
        self.controller.config = RunConfig(target=TargetConfig.from_options(self.options))
        self.controller.run_state = ScanRunState()
        self.controller.target_progress = TargetProgress()

    async def test_async_requester_reaches_ipv6_literal(self):
        with patch.dict(os.environ, PROXY_ENVIRONMENT):
            with LocalIPv6HTTPServer() as server:
                requester = AsyncRequester(RequestConfig.from_options(self.options))
                self.controller.resources.requester = requester
                try:
                    for hostname in IPV6_LOOPBACK_FORMS:
                        with self.subTest(hostname=hostname):
                            self.controller.set_target(server.url_for(hostname))
                            response = await requester.request("ipv6-check")
                            self.assertEqual(response.status, 200)
                finally:
                    await requester.close()

        self.assertEqual(server.targets, ["/ipv6-check", "/ipv6-check"])
