# -*- coding: utf-8 -*-
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston,
#  MA 02110-1301, USA.

import os
import subprocess
import sys
import tempfile
import textwrap
from unittest import TestCase

from lib.parse.headers import HeadersParser
from lib.utils.common import (
    get_readable_size,
    iprange,
    replace_path,
    rstrip_once,
)
from lib.utils.file import FileUtils

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestIprange(TestCase):
    def test_ipv4(self):
        self.assertEqual(iprange("192.0.2.0/30"), ["192.0.2.0", "192.0.2.1", "192.0.2.2", "192.0.2.3"])

    def test_ipv6(self):
        self.assertEqual(
            iprange("2001:db8::/126"),
            ["2001:db8::", "2001:db8::1", "2001:db8::2", "2001:db8::3"],
        )

    def test_ipv4_mapped_text_is_not_treated_as_ipv6(self):
        self.assertEqual(iprange("10.0.0.4/32"), ["10.0.0.4"])


class TestStripOnce(TestCase):
    def test_rstrip_once_with_empty_pattern_keeps_the_string(self):
        self.assertEqual(rstrip_once("abc", ""), "abc")

    def test_rstrip_once_strips_one_match(self):
        self.assertEqual(rstrip_once("a//", "/"), "a/")


class TestReadableSize(TestCase):
    def test_yottabytes_label(self):
        self.assertEqual(get_readable_size(5 * 1024 ** 8), "5YB")

    def test_beyond_yottabytes_stays_in_yb(self):
        self.assertTrue(get_readable_size(3 * 1024 ** 9).endswith("YB"))


class TestReplacePath(TestCase):
    def test_replacement_text_is_literal(self):
        self.assertEqual(replace_path("see /x here", "x", r"\g<9>"), r"see \g<9> here")
        self.assertEqual(replace_path("see /x here", "x", "a\\b"), "see a\\b here")


class TestHeadersParserStr(TestCase):
    def test_empty_dict_stringifies(self):
        self.assertEqual(str(HeadersParser({})), "")


class TestFileUtils(TestCase):
    def test_can_write_terminates_for_a_bare_file_name(self):
        code = textwrap.dedent(
            f"""
            import sys
            sys.path.insert(0, {ROOT!r})
            from lib.utils.file import FileUtils
            print(FileUtils.can_write("dirsearch-does-not-exist.log"))
            """
        )
        with tempfile.TemporaryDirectory() as cwd:
            out = subprocess.run(
                [sys.executable, "-c", code], cwd=cwd, capture_output=True, text=True, timeout=10
            )
        self.assertEqual(out.stdout.strip(), "True")

    def test_read_closes_the_file(self):
        import warnings

        with tempfile.NamedTemporaryFile("w", delete=False) as fd:
            fd.write("hello")
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                self.assertEqual(FileUtils.read(fd.name), "hello")
                import gc

                gc.collect()
            self.assertEqual([w for w in caught if issubclass(w.category, ResourceWarning)], [])
        finally:
            os.remove(fd.name)
