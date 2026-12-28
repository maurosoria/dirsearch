import io
import os
import tempfile
from contextlib import redirect_stderr
from ipaddress import IPv4Network, IPv6Network
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from lib.controller.controller import Controller
from lib.controller.run_resources import RunResources
from lib.controller.session import SessionStore
from lib.controller.session_snapshot import RunCheckpoint, SessionSnapshot
from lib.controller.session_options import SessionOptions
from lib.core.task_checkpoint import DictionaryCheckpoint, TaskCheckpoint
from lib.core.option_defaults import default_options
from lib.core.options import parse_options
from lib.core.settings import COMMON_EXTENSIONS


class TestOptions(TestCase):
    def setUp(self):
        self.options = default_options()

    def test_cidr_parses_ipv4_and_brackets_ipv6_targets(self):
        for cidr, targets in (
            ("192.0.2.0/30", ["192.0.2.0", "192.0.2.1", "192.0.2.2", "192.0.2.3"]),
            ("2001:db8::/126", ["[2001:db8::]", "[2001:db8::1]", "[2001:db8::2]", "[2001:db8::3]"]),
        ):
            with self.subTest(cidr=cidr), patch("sys.argv", ["dirsearch.py", "--cidr", cidr, "-e", "php"]):
                self.assertEqual(parse_options()["urls"], targets)

    def test_cidr_rejects_oversized_ranges_before_iteration(self):
        for cidr, network_type in (("192.0.0.0/15", IPv4Network), ("2001:db8::/64", IPv6Network)):
            with self.subTest(cidr=cidr):
                output = io.StringIO()
                with (
                    patch("sys.argv", ["dirsearch.py", "--cidr", cidr]),
                    patch.object(network_type, "__iter__", side_effect=AssertionError("oversized range was expanded")),
                    redirect_stderr(output),
                    self.assertRaises(SystemExit) as raised,
                ):
                    parse_options()

                self.assertEqual(raised.exception.code, 1)
                self.assertIn("Invalid --cidr: range exceeds the limit of 65,536 addresses", output.getvalue())

    def test_cidr_reports_invalid_input_as_a_cli_error(self):
        output = io.StringIO()
        with (
            patch("sys.argv", ["dirsearch.py", "--cidr", "not-a-network"]),
            redirect_stderr(output),
            self.assertRaises(SystemExit) as raised,
        ):
            parse_options()

        self.assertEqual(raised.exception.code, 1)
        self.assertIn("Invalid --cidr:", output.getvalue())

    def test_client_certificate_and_key_must_be_used_together(self):
        with tempfile.NamedTemporaryFile() as identity_file:
            for flag in ("--cert-file", "--key-file"):
                with self.subTest(flag=flag):
                    output = io.StringIO()
                    args = [
                        "dirsearch.py",
                        "--wordlist-status",
                        "-e",
                        "php",
                        flag,
                        identity_file.name,
                    ]

                    with (
                        patch("sys.argv", args),
                        redirect_stderr(output),
                        self.assertRaises(SystemExit) as raised,
                    ):
                        parse_options()

                    self.assertEqual(raised.exception.code, 1)
                    self.assertIn(
                        "--cert-file and --key-file must be used together",
                        output.getvalue(),
                    )

    def test_random_agent_rejects_fixed_user_agent_from_session(self):
        session_store = Mock()
        session_store.load.return_value = SessionSnapshot(
            run=RunCheckpoint(0), task_checkpoint=TaskCheckpoint(DictionaryCheckpoint((), 0)),
            options=SessionOptions({
                "headers": {"User-Agent": "fixed-from-session"},
                "random_agents": True,
                "session_file": "session.json",
            }),
        )
        output = io.StringIO()

        self.options.clear()
        self.options["session_file"] = "session.json"
        with (
            patch(
                "lib.controller.controller.SessionStore",
                return_value=session_store,
            ),
            patch(
                "lib.controller.controller.validate_numeric_options",
                side_effect=AssertionError(
                    "session header validation ran too late"
                ),
            ),
            redirect_stderr(output),
            self.assertRaises(SystemExit) as raised,
        ):
            Controller._import(Controller(self.options), "session.json")

        self.assertEqual(raised.exception.code, 1)
        self.assertIn(
            "--random-agent cannot be combined with a fixed User-Agent",
            output.getvalue(),
        )

    def test_random_agent_rejects_fixed_user_agent_from_raw_request(self):
        with tempfile.TemporaryDirectory() as directory:
            raw_request_path = os.path.join(directory, "request.txt")
            wordlist_path = os.path.join(directory, "wordlist.txt")
            with open(raw_request_path, "wb") as raw_request:
                raw_request.write(
                    b"GET / HTTP/1.1\r\n"
                    b"Host: example.test\r\n"
                    b"User-Agent: fixed-from-raw\r\n"
                    b"\r\n"
                )
            with open(wordlist_path, "w", encoding="utf-8") as wordlist:
                wordlist.write("admin\n")

            args = [
                "dirsearch.py",
                "--raw",
                raw_request_path,
                "--wordlists",
                wordlist_path,
                "-e",
                "php",
                "--random-agent",
            ]
            output = io.StringIO()

            with patch("sys.argv", args):
                parsed_options = parse_options()
            self.options.clear()
            self.options.update(parsed_options)

            with (
                patch(
                    "lib.controller.controller.Dictionary",
                    side_effect=AssertionError(
                        "raw header validation ran too late"
                    ),
                ),
                redirect_stderr(output),
                self.assertRaises(SystemExit) as raised,
            ):
                Controller.setup(Controller(self.options))

        self.assertEqual(raised.exception.code, 1)
        self.assertIn(
            "--random-agent cannot be combined with a fixed User-Agent",
            output.getvalue(),
        )

    def test_random_agent_rejects_fixed_user_agent_cli_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            headers_path = os.path.join(directory, "headers.txt")
            with open(headers_path, "w", encoding="utf-8") as headers_file:
                headers_file.write("uSeR-aGeNt: fixed-from-file\n")

            cases = {
                "dedicated option": ["--user-agent", "fixed-from-option"],
                "header option": ["--header", "User-Agent: fixed-from-header"],
                "headers file": ["--headers-file", headers_path],
            }
            for source, extra_args in cases.items():
                with self.subTest(source=source):
                    args = [
                        "dirsearch.py",
                        "--wordlist-status",
                        "-e",
                        "php",
                        "--random-agent",
                        *extra_args,
                    ]
                    output = io.StringIO()

                    with (
                        patch("sys.argv", args),
                        redirect_stderr(output),
                        self.assertRaises(SystemExit) as raised,
                    ):
                        parse_options()

                    self.assertEqual(raised.exception.code, 1)
                    self.assertIn(
                        "--random-agent cannot be combined with a fixed User-Agent",
                        output.getvalue(),
                    )

    def test_random_agent_rejects_fixed_user_agent_from_config(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = os.path.join(directory, "config.ini")
            with open(config_path, "w", encoding="utf-8") as config_file:
                config_file.write(
                    "[request]\n"
                    "random-user-agents = True\n"
                    "user-agent = fixed-from-config\n"
                )
            args = [
                "dirsearch.py",
                "--wordlist-status",
                "-e",
                "php",
                "--config",
                config_path,
            ]
            output = io.StringIO()

            with (
                patch("sys.argv", args),
                redirect_stderr(output),
                self.assertRaises(SystemExit) as raised,
            ):
                parse_options()

        self.assertEqual(raised.exception.code, 1)
        self.assertIn(
            "--random-agent cannot be combined with a fixed User-Agent",
            output.getvalue(),
        )

    def test_sqlite_commit_batch_size_is_loaded_from_cli(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--sqlite-commit-batch-size",
            "50",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertEqual(parsed["sqlite_commit_batch_size"], 50)

    def test_sqlite_commit_batch_size_is_loaded_from_config(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = os.path.join(directory, "config.ini")
            with open(config_path, "w", encoding="utf-8") as config:
                config.write("[output]\nsqlite-commit-batch-size = 25\n")
            args = [
                "dirsearch.py",
                "--wordlist-status",
                "-e",
                "php",
                "--config",
                config_path,
            ]

            with patch("sys.argv", args):
                parsed = parse_options()

        self.assertEqual(parsed["sqlite_commit_batch_size"], 25)

    def test_verify_tls_accepts_cli_and_request_config(self):
        for configured, flag, expected in ((False, False, False), (False, True, True), (True, False, True)):
            with self.subTest(configured=configured, flag=flag), tempfile.TemporaryDirectory() as directory:
                config = Path(directory, "config.ini")
                config.write_text(f"[request]\nverify-tls = {configured}\n", encoding="utf-8")
                args = ["dirsearch.py", "--wordlist-status", "-e", "php", "--config", str(config)]
                if flag:
                    args.append("--verify-tls")
                with patch("sys.argv", args):
                    self.assertIs(parse_options()["verify_tls"], expected)

    def test_verify_tls_rejects_invalid_config_value(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory, "config.ini")
            config.write_text("[request]\nverify-tls = invalid\n", encoding="utf-8")
            args = ["dirsearch.py", "--wordlist-status", "-e", "php", "--config", str(config)]
            output = io.StringIO()
            with patch("sys.argv", args), redirect_stderr(output), self.assertRaises(SystemExit):
                parse_options()
        self.assertIn("[request] verify-tls must be a boolean", output.getvalue())

    def test_resumed_session_keeps_requested_or_saved_tls_verification(self):
        for current, saved, expected in (
            (False, {}, False),
            (False, {"verify_tls": True}, True),
            (True, {"verify_tls": False}, True),
        ):
            with self.subTest(current=current, saved=saved):
                controller = Controller({**self.options, "verify_tls": current})
                controller.resources = RunResources(interface=Mock(), logger=Mock())
                snapshot = SessionSnapshot(
                    run=RunCheckpoint(0),
                    task_checkpoint=TaskCheckpoint(DictionaryCheckpoint((), 0)),
                    options=SessionOptions(saved),
                )
                with (
                    patch.object(controller, "_refresh_terminal"),
                    patch.object(controller, "_prepare_logging"),
                    patch.object(controller, "_restore_session"),
                    patch.object(controller, "_prepare_response_stores"),
                    patch.object(controller, "_confirm_session_overwrite"),
                    patch.object(SessionStore, "load", return_value=snapshot),
                ):
                    controller._import("saved.json")
                self.assertIs(controller.config.request.verify_tls, expected)
                self.assertIs(controller.session_options.to_options()["verify_tls"], expected)

    def test_sqlite_commit_batch_size_must_be_positive(self):
        for value in ("0", "-1"):
            with self.subTest(value=value):
                args = [
                    "dirsearch.py",
                    "--wordlist-status",
                    "-e",
                    "php",
                    "--sqlite-commit-batch-size",
                    value,
                ]

                with (
                    patch("sys.argv", args),
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit) as raised,
                ):
                    parse_options()

                self.assertEqual(raised.exception.code, 1)

    def test_quoted_extension_wildcard_uses_common_extensions(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "*",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertEqual(parsed["extensions"], COMMON_EXTENSIONS)

    def test_async_socks4_proxy_is_rejected_before_requester_setup(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--async",
            "--proxy",
            "socks4://127.0.0.1:1080",
        ]
        output = io.StringIO()

        with (
            patch("sys.argv", args),
            redirect_stderr(output),
            self.assertRaises(SystemExit) as ctx,
        ):
            parse_options()

        self.assertEqual(ctx.exception.code, 1)
        self.assertIn(
            "--async supports SOCKS5 proxies only",
            output.getvalue(),
        )

    def test_data_file_preserves_request_body_bytes(self):
        bodies = {
            "ascii": b"alpha=1&beta=2\r\nline=two\n",
            "utf-8": "value=\u00e9&city=\u6771\u4eac\r\n".encode("utf-8"),
            "windows-1252": "value=\u00e9&currency=\u20ac\r\n".encode("cp1252"),
        }

        for encoding, body in bodies.items():
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as directory:
                data_path = os.path.join(directory, "request-body.bin")
                with open(data_path, "wb") as data_file:
                    data_file.write(body)
                args = [
                    "dirsearch.py",
                    "--wordlist-status",
                    "-e",
                    "php",
                    "--data-file",
                    data_path,
                ]

                with patch("sys.argv", args):
                    parsed = parse_options()

            self.assertEqual(parsed["data"], body)

    def test_inline_data_remains_text(self):
        body = "value=\u00e9"
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--data",
            body,
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertEqual(parsed["data"], body)

    def test_aggressive_wordlist_category_is_opt_in(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--wordlist-categories",
            "aggressive",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        project_root = Path(__file__).parents[2]
        aggressive = project_root / "db" / "categories" / "aggressive.txt"
        traversal = r"\..\..\..\..\..\..\..\..\..\etc\passwd"
        self.assertEqual(parsed["wordlists"], [str(aggressive)])
        self.assertIn(
            traversal,
            aggressive.read_text(encoding="utf-8").splitlines(),
        )
        for default_wordlist in (
            project_root / "db" / "dicc.txt",
            project_root / "db" / "categories" / "common.txt",
        ):
            with self.subTest(default_wordlist=default_wordlist):
                self.assertNotIn(
                    traversal,
                    default_wordlist.read_text(encoding="utf-8").splitlines(),
                )

    def test_find_backup_cli_option_is_enabled(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--find-backup",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertTrue(parsed["find_backup"])

    def test_find_backup_is_loaded_from_config(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = os.path.join(directory, "config.ini")
            with open(config_path, "w", encoding="utf-8") as config:
                config.write("[advanced]\nfind-backup = True\n")
            args = [
                "dirsearch.py",
                "--wordlist-status",
                "-e",
                "php",
                "--config",
                config_path,
            ]

            with patch("sys.argv", args):
                parsed = parse_options()

        self.assertTrue(parsed["find_backup"])

    def test_save_response_cli_path_is_absolute(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--save-response",
            "relative-responses",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertEqual(
            parsed["save_response"],
            os.path.abspath("relative-responses"),
        )

    def test_save_response_jsonl_cli_path_is_absolute(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--save-response-jsonl",
            "relative-responses.jsonl",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertEqual(
            parsed["save_response_jsonl"],
            os.path.abspath("relative-responses.jsonl"),
        )

    def test_save_response_is_loaded_from_config(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = os.path.join(directory, "config.ini")
            with open(config_path, "w", encoding="utf-8") as config:
                config.write(
                    "[output]\n"
                    "save-response = configured-responses\n"
                    "save-response-jsonl = configured-responses.jsonl\n"
                )
            args = [
                "dirsearch.py",
                "--wordlist-status",
                "-e",
                "php",
                "--config",
                config_path,
            ]

            with patch("sys.argv", args):
                parsed = parse_options()

        self.assertEqual(
            parsed["save_response"],
            os.path.abspath("configured-responses"),
        )
        self.assertEqual(
            parsed["save_response_jsonl"],
            os.path.abspath("configured-responses.jsonl"),
        )

    def test_response_size_options_accept_raw_bytes_and_units(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--exclude-sizes",
            "512,1KB,2MB",
            "--min-response-size",
            "1KB",
            "--max-response-size",
            "2MB",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertEqual(parsed["exclude_sizes"], {512, 1024, 2 * 1024 * 1024})
        self.assertEqual(parsed["minimum_response_size"], 1024)
        self.assertEqual(parsed["maximum_response_size"], 2 * 1024 * 1024)

    def test_response_size_options_accept_bytes_suffix(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--exclude-sizes",
            "1024B",
            "--min-response-size",
            "512B",
            "--max-response-size",
            "2048B",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertEqual(parsed["exclude_sizes"], {1024})
        self.assertEqual(parsed["minimum_response_size"], 512)
        self.assertEqual(parsed["maximum_response_size"], 2048)

    def test_header_filter_options_are_parsed(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--match-header",
            "etag: w/",
            "--filter-header",
            "x-cache: fallback",
            "--match-header-regex",
            "etag: .+",
            "--filter-header-regex",
            "x-cache: fallback-[0-9]+",
        ]

        with patch("sys.argv", args):
            parsed = parse_options()

        self.assertEqual(parsed["match_headers"], ["etag: w/"])
        self.assertEqual(parsed["filter_headers"], ["x-cache: fallback"])
        self.assertEqual(parsed["match_header_regex"], "etag: .+")
        self.assertEqual(parsed["filter_header_regex"], "x-cache: fallback-[0-9]+")

    def test_invalid_header_regex_exits(self):
        args = [
            "dirsearch.py",
            "--wordlist-status",
            "-e",
            "php",
            "--filter-header-regex",
            "(",
        ]

        with patch("sys.argv", args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse_options()
