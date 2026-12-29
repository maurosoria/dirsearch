# -*- coding: utf-8 -*-

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from lib.core.run_metadata import RunMetadata
from lib.report.markdown_report import MarkdownReport


class TestMarkdownReport(TestCase):
    def test_redirect_paths_preserve_literal_emphasis_chars(self):
        redirects = (
            ("/__pycache__/", r"/\_\_pycache\_\_/"),
            ("/_draft_/", r"/\_draft\_/"),
            ("/reports/*draft*/", r"/reports/\*draft\*/"),
            ("__pycache__/", r"\_\_pycache\_\_/"),
            ("/reports/draft/", "/reports/draft/"),
            ("https://example.test/__pycache__/", "https://example.test/__pycache__/"),
            ("", ""),
        )
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "report.md"
            report = MarkdownReport(
                metadata=RunMetadata("offline fixture", "2026-12-30 01:00:00")
            )
            report.initiate(str(destination))
            for redirect, _ in redirects:
                report.save(
                    str(destination),
                    SimpleNamespace(
                        url="https://example.test/archive",
                        status=302,
                        length=0,
                        type="text/plain",
                        redirect=redirect,
                        elapsed=0.2,
                    ),
                )
            report.finish()
            rows = destination.read_text(encoding="utf-8").splitlines()[-len(redirects):]
            for (_, expected), row in zip(redirects, rows):
                with self.subTest(redirect=expected):
                    self.assertEqual(
                        row.split(" | "),
                        ["https://example.test/archive", "302", "0", "text/plain", expected, "200"],
                    )
