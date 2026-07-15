import os
import json
import tempfile
import shutil
from unittest import TestCase

import pandas as pd

from zarth_utils.recorder import (
    Recorder,
    collect_dead_results,
    collect_results,
    get_recorded_metrics,
    get_trajectory,
    load_result,
    simple_read_results_pipeline,
)


class TestRecorder(TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.path_record = os.path.join(self.tmpdir, "test_run")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_basic_recording(self):
        recorder = Recorder(self.path_record, use_git=False)
        recorder.add("train_loss", 0.5)
        recorder.add("val_acc", 0.9)
        recorder.end_recording()

        # Result file should exist and be read-only
        path_result = self.path_record + ".result"
        self.assertTrue(os.path.exists(path_result))

        result, ended = load_result(path_result)
        self.assertTrue(ended)
        self.assertEqual(result["train_loss"], 0.5)
        self.assertEqual(result["val_acc"], 0.9)

    def test_metadata_recorded(self):
        recorder = Recorder(self.path_record, use_git=False)
        recorder.end_recording()

        result, ended = load_result(self.path_record + ".result")
        self.assertTrue(ended)
        self.assertIn("meta_data.operating_system", result)
        self.assertIn("meta_data.start_time", result)
        self.assertIn("meta_data.end_time", result)
        self.assertIn("meta_data.args", result)
        self.assertIn("meta_data.run_dir", result)

    def test_add_with_epoch(self):
        recorder = Recorder(self.path_record, use_git=False)
        recorder.add("loss", 0.3, epoch=1)
        recorder.add("loss", 0.2, epoch=2)
        recorder.end_recording()

        result, _ = load_result(self.path_record + ".result")
        self.assertEqual(result["epoch_1-loss"], 0.3)
        self.assertEqual(result["epoch_2-loss"], 0.2)

    def test_add_with_step(self):
        recorder = Recorder(self.path_record, use_git=False)
        recorder.add("loss", 0.4, step=100)
        recorder.end_recording()

        result, _ = load_result(self.path_record + ".result")
        self.assertEqual(result["step_100-loss"], 0.4)

    def test_config_recorded(self):
        from zarth_utils.config import Config

        config = Config(
            default_config_dict={"lr": 0.01, "epochs": 10},
            use_argparse=False,
        )
        recorder = Recorder(self.path_record, config=config, use_git=False)
        recorder.end_recording()

        result, _ = load_result(self.path_record + ".result")
        self.assertEqual(result["config.lr"], 0.01)
        self.assertEqual(result["config.epochs"], 10)

    def test_duplicate_key_raises(self):
        recorder = Recorder(self.path_record, use_git=False)
        recorder.add("x", 1)
        with self.assertRaises(AssertionError):
            recorder.add("x", 2)

    def test_add_after_end_raises(self):
        recorder = Recorder(self.path_record, use_git=False)
        recorder.end_recording()
        with self.assertRaises(AssertionError):
            recorder.add("x", 1)

    def test_existing_record_moved(self):
        """If a .result file already exists, it should be moved aside."""
        # Create a first recording
        recorder1 = Recorder(self.path_record, use_git=False)
        recorder1.end_recording()
        self.assertTrue(os.path.exists(self.path_record + ".result"))

        # Create a second recording with the same path
        recorder2 = Recorder(self.path_record, use_git=False)
        recorder2.end_recording()
        self.assertTrue(os.path.exists(self.path_record + ".result"))

        # The old one should have been moved to a .mv.* file
        moved_files = [f for f in os.listdir(self.tmpdir) if ".mv." in f]
        self.assertGreater(len(moved_files), 0)


class TestLoadResult(TestCase):
    def test_load_unfinished(self):
        tmpdir = tempfile.mkdtemp()
        try:
            path = os.path.join(tmpdir, "unfinished.result")
            with open(path, "w") as f:
                f.write(json.dumps({"x": 1}) + "\n")
                f.write(json.dumps({"y": 2}) + "\n")
            result, ended = load_result(path)
            self.assertFalse(ended)
            self.assertEqual(result["x"], 1)
            self.assertEqual(result["y"], 2)
        finally:
            shutil.rmtree(tmpdir)


class TestCollectDeadResults(TestCase):
    def test_empty_directory(self):
        tmpdir = tempfile.mkdtemp()
        try:
            result = collect_dead_results(tmpdir)
            self.assertIsNone(result)
        finally:
            shutil.rmtree(tmpdir)

    def test_no_dead_results(self):
        tmpdir = tempfile.mkdtemp()
        try:
            # Create a finished result (not .temp)
            path = os.path.join(tmpdir, "finished.result")
            with open(path, "w") as f:
                f.write(json.dumps({"x": 1}) + "\n")
                f.write("\n$END$\n")
            result = collect_dead_results(tmpdir)
            self.assertIsNone(result)
        finally:
            shutil.rmtree(tmpdir)


class TestCollectResults(TestCase):
    def test_relative_and_absolute_paths_do_not_duplicate_records(self):
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmpdir:
            path = os.path.join(tmpdir, "run.result")
            with open(path, "w", encoding="utf-8") as fout:
                fout.write(json.dumps({"score": 1.0}) + "\n")
                fout.write("$END$\n")

            relative_dir = os.path.relpath(tmpdir)
            first = collect_results(relative_dir)
            second = collect_results(os.path.abspath(tmpdir))

            self.assertEqual(len(first), 1)
            self.assertEqual(len(second), 1)
            self.assertEqual(second.iloc[0]["path"], os.path.realpath(path))


class TestGetTrajectory(TestCase):
    def test_accepts_zero_based_epochs(self):
        data = pd.DataFrame(
            {"epoch_0-loss": [3.0], "epoch_1-loss": [2.0], "epoch_2-loss": [1.0]}
        )
        self.assertEqual(get_trajectory(data, "loss"), ([0, 1, 2], [3.0, 2.0, 1.0]))

    def test_accepts_one_based_epochs(self):
        data = pd.DataFrame(
            {"epoch_1-loss": [3.0], "epoch_2-loss": [2.0], "epoch_3-loss": [1.0]}
        )
        self.assertEqual(get_trajectory(data, "loss"), ([1, 2, 3], [3.0, 2.0, 1.0]))

    def test_rejects_gaps(self):
        data = pd.DataFrame({"epoch_1-loss": [3.0], "epoch_3-loss": [1.0]})
        with self.assertRaises(AssertionError):
            get_trajectory(data, "loss")

    def test_ignores_later_epochs_from_other_metrics(self):
        data = pd.DataFrame(
            {
                "epoch_0-loss": [3.0],
                "epoch_1-loss": [2.0],
                "epoch_2-loss": [1.0],
                "epoch_0-accuracy": [0.4],
                "epoch_1-accuracy": [0.5],
                "epoch_2-accuracy": [0.6],
                "epoch_3-accuracy": [0.7],
            }
        )
        self.assertEqual(get_trajectory(data, "loss"), ([0, 1, 2], [3.0, 2.0, 1.0]))

    def test_does_not_match_hyphenated_metric_suffix(self):
        data = pd.DataFrame(
            {
                "epoch_0-loss": [3.0],
                "epoch_1-loss": [2.0],
                "epoch_0-validation-loss": [1.5],
                "epoch_1-validation-loss": [1.0],
            }
        )
        self.assertEqual(get_trajectory(data, "loss"), ([0, 1], [3.0, 2.0]))


class TestGetRecordedMetrics(TestCase):
    def test_supports_one_based_epochs_and_hyphenated_names(self):
        data = pd.DataFrame({"epoch_1-loss": [2.0], "epoch_2-validation-loss": [1.0]})
        self.assertEqual(get_recorded_metrics(data), {"loss", "validation-loss"})


class TestSimpleReadResultsPipeline(TestCase):
    def test_aggregates_without_group_columns(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            for index, score in enumerate((1.0, 3.0)):
                path = os.path.join(tmpdir, "%d.result" % index)
                with open(path, "w", encoding="utf-8") as fout:
                    fout.write(json.dumps({"score": score}) + "\n")
                    fout.write("$END$\n")

            _, _, grouped = simple_read_results_pipeline(
                tmpdir, columns4show=["score"], columns4group=[]
            )

            self.assertEqual(len(grouped), 1)
            self.assertEqual(grouped.iloc[0]["score"], 2.0)
            self.assertEqual(grouped.iloc[0]["score_count"], 2)


class TestGitRecording(TestCase):
    def _make_clean_repo(self):
        """Create a temp dir with a clean git repo and return (tmpdir, repo)."""
        tmpdir = tempfile.mkdtemp()
        import git

        repo = git.Repo.init(tmpdir)
        test_file = os.path.join(tmpdir, "test.txt")
        with open(test_file, "w") as f:
            f.write("hello")
        repo.index.add(["test.txt"])
        repo.index.commit("initial commit")
        return tmpdir, repo

    def test_clean_repo_records_commit(self):
        """Clean repo should record commit hash."""
        tmpdir, repo = self._make_clean_repo()
        try:
            path_record = os.path.join(tmpdir, "test_run")
            old_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                recorder = Recorder(path_record, use_git=True)
                recorder.end_recording()
            finally:
                os.chdir(old_cwd)

            result, _ = load_result(path_record + ".result")
            self.assertIn("meta_data.git_commit", result)
            self.assertEqual(result["meta_data.git_commit"], repo.head.object.hexsha)
        finally:
            shutil.rmtree(tmpdir)

    def test_dirty_repo_raises(self):
        """Dirty repo (modified tracked files) should raise RuntimeError."""
        tmpdir, repo = self._make_clean_repo()
        try:
            # Make it dirty
            with open(os.path.join(tmpdir, "test.txt"), "w") as f:
                f.write("modified")

            path_record = os.path.join(tmpdir, "test_run")
            old_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                with self.assertRaises(RuntimeError) as ctx:
                    Recorder(path_record, use_git=True)
                self.assertIn("not clean", str(ctx.exception))
                self.assertIn("Modified files", str(ctx.exception))
            finally:
                os.chdir(old_cwd)
        finally:
            shutil.rmtree(tmpdir)

    def test_untracked_files_raises(self):
        """Untracked files should raise RuntimeError."""
        tmpdir, repo = self._make_clean_repo()
        try:
            with open(os.path.join(tmpdir, "new_file.py"), "w") as f:
                f.write("# new")

            path_record = os.path.join(tmpdir, "test_run")
            old_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                with self.assertRaises(RuntimeError) as ctx:
                    Recorder(path_record, use_git=True)
                self.assertIn("not clean", str(ctx.exception))
                self.assertIn("Untracked files", str(ctx.exception))
            finally:
                os.chdir(old_cwd)
        finally:
            shutil.rmtree(tmpdir)

    def test_use_git_false_skips_check(self):
        """use_git=False should skip git checks entirely."""
        tmpdir, repo = self._make_clean_repo()
        try:
            # Make it dirty
            with open(os.path.join(tmpdir, "test.txt"), "w") as f:
                f.write("modified")

            path_record = os.path.join(tmpdir, "test_run")
            old_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                # Should not raise
                recorder = Recorder(path_record, use_git=False)
                recorder.end_recording()
            finally:
                os.chdir(old_cwd)

            result, _ = load_result(path_record + ".result")
            self.assertNotIn("meta_data.git_commit", result)
        finally:
            shutil.rmtree(tmpdir)
