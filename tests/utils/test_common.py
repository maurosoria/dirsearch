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
#
#  Author: Mauro Soria

from unittest import TestCase

from lib.utils.common import (
    merge_path,
    replace_path,
    strip_and_uniquify,
    get_valid_filename,
    is_binary,
    get_readable_size,
)


class TestCommonUtils(TestCase):
    def test_binary_detection_preserves_all_byte_classifications(self):
        self.assertFalse(is_binary(b""))
        self.assertFalse(is_binary(b"text\twith\r\nlines\x80\xff"))
        for value in range(256):
            with self.subTest(value=value):
                binary = value < 32 and value not in (7, 8, 9, 10, 12, 13, 27)
                binary = binary or value == 127
                self.assertEqual(is_binary(bytes([value])), binary)
                self.assertEqual(is_binary(b"text" + bytes([value])), binary)

    def test_replace_path(self):
        self.assertEqual(replace_path("/abc or /abc?k=v", "abc", "REPLACED"), "REPLACED or REPLACED?k=v", "Path was not replaced")
        self.assertEqual(replace_path("http://a.co/abc", "abc", "REPLACED"), "http://a.coREPLACED", "Path was not replaced")
        self.assertEqual(replace_path("http://a.co/abcdef", "abc", "REPLACED"), "http://a.co/abcdef", "Path was replaced even though it should have not")

    def test_replace_path_treats_backslashes_as_literal_text(self):
        for replacement in (r"\g<9>", r"a\b"):
            with self.subTest(replacement=replacement):
                self.assertEqual(replace_path("see /abc here", "abc", replacement), f"see {replacement} here")

    def test_strip_and_uniquify(self):
        self.assertEqual(strip_and_uniquify(["foo", "bar", " bar ", "foo"]), ["foo", "bar"], "The results are not stripped or contain duplicates or in wrong order")

    def test_get_valid_filename(self):
        self.assertEqual(get_valid_filename("http://example.com:80/foobar"), "http___example.com_80_foobar", "Invalid filename for Windows")

    def test_merge_path(self):
        self.assertEqual(merge_path("http://example.com/foo", "bar"), "http://example.com/bar")
        self.assertEqual(merge_path("http://example.com/folder/", "foo/../bar/./"), "http://example.com/folder/bar/")

    def test_readable_size_stays_in_yottabytes(self):
        yottabyte = 1024 ** 8
        for size, expected in (
            (5 * yottabyte, "5YB"),
            (3072 * yottabyte, "3072YB"),
            (-3072 * yottabyte, "-3072YB"),
        ):
            with self.subTest(size=size):
                self.assertEqual(get_readable_size(size), expected)
