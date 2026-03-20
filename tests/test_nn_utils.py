import numpy as np
from unittest import TestCase

from zarth_utils.nn_utils import (
    set_random_seed,
    to_categorical,
    random_split,
    get_all_paths,
    EarlyStoppingManager,
)


class TestSetRandomSeed(TestCase):
    def test_reproducibility(self):
        set_random_seed(42, no_tf=True)
        a = np.random.rand(5)
        set_random_seed(42, no_tf=True)
        b = np.random.rand(5)
        np.testing.assert_array_equal(a, b)

    def test_different_seeds(self):
        set_random_seed(42, no_tf=True)
        a = np.random.rand(5)
        set_random_seed(99, no_tf=True)
        b = np.random.rand(5)
        self.assertFalse(np.array_equal(a, b))


class TestToCategorical(TestCase):
    def test_basic(self):
        result = to_categorical([0, 1, 2], num_classes=3)
        expected = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype="float32")
        np.testing.assert_array_equal(result, expected)

    def test_auto_num_classes(self):
        result = to_categorical([0, 1, 2])
        self.assertEqual(result.shape, (3, 3))

    def test_single_class(self):
        result = to_categorical([0, 0, 0], num_classes=2)
        expected = np.array([[1, 0], [1, 0], [1, 0]], dtype="float32")
        np.testing.assert_array_equal(result, expected)


class TestRandomSplit(TestCase):
    def test_basic_split(self):
        splits = random_split(100, ratio=(0.8, 0.1, 0.1))
        self.assertEqual(len(splits), 3)
        total = sum(len(s) for s in splits)
        self.assertEqual(total, 100)

    def test_no_overlap(self):
        splits = random_split(100, ratio=(0.8, 0.1, 0.1))
        all_indices = np.concatenate(splits)
        self.assertEqual(len(np.unique(all_indices)), 100)

    def test_last_split_gets_remainder(self):
        """The last split should include all remaining elements."""
        splits = random_split(10, ratio=(0.7, 0.2, 0.1))
        total = sum(len(s) for s in splits)
        self.assertEqual(total, 10)

    def test_reproducibility(self):
        a = random_split(100, seed=42)
        b = random_split(100, seed=42)
        for sa, sb in zip(a, b):
            np.testing.assert_array_equal(sa, sb)

    def test_float_precision(self):
        """Should not crash with float precision issues like sum(0.8, 0.1, 0.1)."""
        splits = random_split(100, ratio=(0.8, 0.1, 0.1))
        self.assertEqual(len(splits), 3)


class TestGetAllPaths(TestCase):
    def test_returns_expected_keys(self):
        import tempfile, shutil
        tmpdir = tempfile.mkdtemp()
        try:
            paths = get_all_paths(tmpdir)
            self.assertIn("path_record", paths)
            self.assertIn("path_config", paths)
            self.assertIn("path_log", paths)
            self.assertIn("path_best_ckpt", paths)
            self.assertIn("path_ckpt", paths)
        finally:
            shutil.rmtree(tmpdir)

    def test_creates_directory(self):
        import tempfile, os, shutil
        tmpdir = tempfile.mkdtemp()
        new_dir = os.path.join(tmpdir, "new_exp")
        try:
            get_all_paths(new_dir)
            self.assertTrue(os.path.isdir(new_dir))
        finally:
            shutil.rmtree(tmpdir)


class TestEarlyStoppingManager(TestCase):
    def test_get_best_score_greater_is_better(self):
        import tempfile
        manager = EarlyStoppingManager(
            path_best_ckpt=tempfile.mktemp(),
            max_no_improvement=3,
            greater_is_better=True,
        )
        # best_score starts at -inf, after we call it with a score,
        # best_score = score * sign = score * 1
        # get_best_score should return best_score * sign = score
        manager.best_score = 0.95  # stored as score * sign(1) = 0.95
        self.assertAlmostEqual(manager.get_best_score(), 0.95)

    def test_get_best_score_less_is_better(self):
        import tempfile
        manager = EarlyStoppingManager(
            path_best_ckpt=tempfile.mktemp(),
            max_no_improvement=3,
            greater_is_better=False,
        )
        # sign = -1, so best_score = score * (-1)
        # If score was 0.3, best_score = -0.3
        # get_best_score should return best_score * (-1) = 0.3
        manager.best_score = -0.3  # stored as 0.3 * (-1)
        self.assertAlmostEqual(manager.get_best_score(), 0.3)
