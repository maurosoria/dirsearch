import json
import os
import sqlite3
import tempfile
from contextlib import closing
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from lib.core.run_config import RunConfig
from lib.controller.run_resources import RunResources
from lib.controller.controller import Controller
from lib.core.target_progress import TargetProgress
from lib.controller.session import SessionStore
from lib.controller.session_options import SessionOptions
from lib.core.option_defaults import default_options
from lib.core.exceptions import FileExistsException
from lib.core.run_metadata import RunMetadata
from lib.core.scan_run_state import ScanRunState
from lib.report.json_report import JSONReport
from lib.report.sqlite_report import SQLiteReport


class DummyFuzzer:
    def __init__(self, *args, **kwargs):
        pass


class TestSessionCleanup(TestCase):
    def setUp(self):
        self.options = default_options()

    def _complete_scan(self, session_path, prepare_error=None):
        controller = object.__new__(Controller)
        controller._options = self.options
        controller.resources = RunResources(interface=Mock(), logger=Mock())
        controller.config = RunConfig()
        controller.run_state = ScanRunState()
        controller.target_progress = TargetProgress()
        controller.resources.reporter = Mock()
        controller.resources.reporter.prepare.side_effect = prepare_error
        controller.dictionary = Mock()
        controller.target_progress.directories = []
        controller.target_progress.base_path = ""
        controller.run_state.old_session = True
        controller.target_progress.url = "https://example.test/"
        controller.set_target = Mock()
        controller.crawl_target = Mock()
        controller.start = Mock()

        self.options.update(
            {
                "urls": ["https://example.test/"],
                "request_backend": "python",
                "async_mode": False,
                "subdirs": [],
                "session_file": session_path,
            }
        )

        with (
            patch("lib.connection.requester.Requester", return_value=Mock()),
            patch("lib.core.fuzzer.Fuzzer", DummyFuzzer),
        ):
            controller._prepare_config(self.options)
            if prepare_error is None:
                controller._run_targets()
            else:
                with self.assertRaises(SystemExit) as raised:
                    controller._run_targets()
                self.assertEqual(raised.exception.code, 1)

        return controller

    def test_report_setup_failure_keeps_checkpoint_and_stops_scan(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            session_file = os.path.join(tmpdir, "session.json")
            with open(session_file, "w", encoding="utf-8") as handle:
                handle.write("checkpoint")

            controller = self._complete_scan(
                session_file, FileExistsException("Invalid report")
            )

            self.assertTrue(os.path.isfile(session_file))
            controller.start.assert_not_called()

    def test_completed_session_preserves_unrelated_directory_entries(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            session_dir = os.path.join(tmpdir, "session")
            os.makedirs(session_dir)
            owned_files = (
                *SessionStore.FILES.values(),
                SessionStore.CHECKPOINT_FILE,
            )
            for file_name in owned_files:
                with open(os.path.join(session_dir, file_name), "w", encoding="utf-8"):
                    pass
            unrelated_path = os.path.join(session_dir, "keep.txt")
            with open(unrelated_path, "w", encoding="utf-8") as file_handle:
                file_handle.write("unrelated")

            self._complete_scan(session_dir)

            self.assertTrue(os.path.isfile(unrelated_path))
            for file_name in owned_files:
                self.assertFalse(os.path.exists(os.path.join(session_dir, file_name)))

    def test_completed_session_removes_empty_owned_directory(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            session_dir = os.path.join(tmpdir, "session")
            os.makedirs(session_dir)
            for file_name in (
                *SessionStore.FILES.values(),
                SessionStore.CHECKPOINT_FILE,
            ):
                with open(os.path.join(session_dir, file_name), "w", encoding="utf-8"):
                    pass

            self._complete_scan(session_dir)

            self.assertFalse(os.path.exists(session_dir))

    def test_completed_legacy_session_removes_single_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            session_file = os.path.join(tmpdir, "session.json")
            with open(session_file, "w", encoding="utf-8"):
                pass

            self._complete_scan(session_file)

            self.assertFalse(os.path.exists(session_file))

    def test_session_export_flushes_reports_before_saving_checkpoint(self):
        controller = object.__new__(Controller)
        controller._options = self.options
        controller.resources = RunResources(interface=Mock(), logger=Mock())
        controller.config = RunConfig()
        controller.metadata = RunMetadata("dirsearch", "2026-10-06 12:00:00")
        controller.run_state = ScanRunState()
        controller.target_progress = TargetProgress()
        controller.session_options = SessionOptions()
        controller._snapshot_session = Mock(return_value=SimpleNamespace(output_history=[]))
        controller.resources.reporter = Mock()
        events = []
        controller.resources.reporter.flush.side_effect = lambda: events.append("report")

        with tempfile.TemporaryDirectory() as tmpdir:
            session_path = os.path.join(tmpdir, "session")
            with (
                patch.object(
                    SessionStore,
                    "save",
                    side_effect=lambda *args: events.append("session"),
                ),
            ):
                controller._export(session_path)

        self.assertEqual(events, ["report", "session"])

    def test_run_failure_finishes_report_and_commits_pending_sqlite_batch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            database = os.path.join(tmpdir, "report.sqlite")
            report = SQLiteReport(commit_batch_size=10)

            def setup(controller):
                controller.resources.reporter = report
                report.initiate(database, "results")
                report.save(
                    database,
                    "results",
                    SimpleNamespace(
                        datetime="2026-09-23 07:30:00",
                        url="https://example.test/admin",
                        status=200,
                        length=42,
                        type="text/plain",
                        redirect="",
                    ),
                )

            def fail_run(controller, *, interrupts=None):
                raise RuntimeError("scan failed")

            try:
                with (
                    patch.dict(self.options, {"session_file": None}),
                    patch.object(Controller, "setup", new=setup),
                    patch.object(Controller, "_run_targets", new=fail_run),
                    self.assertRaisesRegex(RuntimeError, "scan failed"),
                ):
                    Controller(self.options).run()

                with closing(sqlite3.connect(database)) as connection:
                    rows = connection.execute(
                        'SELECT url FROM "results" ORDER BY rowid'
                    ).fetchall()

                self.assertEqual(rows, [("https://example.test/admin",)])
            finally:
                report.finish()

    def test_run_failure_finishes_pending_structured_report(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            destination = os.path.join(tmpdir, "report.json")
            report = JSONReport()

            def setup(controller):
                controller.resources.reporter = report
                report.initiate(destination)
                report.save(
                    destination,
                    SimpleNamespace(
                        datetime="2026-09-25 10:00:00",
                        url="https://example.test/admin",
                        status=200,
                        length=42,
                        type="text/plain",
                        redirect="",
                        elapsed=0.25,
                    ),
                )

            def fail_run(controller, *, interrupts=None):
                raise RuntimeError("scan failed")

            with (
                patch.dict(self.options, {"session_file": None}),
                patch.object(Controller, "setup", new=setup),
                patch.object(Controller, "_run_targets", new=fail_run),
                self.assertRaisesRegex(RuntimeError, "scan failed"),
            ):
                Controller(self.options).run()

            with open(destination, encoding="utf-8") as file_handle:
                urls = [entry["url"] for entry in json.load(file_handle)["results"]]

            self.assertEqual(urls, ["https://example.test/admin"])
