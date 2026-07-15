import os
import tempfile
import shutil
from unittest import TestCase

from zarth_utils.general_utils import (
    get_random_time_stamp,
    get_datetime,
    makedir_if_not_exist,
)


class TestGetRandomTimeStamp(TestCase):
    def test_format(self):
        stamp = get_random_time_stamp()
        # Should match "{3-digit-int}-{YYYY.MM.DD-HH.MM.SS}"
        pattern = r"^\d{3}-\d{4}\.\d{2}\.\d{2}-\d{2}\.\d{2}\.\d{2}$"
        self.assertRegex(stamp, pattern)

    def test_uniqueness(self):
        stamps = {get_random_time_stamp() for _ in range(10)}
        # With random 3-digit prefix, collisions within the same second are unlikely
        self.assertGreater(len(stamps), 1)


class TestGetDatetime(TestCase):
    def test_format(self):
        dt = get_datetime()
        pattern = r"^\d{4}\.\d{2}\.\d{2}-\d{2}\.\d{2}\.\d{2}$"
        self.assertRegex(dt, pattern)


class TestMakedirIfNotExist(TestCase):
    def test_creates_directory(self):
        tmpdir = tempfile.mkdtemp()
        try:
            new_dir = os.path.join(tmpdir, "a", "b", "c")
            self.assertFalse(os.path.exists(new_dir))
            makedir_if_not_exist(new_dir)
            self.assertTrue(os.path.isdir(new_dir))
        finally:
            shutil.rmtree(tmpdir)

    def test_existing_directory(self):
        tmpdir = tempfile.mkdtemp()
        try:
            makedir_if_not_exist(tmpdir)  # should not raise
            self.assertTrue(os.path.isdir(tmpdir))
        finally:
            shutil.rmtree(tmpdir)
