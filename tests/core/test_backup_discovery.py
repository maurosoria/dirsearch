from unittest import TestCase
from unittest.mock import Mock

from lib.connection.response import NativeResponse
from lib.core.run_config import RunConfig
from lib.controller.run_resources import RunResources
from lib.controller.controller import Controller
from lib.core.target_progress import TargetProgress
from lib.core.scan_run_state import ScanRunState
from lib.core.option_defaults import default_options
from lib.core.discovery_config import DiscoveryConfig
from lib.core.dictionary import Dictionary
from lib.core.wordlist_config import WordlistConfig
from lib.core.settings import ARCHIVE_EXTENSIONS, BACKUP_EXTENSIONS
from lib.core.wordlist_template import generate_backup_paths


def make_dictionary(*, options) -> Dictionary:
    dictionary = Dictionary(WordlistConfig.from_options(options))
    dictionary.__setstate__(([], 0, [], 0))
    return dictionary


def response_for(path: str) -> NativeResponse:
    return NativeResponse(
        f"https://example.com/{path}",
        200,
        [("content-type", "text/plain")],
        b"found",
    )


class TestBackupPathGeneration(TestCase):
    def test_generates_full_filename_and_basename_variants(self):
        paths = list(generate_backup_paths("assets/test.php"))

        self.assertEqual(paths[0], "assets/test.php~")
        for extension in BACKUP_EXTENSIONS:
            with self.subTest(extension=extension):
                self.assertIn(f"assets/test.php.{extension}", paths)
        for extension in ARCHIVE_EXTENSIONS:
            with self.subTest(archive_extension=extension):
                self.assertIn(f"assets/test.{extension}", paths)
        for extension in set(BACKUP_EXTENSIONS) - set(ARCHIVE_EXTENSIONS):
            with self.subTest(backup_extension=extension):
                self.assertNotIn(f"assets/test.{extension}", paths)
        self.assertEqual(len(paths), len(set(paths)))

    def test_generates_backups_for_configuration_files(self):
        paths = list(generate_backup_paths("config.yml"))

        self.assertIn("config.yml.bak", paths)
        self.assertIn("config.bak", paths)

    def test_skips_media_and_existing_backups_case_insensitively(self):
        for path in (
            "photo.JPEG",
            "archive.BAK",
            "backup.TAR.GZ",
            "index.php~",
        ):
            with self.subTest(path=path):
                self.assertEqual(list(generate_backup_paths(path)), [])

    def test_extension_matching_requires_a_dot_boundary(self):
        self.assertIn("foo.cold.bak", generate_backup_paths("foo.cold"))

    def test_skips_directories_and_extensionless_paths(self):
        for path in ("admin/", "README"):
            with self.subTest(path=path):
                self.assertEqual(list(generate_backup_paths(path)), [])

    def test_dotfiles_only_get_full_filename_variants(self):
        paths = list(generate_backup_paths(".env"))

        self.assertIn(".env~", paths)
        self.assertIn(".env.bak", paths)
        self.assertNotIn(".bak", paths)


class TestBackupDiscoveryCallback(TestCase):
    def setUp(self):
        self.options = default_options()
        self.options.update(
            {
                "find_backup": True,
                "skip_on_status": set(),
                "full_url": False,
                "recursion_status_codes": set(),
                "recursive": False,
                "deep_recursive": False,
                "force_recursive": False,
                "replay_proxy": None,
                "crawl": False,
                "exclude_extensions": (),
            }
        )

    def _controller(self) -> Controller:
        controller = object.__new__(Controller)
        controller._options = self.options
        controller.resources = RunResources(interface=Mock(), logger=Mock())
        controller.config = RunConfig(discovery=DiscoveryConfig.from_options(self.options))
        controller.run_state = ScanRunState()
        controller.target_progress = TargetProgress()
        controller.target_progress.base_path = "app/"
        controller.dictionary = make_dictionary(options=self.options)
        return controller

    def test_adds_generated_candidates_to_shared_dictionary(self):
        controller = self._controller()

        controller.match_callback(response_for("app/test.php"))

        self.assertIn("test.php.bak", controller.dictionary._extra)
        self.assertIn("test.bak", controller.dictionary._extra)
        self.assertIn("test.php~", controller.dictionary._extra)

    def test_candidates_are_relative_to_the_directory_being_scanned(self):
        for directory, path, queued_file in (
            ("app/", "app/admin/test.php", "admin/test.php"),
            ("app/admin/", "app/admin/test.php", "test.php"),
            ("app/admin/old/", "app/admin/old/test.php", "test.php"),
            # --deep-recursive also scans the parents of the target path.
            ("", "test.php", "test.php"),
        ):
            with self.subTest(directory=directory, path=path):
                controller = self._controller()
                controller.target_progress.directories = [directory, "app/next/"]

                controller.match_callback(response_for(path))

                self.assertEqual(
                    controller.dictionary._extra,
                    list(generate_backup_paths(queued_file)),
                )

    def test_honors_excluded_extensions_for_dynamic_candidates(self):
        self.options["exclude_extensions"] = ("bak", "zip")
        controller = self._controller()

        controller.match_callback(response_for("app/test.php"))

        self.assertTrue(controller.dictionary._extra)
        self.assertFalse(
            any(
                path.endswith((".bak", ".zip"))
                for path in controller.dictionary._extra
            )
        )
