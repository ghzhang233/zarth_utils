import os
import sys
import json
import logging
import platform
import shutil
import stat
import subprocess
from json import JSONDecodeError

import git
import joblib
import numpy as np
import pandas as pd
from tqdm import tqdm

from .config import Config
from .general_utils import get_random_time_stamp, get_datetime
from .logger import logging_info

try:
    import wandb
except ModuleNotFoundError:
    logging.warning("WandB not installed!")
except TypeError:
    logging.warning("WandB not properly installed!")


class Recorder:
    def __init__(self, path_record, config=None, use_git=True, use_wandb=False):
        """
        Initialize the result recorder. The results will be saved in a temporary file defined by path_record.temp.
        To end recording and transfer the temporary files, self.end_recording() must be called.
        :param path_record: the saving path of the recorded results.
        :type path_record: str
        :param config: a record to be initialize with, usually the config in practice
        """
        # Check git state first, before creating any files
        if use_git:
            self._check_git_state()

        self.__ending = False
        self.__record = dict()
        self.use_wandb = use_wandb

        self.path_temp_record = "%s.result.temp" % path_record
        self.path_record = "%s.result" % path_record

        if os.path.exists(self.path_temp_record):
            shutil.move(
                self.path_temp_record,
                self.path_temp_record + ".mv.%s" % get_random_time_stamp(),
            )
        if os.path.exists(self.path_record):
            shutil.move(
                self.path_record, self.path_record + ".mv.%s" % get_random_time_stamp()
            )

        # Keep the temp record file open for the lifetime of the recorder so we
        # do not pay an open()/close() syscall pair per metric. Each write is
        # flushed, so durability matches the previous append-and-close approach.
        self.__record_file = open(self.path_temp_record, "a", encoding="utf-8")

        if config is not None:
            for k in config.keys():
                self.__setitem__("config." + k, config[k])

        self.__setitem__("meta_data.operating_system", platform.system())
        self.__setitem__("meta_data.os_release", platform.release())
        self.__setitem__("meta_data.platform", platform.platform())
        self.__setitem__("meta_data.processor", platform.processor())
        self.__setitem__("meta_data.args", " ".join(sys.argv))
        self.__setitem__("meta_data.run_dir", os.getcwd())
        self.__setitem__("meta_data.start_time", get_datetime())
        if use_git:
            self.__setitem__("meta_data.git_commit", self.__git_commit)

        self.path_requirement = "%s.env" % path_record
        self._export_environment()

    def _check_git_state(self):
        """Assert the repo is clean and stash the commit hash for later recording."""
        repo = git.Repo(path=os.getcwd(), search_parent_directories=True)
        dirty = repo.is_dirty()
        untracked = repo.untracked_files
        if dirty or untracked:
            msgs = []
            if dirty:
                changed = [i.a_path for i in repo.index.diff(None)]
                staged = [i.a_path for i in repo.index.diff("HEAD")]
                msgs.append("Modified files: %s" % (changed + staged))
            if untracked:
                msgs.append("Untracked files: %s" % untracked)
            raise RuntimeError(
                "Git repo is not clean. Commit or stash all changes before running.\n"
                + "\n".join(msgs)
            )
        self.__git_commit = repo.head.object.hexsha

    def _export_environment(self):
        """Export the Python environment actually running this code.

        Detection is anchored on the running interpreter (``sys.prefix`` /
        ``sys.executable``), not the working directory, so the recorded
        environment is always the one that executed the run:

        1. conda: ``sys.prefix`` contains a conda-meta dir -> ``conda env
           export`` of that exact prefix (.yml).
        2. otherwise freeze the interpreter's site-packages (.txt), preferring
           ``uv pip freeze`` (fast, and works in uv venvs that ship without
           pip) over ``pip freeze``. Both are pinned to ``sys.executable`` so a
           stray .venv in the working directory cannot select the wrong env.

        Note: if the project commits its uv.lock / requirements, the exact
        dependency spec is already reproducible from the git commit this
        Recorder records; this freeze additionally captures what was actually
        installed, which can drift from the lock.
        """
        # Move aside existing files from previous runs
        for suffix in (".yml", ".txt"):
            path = self.path_requirement + suffix
            if os.path.exists(path):
                shutil.move(path, path + ".mv.%s" % get_random_time_stamp())

        # 1. conda environment (detected from the running interpreter).
        path_conda = shutil.which("conda")
        if path_conda and os.path.isdir(os.path.join(sys.prefix, "conda-meta")):
            path_yml = self.path_requirement + ".yml"
            try:
                subprocess.run(
                    [
                        path_conda,
                        "env",
                        "export",
                        "--prefix",
                        sys.prefix,
                        "--file",
                        path_yml,
                    ],
                    check=True,
                    capture_output=True,
                )
                self.path_requirement = path_yml
                return
            except (subprocess.CalledProcessError, OSError) as e:
                logging.warning("conda env export failed: %s", e)

        # 2. Freeze the interpreter running this code. Prefer uv (works in
        #    pip-less uv venvs); pin to sys.executable so cwd cannot mislead it.
        path_txt = self.path_requirement + ".txt"
        path_uv = shutil.which("uv")
        freeze_cmds = []
        if path_uv:
            freeze_cmds.append([path_uv, "pip", "freeze", "--python", sys.executable])
        freeze_cmds.append([sys.executable, "-m", "pip", "freeze"])
        for cmd in freeze_cmds:
            try:
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                with open(path_txt, "w", encoding="utf-8") as f:
                    f.write(result.stdout)
                self.path_requirement = path_txt
                return
            except (subprocess.CalledProcessError, OSError) as e:
                logging.warning("%s failed: %s", " ".join(cmd[:2]), e)
        logging.warning("Environment not recorded.")

    def write_record(self, line):
        """
        Add a line to the recorded result file.
        :param line: the content to be write
        :type line: str
        """
        self.__record_file.write(line + "\n")
        self.__record_file.flush()

    def __del__(self):
        # Release the temp file handle even if end_recording() was never called
        # (e.g. the run crashed or errored out mid-way).
        try:
            if not self.__record_file.closed:
                self.__record_file.close()
        except AttributeError:
            pass  # __init__ failed before the handle was opened

    def keys(self):
        return self.__record.keys()

    def __getitem__(self, key):
        """
        Return the item based on the key.
        :param key:
        :type key:
        :return: results[key]
        """
        return self.__record[key]

    def __setitem__(self, key, value):
        """
        Set result[key] = value
        """
        assert not self.__ending
        assert key not in self.__record
        self.__record[key] = value
        self.write_record(json.dumps({key: value}))

    def add(self, key, value, epoch=None, step=None):
        if self.use_wandb:
            wandb.log({key: value}, step=step if step is not None else epoch)
        if step is not None:
            key = "step_%d-%s" % (step, key)
        if epoch is not None:
            key = "epoch_%d-%s" % (epoch, key)
        self.__setitem__(key, value)
        return key, value

    def add_with_logging(self, key, value, msg=None, epoch=None, step=None):
        """
        Add an item to results and also print with logging. The format of logging can be defined.
        :param key: the key
        :param value: the value to be added to the results
        :param msg: the message to the logger, format can be added. e.g. msg="Training set %s=%.4lf."
        :param epoch: current epoch
        :param step: current step
        """
        key, values = self.add(key, value, epoch, step)
        if msg is None:
            logging_info("%s: %s" % (key, str(value)))
        else:
            logging_info(msg % value)

    def update(self, new_record, epoch=None):
        """
        Update the results from new_record.
        """
        for k in new_record.keys():
            self.add(k, new_record[k], epoch)

    def end_recording(self):
        """
        End the recording. This function will remove the .temp suffix of the recording file and add an END signal.
        :return:
        :rtype:
        """
        assert "meta_data.end_time" not in self.keys()
        self.__setitem__("meta_data.end_time", get_datetime())
        self.__ending = True
        self.write_record("\n$END$\n")
        self.__record_file.close()

        shutil.move(self.path_temp_record, self.path_record)
        os.chmod(self.path_record, stat.S_IREAD)

        if self.use_wandb:
            wandb.finish()

    def dump(self, path_dump):
        """
        Dump the result record in the path_dump.
        :param path_dump: the path to dump the result record
        :type path_dump: str
        """
        assert self.__ending
        path_dump = (
            "%s.result" % path_dump if not path_dump.endswith(".result") else path_dump
        )
        assert not os.path.exists(path_dump)
        shutil.copy(self.path_record, path_dump)

    def to_dict(self):
        """
        Return the results as a dict.
        :return: the results
        :rtype: dict
        """
        return self.__record

    def show(self):
        """
        To show the reuslts in logger.
        """
        logging_info(
            "\n%s"
            % json.dumps(
                self.__record, sort_keys=True, indent=4, separators=(",", ": ")
            )
        )


def load_result(path_record, return_type="dict"):
    """
    Load the result based on path_record.
    :param path_record: the path of the record
    :type path_record: str
    :param return_type: "dict" or "dataframe"
    :return: the result and whether the result record is ended
    :rtype: dict, bool
    """
    ret = dict()
    ended = False
    with open(path_record, "r", encoding="utf-8") as fin:
        ret["path"] = path_record
        for line in fin:
            stripped = line.strip()
            if stripped == "$END$":
                ended = True
                break
            if not stripped:
                continue
            ret.update(json.loads(line))
    if return_type == "dataframe":
        ret = pd.DataFrame(pd.Series(ret)).transpose()
    return ret, ended


def collect_results(
    dir_results, collect_condition_func=None, pickled_filename=".pickled_results.jbl"
):
    """
    Collect all the ended results in dir_results.
    :param dir_results: the directory of the reuslts to be collected
    :type dir_results: str
    :param collect_condition_func: function to judge whether collect or not
    :param pickled_filename: filename of the pickled file
    :return: all ended result records
    :rtype: pd.DataFrame
    """
    dir_results = os.path.realpath(os.fspath(dir_results))
    assert os.path.exists(dir_results)
    path_pickled_results = os.path.join(dir_results, pickled_filename)
    if os.path.exists(path_pickled_results):
        data = joblib.load(path_pickled_results)
        already_collected = {os.path.realpath(path) for path in data["path"].values}
    else:
        data = pd.DataFrame()
        already_collected = set()

    to_be_read = []
    for path, dir_list, file_list in os.walk(dir_results):
        for file_name in file_list:
            file_path = os.path.realpath(os.path.join(path, file_name))
            if not os.path.isdir(file_path) and file_path.endswith(".result"):
                if file_path not in already_collected:
                    if collect_condition_func is None or collect_condition_func(
                        file_path
                    ):
                        to_be_read.append(file_path)
    print("Got %d to be read." % len(to_be_read))

    new_records = list()
    for file_path in tqdm(to_be_read):
        try:
            result, ended = load_result(file_path)
            if ended:
                new_records.append(result)
        except JSONDecodeError:
            print("Collection Failed at %s" % file_path)
    print("Got %d new." % len(new_records))

    if new_records:
        new_data = pd.DataFrame(new_records)
        data = pd.concat([data, new_data], axis=0)
        joblib.dump(data, path_pickled_results)
    return data.copy()


def collect_dead_results(dir_results):
    """
    Collect all un-ended results.
    :param dir_results: the directory of the reuslts to be collected
    :type dir_results: str
    :return: all un-ended result records.
    :rtype: pd.DataFrame
    """
    assert os.path.exists(dir_results)
    data = list()
    for path, dir_list, file_list in os.walk(dir_results):
        for file_name in file_list:
            path_file = os.path.join(path, file_name)
            if not os.path.isdir(path_file) and path_file.endswith(".result.temp"):
                result, ended = load_result(os.path.join(path_file))
                if not ended:
                    data.append(pd.DataFrame(pd.Series(result)).transpose())
    if len(data) == 0:
        return None
    data = pd.concat(data, axis=0)
    return data


def get_max_epoch(data):
    data = data.dropna(axis=1, how="all")
    ret = -0x3F3F3F3F
    for c in data.columns:
        if c.startswith("epoch_"):
            try:
                epoch = int(c.split("-")[0].split("_")[1])
            except ValueError:
                continue
            ret = max(ret, epoch)
    return ret


def get_recorded_metrics(data):
    metrics = set()
    for column in data.columns:
        if not column.startswith("epoch_") or "-" not in column:
            continue
        epoch_part, metric = column.split("-", 1)
        try:
            int(epoch_part[len("epoch_") :])
        except ValueError:
            continue
        metrics.add(metric)
    return metrics


def get_trajectory(data, metric, filters=None, max_epoch=None):
    data_filtered = data[filters] if filters is not None else data
    assert len(data_filtered) == 1, "%d Files Located" % len(data_filtered)
    data_filtered = data_filtered.dropna(axis=1)

    x, y = [], []
    for c in data_filtered.columns:
        if not c.startswith("epoch_") or "-" not in c:
            continue
        epoch_part, recorded_metric = c.split("-", 1)
        if recorded_metric == metric:
            epoch = int(epoch_part[len("epoch_") :])
            if max_epoch is not None and epoch > max_epoch:
                continue
            v = data_filtered[c].values[0]
            if (type(v) in [str]) or (not np.isnan(v) and not np.isinf(v)):
                x.append(epoch)
                y.append(v)
            else:
                break

    order = sorted(list(range(len(x))), key=lambda i: x[i])
    x = [x[i] for i in order]
    y = [y[i] for i in order]
    assert x, "No trajectory found for metric %s" % metric
    max_epoch = x[-1] if max_epoch is None else max_epoch
    expected_epochs = list(range(x[0], max_epoch + 1))
    assert x == expected_epochs, "%s != %s" % (x, expected_epochs)
    return x, y


def fill_config_na(data, config_path, prefix="", suffix="", exclude_key=()):
    config = Config(default_config_file=config_path, use_argparse=False)
    for k in config.keys():
        if k not in exclude_key:
            try:
                data[prefix + k + suffix] = data[prefix + k + suffix].fillna(config[k])
            except TypeError:
                print("Unsupported Data Type: ", k)
    return data


def get_informative_columns(data, config_path):
    config = Config(default_config_file=config_path, use_argparse=False)
    config_keys = config.keys()
    columns_diff = []
    for c in config_keys:
        if c in data.columns:
            try:
                v = data[c].values
                if type(v[0]) is list:
                    v = [tuple(vi) for vi in v]
                if len(set(v)) != 1:
                    columns_diff.append(c)
            except TypeError:
                print("Unsupported Data or Contains NaN: ", c)
        else:
            print("Missed Key: ", c)
    return columns_diff


def get_columns_group_by(data, config_path, exclude_key=("exp_name", "random_seed")):
    ret = []
    config = Config(default_config_file=config_path, use_argparse=False)
    for k in config.keys():
        if (
            k not in exclude_key
            and len(set([(tuple(i) if type(i) is list else i) for i in data[k].values]))
            != 1
        ):
            ret.append(k)
    return ret


def remove_duplicate(data, keys=("phase", "exp_name")):
    data = data.drop_duplicates(subset=keys, keep="last")
    return data


def merge_phase(
    data, data_to_merge, merge_on_keys=("exp_name",), suffixes=("", "_eval")
):
    return data.merge(data_to_merge, how="inner", on=merge_on_keys, suffixes=suffixes)


def simple_read_results_pipeline(
    dir_results,
    collect_condition_func=None,
    pickled_filename=".pickled_results.jbl",
    column_filtering_func=lambda c: False,
    columns4show=None,
    columns4group=None,
    path_default_config=None,
):
    all_data = collect_results(dir_results, collect_condition_func, pickled_filename)
    columns = [c for c in all_data.columns if not column_filtering_func(c)]
    filtered_data = all_data[columns]

    if columns4show is None:
        return all_data, filtered_data

    if columns4group is None and path_default_config is not None:
        filtered_data = fill_config_na(filtered_data, path_default_config)
        columns_diff = get_informative_columns(filtered_data, path_default_config)
        columns_diff = [
            c for c in columns_diff if "exp_name" not in c and "random_seed" not in c
        ]
        columns4group = columns_diff

    assert columns4group is not None, "Group Keys Unprovided!"

    if not columns4group:
        grouped_values = {}
        for column in columns4show:
            grouped_values[column] = filtered_data[column].mean()
            grouped_values[column + "_std"] = filtered_data[column].std()
            grouped_values[column + "_count"] = filtered_data[column].count()
        grouped_data = pd.DataFrame([grouped_values])
        return all_data, filtered_data, grouped_data

    grouped_data_mean = pd.DataFrame(
        filtered_data[columns4group + columns4show].groupby(by=columns4group).mean()
    ).reset_index()
    grouped_data_std = pd.DataFrame(
        filtered_data[columns4group + columns4show].groupby(by=columns4group).std()
    ).reset_index()
    grouped_data_count = pd.DataFrame(
        filtered_data[columns4group + columns4show].groupby(by=columns4group).count()
    ).reset_index()

    grouped_data = merge_phase(
        grouped_data_mean,
        grouped_data_std,
        merge_on_keys=columns4group,
        suffixes=("", "_std"),
    )
    grouped_data = merge_phase(
        grouped_data,
        grouped_data_count,
        merge_on_keys=columns4group,
        suffixes=("", "_count"),
    )

    columns4show_sorted = list(
        np.concatenate([[c, c + "_std", c + "_count"] for c in columns4show], axis=0)
    )

    grouped_data = grouped_data[columns4group + columns4show_sorted]
    grouped_data = grouped_data.sort_values(by=columns4show)

    return all_data, filtered_data, grouped_data
