import os
import json
import tempfile
import shutil
from unittest import TestCase

from zarth_utils.recorder import Recorder, load_result, collect_dead_results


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


class TestGitRecording(TestCase):
    def test_git_state_recorded(self):
        """When use_git=True in a git repo, git state should be recorded."""
        tmpdir = tempfile.mkdtemp()
        try:
            import git
            # Create a temporary git repo
            repo = git.Repo.init(tmpdir)
            # Create a file and commit it
            test_file = os.path.join(tmpdir, "test.txt")
            with open(test_file, "w") as f:
                f.write("hello")
            repo.index.add(["test.txt"])
            repo.index.commit("initial commit")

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
            self.assertFalse(result["meta_data.git_is_dirty"])
            # The recorder's own temp file may appear as untracked
            self.assertIsInstance(result["meta_data.git_untracked_files"], list)
        finally:
            shutil.rmtree(tmpdir)

    def test_git_dirty_state(self):
        """Dirty repo should be recorded (not crash)."""
        tmpdir = tempfile.mkdtemp()
        try:
            import git
            repo = git.Repo.init(tmpdir)
            test_file = os.path.join(tmpdir, "test.txt")
            with open(test_file, "w") as f:
                f.write("hello")
            repo.index.add(["test.txt"])
            repo.index.commit("initial commit")

            # Make the repo dirty
            with open(test_file, "w") as f:
                f.write("modified")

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
            self.assertTrue(result["meta_data.git_is_dirty"])
            self.assertIn("meta_data.git_diff", result)
            self.assertIn("meta_data.git_changed_files", result)
        finally:
            shutil.rmtree(tmpdir)

    def test_git_untracked_files(self):
        """Untracked files should be recorded."""
        tmpdir = tempfile.mkdtemp()
        try:
            import git
            repo = git.Repo.init(tmpdir)
            test_file = os.path.join(tmpdir, "test.txt")
            with open(test_file, "w") as f:
                f.write("hello")
            repo.index.add(["test.txt"])
            repo.index.commit("initial commit")

            # Create an untracked file
            with open(os.path.join(tmpdir, "new_file.py"), "w") as f:
                f.write("# new")

            path_record = os.path.join(tmpdir, "test_run")
            old_cwd = os.getcwd()
            os.chdir(tmpdir)
            try:
                recorder = Recorder(path_record, use_git=True)
                recorder.end_recording()
            finally:
                os.chdir(old_cwd)

            result, _ = load_result(path_record + ".result")
            self.assertFalse(result["meta_data.git_is_dirty"])
            self.assertIn("new_file.py", result["meta_data.git_untracked_files"])
        finally:
            shutil.rmtree(tmpdir)
