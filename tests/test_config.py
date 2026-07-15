import os
import tempfile
from unittest import TestCase

from zarth_utils.config import Config, NestedDict, are_configs_same


class TestNestedDict(TestCase):
    def test_basic_access(self):
        config = Config(
            default_config_dict={"a": "a", "b": {"c": "c", "d": "d", "e": {"f": "f"}}},
            use_argparse=False,
        )
        config.a = "A"
        config["b.c"] = "X"
        config.b.c = "Y"
        config.b["c"] = "C"
        config["b"]["d"] = "D"
        config["b"].e["f"] = "F"
        self.assertEqual(config.a, "A")
        self.assertEqual(config.b.c, "C")
        self.assertEqual(config.b.d, "D")
        self.assertEqual(config.b.e.f, "F")
        self.assertEqual(config["a"], "A")
        self.assertEqual(config["b"]["c"], "C")
        self.assertEqual(config["b"]["d"], "D")
        self.assertEqual(config["b"]["e"]["f"], "F")
        self.assertEqual(config.get("a"), "A")
        self.assertEqual(config.get("b.c"), "C")
        self.assertEqual(config.get("b.d"), "D")
        self.assertEqual(config.get("b.e.f"), "F")
        self.assertEqual(config["b"].e["f"], "F")
        self.assertEqual(config.b.e["f"], "F")
        self.assertEqual(config.b["e"].f, "F")

    def test_nested_dict_init_converts_dicts(self):
        """NestedDict.__init__ should convert nested plain dicts to NestedDict."""
        nd = NestedDict({"a": {"b": 1}})
        self.assertIsInstance(dict.__getitem__(nd, "a"), NestedDict)
        self.assertEqual(nd["a.b"], 1)
        self.assertEqual(nd.a.b, 1)

    def test_nested_dict_deep_init(self):
        """Deeply nested plain dicts should also be converted."""
        nd = NestedDict({"x": {"y": {"z": 42}}})
        self.assertIsInstance(dict.__getitem__(nd, "x"), NestedDict)
        self.assertIsInstance(
            dict.__getitem__(dict.__getitem__(nd, "x"), "y"), NestedDict
        )
        self.assertEqual(nd.x.y.z, 42)

    def test_get_missing_key(self):
        nd = NestedDict({"a": 1})
        self.assertIsNone(nd.get("b"))
        self.assertEqual(nd.get("b", 42), 42)

    def test_keys_flat(self):
        nd = NestedDict({"a": 1, "b": 2})
        self.assertEqual(sorted(nd.keys()), ["a", "b"])

    def test_keys_nested(self):
        nd = NestedDict({"a": 1, "b": {"c": 2, "d": {"e": 3}}})
        self.assertEqual(sorted(nd.keys()), ["a", "b.c", "b.d.e"])

    def test_update_nested(self):
        nd = NestedDict({"a": 1})
        nd.update({"b": {"c": 2}})
        self.assertEqual(nd.b.c, 2)
        self.assertEqual(nd["b.c"], 2)

    def test_update_preserves_empty_nested_dict(self):
        nd = NestedDict()
        nd.update({"section": {}})
        self.assertIsInstance(nd.section, NestedDict)
        self.assertEqual(nd.to_dict(), {"section": {}})


class TestConfig(TestCase):
    def test_config_defaults(self):
        config = Config(
            default_config_dict={"lr": 0.01, "name": "test", "flag": True},
            use_argparse=False,
        )
        self.assertEqual(config.lr, 0.01)
        self.assertEqual(config.name, "test")
        self.assertTrue(config.flag)

    def test_config_empty_list(self):
        """Empty list default should not crash."""
        config = Config(
            default_config_dict={"layers": []},
            use_argparse=False,
        )
        self.assertEqual(config.layers, [])

    def test_config_dump_and_load(self, tmp_path=None):
        config = Config(
            default_config_dict={"a": 1, "b": {"c": "hello"}},
            use_argparse=False,
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "test_config")
            config.dump(path)
            # Should create a .json file
            self.assertTrue(os.path.exists(path + ".json"))


class TestAreConfigsSame(TestCase):
    def test_same_configs(self):
        a = Config(default_config_dict={"x": 1, "y": "hello"}, use_argparse=False)
        b = Config(default_config_dict={"x": 1, "y": "hello"}, use_argparse=False)
        self.assertTrue(are_configs_same(a, b))

    def test_different_configs(self):
        a = Config(default_config_dict={"x": 1, "y": "hello"}, use_argparse=False)
        b = Config(default_config_dict={"x": 2, "y": "hello"}, use_argparse=False)
        self.assertFalse(are_configs_same(a, b))

    def test_extra_config_file_key(self):
        """One config having an extra 'config_file' key should still be considered same."""
        a = Config(
            default_config_dict={"x": 1, "config_file": "f.json"}, use_argparse=False
        )
        b = Config(default_config_dict={"x": 1}, use_argparse=False)
        self.assertTrue(are_configs_same(a, b))

    def test_ignored_keys(self):
        a = Config(default_config_dict={"x": 1, "load_epoch": 5}, use_argparse=False)
        b = Config(default_config_dict={"x": 1, "load_epoch": 10}, use_argparse=False)
        self.assertTrue(are_configs_same(a, b))

    def test_too_many_extra_keys(self):
        a = Config(default_config_dict={"x": 1, "y": 2, "z": 3}, use_argparse=False)
        b = Config(default_config_dict={"x": 1}, use_argparse=False)
        self.assertFalse(are_configs_same(a, b))

    def test_nested_configs(self):
        a = Config(default_config_dict={"p": {"q": 1, "r": 2}}, use_argparse=False)
        b = Config(default_config_dict={"p": {"q": 1, "r": 2}}, use_argparse=False)
        self.assertTrue(are_configs_same(a, b))

    def test_list_values(self):
        a = Config(default_config_dict={"layers": [1, 2, 3]}, use_argparse=False)
        b = Config(default_config_dict={"layers": [1, 2, 3]}, use_argparse=False)
        self.assertTrue(are_configs_same(a, b))

    def test_empty_mapping_is_not_the_same_as_missing_key(self):
        a = Config(default_config_dict={"empty": {}}, use_argparse=False)
        b = Config(default_config_dict={}, use_argparse=False)
        self.assertFalse(are_configs_same(a, b))

    def test_matching_empty_mappings_are_the_same(self):
        a = Config(default_config_dict={"nested": {"empty": {}}}, use_argparse=False)
        b = Config(default_config_dict={"nested": {"empty": {}}}, use_argparse=False)
        self.assertTrue(are_configs_same(a, b))
