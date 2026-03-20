import time
from unittest import TestCase

from zarth_utils.timer import Timer


class TestTimer(TestCase):
    def test_basic_timing(self):
        t = Timer()
        t.start()
        time.sleep(0.05)
        duration = t.get_last_duration()
        self.assertGreater(duration, 0.04)
        self.assertLess(duration, 0.5)

    def test_cumulative(self):
        t = Timer()
        t.start()
        time.sleep(0.05)
        t.end()
        t.start()
        time.sleep(0.05)
        t.end()
        self.assertGreater(t.get_cumulative_duration(), 0.08)

    def test_clear(self):
        t = Timer()
        t.start()
        time.sleep(0.05)
        t.end()
        t.clear()
        self.assertEqual(t.cumulative_duration, 0)
        self.assertEqual(t.last_duration, 0)

    def test_start_again(self):
        t = Timer()
        t.start()
        time.sleep(0.05)
        d = t.get_last_duration(start_again=True)
        self.assertGreater(d, 0)
        # Timer should be running again
        time.sleep(0.05)
        d2 = t.get_last_duration()
        self.assertGreater(d2, 0)
