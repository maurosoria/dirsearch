# -*- coding: utf-8 -*-

import os
import stat
import tempfile
from unittest import TestCase, skipIf, skipUnless
from unittest.mock import patch

from lib.utils.file import FileUtils


class TestFileUtils(TestCase):
    def test_can_write_checks_current_directory_for_a_new_bare_filename(self):
        with (
            patch.object(FileUtils, "exists", side_effect=[False, True]),
            patch("lib.utils.file.os.access", return_value=True) as access,
        ):
            self.assertTrue(FileUtils.can_write("new-output.txt"))

        access.assert_called_once_with(os.curdir, os.W_OK)

    def test_can_write_rejects_a_root_that_does_not_exist(self):
        root = os.path.abspath(os.sep)
        with patch.object(FileUtils, "exists", side_effect=[False, False]):
            self.assertFalse(FileUtils.can_write(root))

    def test_read_returns_contents_and_closes_the_file(self):
        with tempfile.TemporaryFile(mode="w+") as file_handle:
            file_handle.write("report contents")
            file_handle.seek(0)
            with patch("lib.utils.file.open", return_value=file_handle):
                self.assertEqual(FileUtils.read("report.txt"), "report contents")
            self.assertTrue(file_handle.closed)

    def test_text_readers_drop_a_utf8_bom(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "words.txt")
            with open(path, "wb") as handle:
                handle.write(b"\xef\xbb\xbfadmin\nbackup\n")

            self.assertEqual(FileUtils.get_lines(path), ["admin", "backup"])
            self.assertEqual(FileUtils.read(path), "admin\nbackup\n")

    def test_formats_datetime_for_cross_platform_paths(self):
        self.assertEqual(
            FileUtils.format_datetime_for_path("2026-09-13 07:30:45"),
            "2026-09-13_07-30-45",
        )

    def test_create_private_dir_requests_private_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = FileUtils.build_path(directory, "session")
            with patch(
                "lib.utils.file.os.makedirs",
                wraps=os.makedirs,
            ) as makedirs:
                FileUtils.create_private_dir(destination)

        makedirs.assert_called_once_with(
            destination,
            mode=0o700,
            exist_ok=True,
        )

    @skipUnless(hasattr(os, "symlink"), "symbolic links are unavailable")
    def test_create_private_dir_rejects_directory_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            outside = FileUtils.build_path(directory, "outside")
            destination = FileUtils.build_path(directory, "session")
            os.mkdir(outside)
            try:
                os.symlink(outside, destination, target_is_directory=True)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"symbolic links are unavailable: {error}")

            with self.assertRaisesRegex(OSError, "Refusing symbolic link"):
                FileUtils.create_private_dir(destination)

            self.assertEqual(os.listdir(outside), [])

    @skipIf(os.name == "nt", "POSIX mode bits are unavailable on Windows")
    def test_private_writes_set_modes_without_changing_existing_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = FileUtils.build_path(directory, "session")
            previous_umask = os.umask(0o000)
            try:
                FileUtils.create_private_dir(destination)
                file_name = FileUtils.build_path(destination, "options.json")
                with FileUtils.atomic_write_private_text(file_name) as file_handle:
                    file_handle.write("first")
            finally:
                os.umask(previous_umask)

            self.assertEqual(stat.S_IMODE(os.stat(destination).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(file_name).st_mode), 0o600)

            os.chmod(destination, 0o755)
            os.chmod(file_name, 0o644)
            FileUtils.create_private_dir(destination)
            with FileUtils.atomic_write_private_text(file_name) as file_handle:
                file_handle.write("second")

            self.assertEqual(stat.S_IMODE(os.stat(destination).st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(os.stat(file_name).st_mode), 0o600)

    def test_atomic_private_write_preserves_existing_file_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "options.json")
            with open(file_name, "w", encoding="utf-8") as file_handle:
                file_handle.write("preserved")

            with self.assertRaisesRegex(OSError, "write failed"):
                with FileUtils.atomic_write_private_text(file_name) as file_handle:
                    file_handle.write("replacement")
                    raise OSError("write failed")

            with open(file_name, encoding="utf-8") as file_handle:
                self.assertEqual(file_handle.read(), "preserved")
            self.assertEqual(os.listdir(directory), ["options.json"])

    def test_atomic_private_write_cleans_up_after_replace_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "options.json")
            with open(file_name, "w", encoding="utf-8") as file_handle:
                file_handle.write("preserved")

            with patch(
                "lib.utils.file.os.replace",
                side_effect=OSError("replace failed"),
            ):
                with self.assertRaisesRegex(OSError, "replace failed"):
                    with FileUtils.atomic_write_private_text(file_name) as file_handle:
                        file_handle.write("replacement")

            with open(file_name, encoding="utf-8") as file_handle:
                self.assertEqual(file_handle.read(), "preserved")
            self.assertEqual(os.listdir(directory), ["options.json"])

    @skipIf(os.name == "nt", "directory fsync is unavailable on Windows")
    def test_atomic_private_write_syncs_file_then_replacement_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "options.json")
            events = []

            def record_sync(descriptor):
                mode = os.fstat(descriptor).st_mode
                events.append("directory-sync" if stat.S_ISDIR(mode) else "file-sync")

            original_replace = os.replace

            def record_replace(source, destination):
                events.append("replace")
                original_replace(source, destination)

            with (
                patch("lib.utils.file.os.fsync", side_effect=record_sync),
                patch("lib.utils.file.os.replace", side_effect=record_replace),
            ):
                with FileUtils.atomic_write_private_text(file_name) as file_handle:
                    file_handle.write("replacement")

            self.assertEqual(events, ["file-sync", "replace", "directory-sync"])
            with open(file_name, encoding="utf-8") as file_handle:
                self.assertEqual(file_handle.read(), "replacement")

    def test_atomic_private_write_preserves_destination_when_file_sync_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "options.json")
            with open(file_name, "w", encoding="utf-8") as file_handle:
                file_handle.write("preserved")

            with patch(
                "lib.utils.file.os.fsync",
                side_effect=OSError("sync failed"),
            ):
                with self.assertRaisesRegex(OSError, "sync failed"):
                    with FileUtils.atomic_write_private_text(file_name) as file_handle:
                        file_handle.write("replacement")

            with open(file_name, encoding="utf-8") as file_handle:
                self.assertEqual(file_handle.read(), "preserved")
            self.assertEqual(os.listdir(directory), ["options.json"])

    @skipIf(os.name == "nt", "directory fsync is unavailable on Windows")
    def test_atomic_private_write_closes_directory_after_sync_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "options.json")
            directory_descriptors = []

            def fail_directory_sync(descriptor):
                if stat.S_ISDIR(os.fstat(descriptor).st_mode):
                    directory_descriptors.append(descriptor)
                    raise OSError("directory sync failed")

            with patch(
                "lib.utils.file.os.fsync",
                side_effect=fail_directory_sync,
            ):
                with self.assertRaisesRegex(OSError, "directory sync failed"):
                    with FileUtils.atomic_write_private_text(file_name) as file_handle:
                        file_handle.write("replacement")

            with open(file_name, encoding="utf-8") as file_handle:
                self.assertEqual(file_handle.read(), "replacement")
            self.assertEqual(len(directory_descriptors), 1)
            with self.assertRaises(OSError):
                os.fstat(directory_descriptors[0])

    def test_parent_directory_sync_is_skipped_on_windows(self):
        with (
            patch("lib.utils.file.os.name", "nt"),
            patch("lib.utils.file.os.open") as open_directory,
        ):
            FileUtils._sync_parent_directory("session.json")

        open_directory.assert_not_called()

    @skipUnless(hasattr(os, "symlink"), "symbolic links are unavailable")
    def test_atomic_private_write_replaces_symlink_without_following_it(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "options.json")
            outside = FileUtils.build_path(directory, "outside.json")
            with open(outside, "w", encoding="utf-8") as file_handle:
                file_handle.write("preserved")
            try:
                os.symlink(outside, file_name)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"symbolic links are unavailable: {error}")

            with FileUtils.atomic_write_private_text(file_name) as file_handle:
                file_handle.write("replacement")

            with open(outside, encoding="utf-8") as file_handle:
                self.assertEqual(file_handle.read(), "preserved")
            self.assertFalse(FileUtils.is_link(file_name))
            with open(file_name, encoding="utf-8") as file_handle:
                self.assertEqual(file_handle.read(), "replacement")

    def test_create_writable_dir_creates_and_validates_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = FileUtils.build_path(directory, "responses")

            FileUtils.create_writable_dir(destination)

            self.assertTrue(FileUtils.is_dir(destination))
            self.assertEqual(os.listdir(destination), [])

    def test_create_writable_dir_rejects_regular_file(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = FileUtils.build_path(directory, "responses")
            with open(destination, "wb"):
                pass

            with self.assertRaises((FileExistsError, NotADirectoryError)):
                FileUtils.create_writable_dir(destination)

    def test_create_writable_dir_propagates_probe_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch(
                "lib.utils.file.tempfile.mkstemp",
                side_effect=PermissionError("read-only"),
            ):
                with self.assertRaisesRegex(PermissionError, "read-only"):
                    FileUtils.create_writable_dir(directory)

    def test_open_exclusive_never_replaces_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "response")
            descriptor = FileUtils.open_exclusive(file_name)
            with os.fdopen(descriptor, "wb") as file_handle:
                file_handle.write(b"original")

            with self.assertRaises(FileExistsError):
                FileUtils.open_exclusive(file_name)

            self.assertEqual(FileUtils.read_bytes(file_name), b"original")

    def test_open_binary_append_preserves_existing_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "responses.jsonl")
            for body in (b"first", b"second"):
                descriptor = FileUtils.open_binary_append(file_name)
                with os.fdopen(descriptor, "ab", buffering=0) as file_handle:
                    file_handle.write(body)

            self.assertEqual(FileUtils.read_bytes(file_name), b"firstsecond")

    def test_private_text_append_preserves_existing_text(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "report.txt")

            FileUtils.append_private_text(file_name, "first\n")
            FileUtils.append_private_text(file_name, "second\n")

            self.assertEqual(
                FileUtils.read_bytes(file_name),
                f"first{os.linesep}second{os.linesep}".encode(),
            )

    @skipIf(os.name == "nt", "POSIX mode bits are unavailable on Windows")
    def test_private_text_append_creates_private_file(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "report.txt")
            previous_umask = os.umask(0o000)
            try:
                FileUtils.append_private_text(file_name, "result\n")
            finally:
                os.umask(previous_umask)

            self.assertEqual(stat.S_IMODE(os.stat(file_name).st_mode), 0o600)

    @skipUnless(hasattr(os, "symlink"), "symbolic links are unavailable")
    def test_open_binary_append_does_not_follow_symbolic_link(self):
        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "responses.jsonl")
            outside = FileUtils.build_path(directory, "outside.jsonl")
            try:
                os.symlink(outside, file_name)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"symbolic links are unavailable: {error}")

            with self.assertRaises(OSError):
                FileUtils.open_binary_append(file_name)

            self.assertFalse(FileUtils.exists(outside))

    def test_get_lines_reads_utf8_with_a_legacy_locale_default(self):
        def open_with_legacy_default(path, mode, *, encoding=None, errors=None):
            return open(path, mode, encoding=encoding or "cp1252", errors=errors)

        with tempfile.TemporaryDirectory() as directory:
            file_name = FileUtils.build_path(directory, "wordlist.txt")
            with open(file_name, "wb") as file_handle:
                file_handle.write("관리자\nŁukasz ✨/\n".encode("utf-8"))
                file_handle.write(b"invalid-\xff\n")

            with patch("lib.utils.file.open", side_effect=open_with_legacy_default, create=True):
                self.assertEqual(
                    FileUtils.get_lines(file_name),
                    ["관리자", "Łukasz ✨/", "invalid-\ufffd"],
                )
