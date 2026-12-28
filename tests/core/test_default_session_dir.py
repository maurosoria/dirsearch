"""Saved sessions must survive an upgrade of an installed package."""

import os
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from lib.core import settings


class TestDefaultSessionDir(TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name).resolve()
        self.home = self.root / "home"
        script_path = patch.object(settings, "SCRIPT_PATH", str(self.root))
        script_path.start()
        self.addCleanup(script_path.stop)
        home = patch.dict(
            os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        )
        home.start()
        self.addCleanup(home.stop)

    def test_installed_package_uses_home_directory(self):
        self.assertEqual(
            Path(settings._get_default_session_dir()),
            self.home / ".dirsearch" / "sessions",
        )

    def test_source_tree_keeps_local_directory(self):
        (self.root / "pyproject.toml").touch()

        self.assertEqual(
            Path(settings._get_default_session_dir()), self.root / "sessions"
        )
