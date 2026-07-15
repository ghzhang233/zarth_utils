import os
import json
import argparse
import logging

import yaml

from .general_utils import get_random_time_stamp, makedir_if_not_exist
from .logger import logging_info

try:
    import wandb
except ModuleNotFoundError:
    logging.warning("WandB not installed!")
except TypeError:
    logging.warning("WandB not properly installed!")

dir_configs = os.path.join(os.getcwd(), "configs")


def smart_load(path_file):
    with open(path_file, "r", encoding="utf-8") as f:
        if path_file.endswith("yaml") or path_file.endswith("yml"):
            return yaml.safe_load(f)
        else:
            if not path_file.endswith("json"):
                logging.warning(
                    "Un-identified file type. It will be processed as json by default."
                )
            return json.load(f)


class NestedDict(dict):
    def __init__(self, *args, **kwargs):
        """
        Every element could be visited by either attribute or dict manner.

        Examples:
            >>> a = NestedDict()
            >>> a["b"]["c"] = 1
            >>> a.b.c
            1
            >>> a.b.d = 2
            >>> a["b"]["d"]
            2
        """
        super(NestedDict, self).__init__(*args, **kwargs)
        for k in dict.keys(self):
            v = dict.__getitem__(self, k)
            if type(v) is dict:
                dict.__setitem__(self, k, NestedDict(v))

    def __getattr__(self, item):
        try:
            return self[item]
        except KeyError:
            # getattr / hasattr / deepcopy / pickle expect AttributeError, not
            # KeyError, for missing attributes.
            raise AttributeError(item)

    def __getstate__(self):
        return self

    def __setattr__(self, key, value):
        self[key] = value

    def __getitem__(self, key):
        ret = self
        for k in key.split("."):
            ret = dict.__getitem__(ret, k)
        return ret

    def __setitem__(self, key, value):
        key_list = key.split(".")
        cur = self
        for i in range(len(key_list)):
            key = key_list[i]
            if i == len(key_list) - 1:
                # Convert plain dicts to NestedDict on assignment (mirrors what
                # __init__ does), so nested attribute access keeps working.
                if type(value) is dict:
                    value = NestedDict(value)
                dict.__setitem__(cur, key, value)
            else:
                if key in dict.keys(cur):
                    assert type(dict.__getitem__(cur, key)) is NestedDict
                else:
                    dict.__setitem__(cur, key, NestedDict())
                cur = dict.__getitem__(cur, key)

    def update(self, new_dict, prefix=None):
        for k in new_dict:
            key = ".".join([prefix, k]) if prefix is not None else k
            value = new_dict[k]
            if type(value) is dict or type(value) is NestedDict:
                if value:
                    self.update(value, prefix=key)
                else:
                    # Recursing into an empty mapping would otherwise discard
                    # the key entirely.
                    self[key] = NestedDict()
            else:
                self[key] = value

    def keys(self, cur=None, prefix=None):
        if cur is None:
            cur = self

        ret = []
        for k in dict.keys(cur):
            v = cur[k]
            new_prefix = ".".join([prefix, k]) if prefix is not None else k
            if type(v) is dict or type(v) is NestedDict:
                ret += self.keys(cur=v, prefix=new_prefix)
            else:
                ret.append(new_prefix)
        return ret

    def get(self, item, default_value=None):
        try:
            return self[item]
        except KeyError:
            return default_value

    def show(self):
        """
        Show all the configs in logging. If get_logger is used before, then the outputs will also be in the log file.
        """
        logging_info(
            "\n%s" % json.dumps(self, sort_keys=True, indent=4, separators=(",", ": "))
        )

    def to_dict(self):
        """
        Return the config as a plain (nested) dict, so consumers get standard
        dict semantics rather than the flattened-dotted-key behavior of
        NestedDict.keys()/get().
        :return: config dict
        :rtype: dict
        """
        ret = dict()
        for k in dict.keys(self):
            v = dict.__getitem__(self, k)
            ret[k] = v.to_dict() if type(v) is NestedDict else v
        return ret

    def dump(self, path_dump=None):
        """
        Dump the config in the path_dump.
        :param path_dump: the path to dump the config
        :type path_dump: str
        """
        if path_dump is None:
            makedir_if_not_exist(dir_configs)
            path_dump = os.path.join(dir_configs, "%s.json" % get_random_time_stamp())
        path_dump = (
            "%s.json" % path_dump if not path_dump.endswith(".json") else path_dump
        )
        assert not os.path.exists(path_dump)
        with open(path_dump, "w", encoding="utf-8") as fout:
            json.dump(self, fout)


class Config(NestedDict):
    def __init__(
        self,
        default_config_file=None,
        default_config_dict=None,
        use_argparse=True,
        use_wandb=False,
    ):
        """
        Initialize the config. Note that either default_config_dict or default_config_file in json format must be
        provided! The keys will be transferred to argument names, and the type will be automatically detected. The
        priority is ``the user specified parameter (if the use_argparse is True)'' > ``user specified config file (if
        the use_argparse is True)'' > ``default config dict'' > ``default config file''.

        Examples:
        default_config_dict = {"lr": 0.01, "optimizer": "sgd", "num_epoch": 30, "use_early_stop": False}
        Then the following corresponding arguments will be added in this function if use_argparse is True:
        parser.add_argument("--lr", type=float)
        parser.add_argument("--optimizer", type=str)
        parser.add_argument("--num_epoch", type=int)
        parser.add_argument("--use_early_stop", action="store_true", default=False)
        parser.add_argument("--no-use_early_stop", dest="use_early_stop", action="store_false")

        :param default_config_dict: the default config dict
        :type default_config_dict: dict
        :param default_config_file: the default config file path
        :type default_config_file: str
        :param use_argparse: whether use argparse to parse the config
        :type use_argparse: bool
        :param use_wandb: whether init wandb with parent directory as project name and exp_name as run name
        :type use_wandb: bool
        """
        super(Config, self).__init__()

        # load from default config file
        if default_config_dict is None and default_config_file is None:
            if os.path.exists(os.path.join(os.getcwd(), "default_config.json")):
                default_config_file = os.path.join(os.getcwd(), "default_config.json")
            else:
                logging.error(
                    "Either default_config_file or default_config_dict must be provided!"
                )
                raise NotImplementedError

        if default_config_file is not None:
            self.update(smart_load(default_config_file))
        if default_config_dict is not None:
            self.update(default_config_dict)

        # transform the param terms into argparse
        if use_argparse:
            parser = argparse.ArgumentParser()
            parser.add_argument("--config_file", type=str, default=None)
            # add argument parser
            for name_param in self.keys():
                value_param = self[name_param]
                if type(value_param) is bool:
                    parser.add_argument(
                        "--%s" % name_param, action="store_true", default=None
                    )
                    parser.add_argument(
                        "--no-%s" % name_param,
                        dest="%s" % name_param,
                        action="store_false",
                        default=None,
                    )
                elif type(value_param) is list:
                    elem_type = type(value_param[0]) if len(value_param) > 0 else str
                    parser.add_argument(
                        "--%s" % name_param,
                        type=elem_type,
                        nargs="+",
                        default=None,
                    )
                else:
                    parser.add_argument(
                        "--%s" % name_param, type=type(value_param), default=None
                    )
            args = parser.parse_args()

            updated_parameters = dict()
            args_dict = vars(args)
            for k in vars(args):
                if k != "config_file" and args_dict[k] is not None:
                    updated_parameters[k] = args_dict[k]

            if args.config_file is not None:
                self.update(smart_load(args.config_file))

            self.update(updated_parameters)

        if use_wandb:
            wandb.login()
            wandb.init(
                project=os.path.split(os.getcwd())[-1],
                name=self["exp_name"],
                config=self.to_dict(),
            )


def get_parser():
    """
    Get a simple parser for argparse, which already contains the config_file argument.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--config_file", type=str, default=None)
    return parser


def parser2config(parser):
    """
    Parse the arguments from parser into a config.
    """
    return args2config(parser.parse_args())


def args2config(args):
    """
    Parse the arguments from args into a config.
    """
    args_dict = vars(args)
    return Config(default_config_dict=args_dict, use_argparse=False)


def are_configs_same(config_a, config_b, ignored_keys=("load_epoch",)):
    """
    Judge whether two configs are the same.

    :param config_a: the first config
    :param config_b: the second config
    :param ignored_keys: keys that will be ignored when comparing
    :return: True if the two configs are the same, otherwise False
    """

    def flatten(config, prefix=None):
        ret = {}
        raw_keys = list(dict.keys(config))
        if not raw_keys and prefix is not None:
            # Keep an explicit empty mapping distinguishable from a missing key.
            ret[prefix] = {}
            return ret
        for key in raw_keys:
            value = dict.__getitem__(config, key)
            path = ".".join([prefix, key]) if prefix is not None else key
            if isinstance(value, dict):
                ret.update(flatten(value, path))
            else:
                ret[path] = value
        return ret

    values_a = flatten(config_a)
    values_b = flatten(config_b)

    # config_file is metadata (a path) and ignored_keys are ignored by design;
    # exclude both from the key-set comparison and the value comparison.
    ignored = set(ignored_keys) | {"config_file"}
    keys_a = set(values_a) - ignored
    keys_b = set(values_b) - ignored

    if keys_a != keys_b:
        logging.error(
            "Different config keys: %d (Existing) : %d (New)! Symmetric diff: %s"
            % (len(keys_a), len(keys_b), keys_a ^ keys_b)
        )
        return False

    for i in keys_a:
        _ai = tuple(values_a[i]) if type(values_a[i]) is list else values_a[i]
        _bi = tuple(values_b[i]) if type(values_b[i]) is list else values_b[i]
        if _ai != _bi:
            logging.error(
                "Mismatch in %s: %s (Existing) - %s (New)"
                % (str(i), str(values_a[i]), str(values_b[i]))
            )
            return False

    return True
