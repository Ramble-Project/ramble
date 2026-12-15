# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import unittest

from ramble.context import Context


class TestContext(unittest.TestCase):
    def test_to_workspace_config(self):
        context = Context()
        context.context_name = "test_experiment"
        context.variables = {"foo": "bar"}
        config = context.to_workspace_config("test_app", "test_workload")
        self.assertIn("ramble", config)
        self.assertIn("applications", config["ramble"])
        self.assertIn("test_app", config["ramble"]["applications"])
        self.assertIn("workloads", config["ramble"]["applications"]["test_app"])
        self.assertIn("test_workload", config["ramble"]["applications"]["test_app"]["workloads"])
        self.assertIn(
            "experiments",
            config["ramble"]["applications"]["test_app"]["workloads"]["test_workload"],
        )
        self.assertIn(
            "test_experiment",
            config["ramble"]["applications"]["test_app"]["workloads"]["test_workload"][
                "experiments"
            ],
        )
        self.assertIn(
            "variables",
            config["ramble"]["applications"]["test_app"]["workloads"]["test_workload"][
                "experiments"
            ]["test_experiment"],
        )
        self.assertEqual(
            config["ramble"]["applications"]["test_app"]["workloads"]["test_workload"][
                "experiments"
            ]["test_experiment"]["variables"],
            {"foo": "bar"},
        )

    def test_to_workspace_config_all_attributes(self):
        context = Context()
        context.context_name = "test_experiment"
        context.variables = {"a": "b"}
        context.variants = {"c": "d"}
        context.env_variables = {"e": "f"}
        context.internals = {"g": "h"}
        context.chained_experiments = ["i"]
        context.modifiers = ["j"]
        context.template = "k"
        context.exclude = ["l"]
        context.zips = ["m"]
        context.tables = ["n"]
        context.tags = ["o"]
        context.matrices = {"p": "q"}
        context.n_repeats = 1
        context.formatted_executables = {"r": "s"}
        context.success_criteria = "t"

        config = context.to_workspace_config("test_app", "test_workload")
        experiment_config = config["ramble"]["applications"]["test_app"]["workloads"][
            "test_workload"
        ]["experiments"]["test_experiment"]

        self.assertEqual(experiment_config["variables"], {"a": "b"})
        self.assertEqual(experiment_config["variants"], {"c": "d"})
        self.assertEqual(experiment_config["env_vars"], {"e": "f"})
        self.assertEqual(experiment_config["internals"], {"g": "h"})
        self.assertEqual(experiment_config["chained_experiments"], ["i"])
        self.assertEqual(experiment_config["modifiers"], ["j"])
        self.assertEqual(experiment_config["template"], "k")
        self.assertEqual(experiment_config["exclude"], ["l"])
        self.assertEqual(experiment_config["zips"], ["m"])
        self.assertEqual(experiment_config["tables"], ["n"])
        self.assertEqual(experiment_config["tags"], ["o"])
        self.assertEqual(experiment_config["matrices"], {"p": "q"})
        self.assertEqual(experiment_config["n_repeats"], 1)
        self.assertEqual(experiment_config["formatted_executables"], {"r": "s"})
        self.assertEqual(experiment_config["success_criteria"], "t")

    def test_invalid_n_repeats_create_context_from_dict(self):
        from ramble.context import ContextError, create_context_from_dict

        with self.assertRaises(ContextError):
            create_context_from_dict("test_context", {"n_repeats": "not-an-int"})

    def test_invalid_n_repeats_merge_context(self):
        from ramble.context import ContextError

        c1 = Context()
        c1.n_repeats = "invalid"
        c2 = Context()
        with self.assertRaises(ContextError):
            c2.merge_context(c1)

    def test_zips_and_matrices_are_copied(self):
        from ramble.context import create_context_from_dict

        raw_dict = {
            "zips": {"my_zip": ["{var_ref}"]},
            "matrix": ["{mat_ref}"],
        }
        c1 = create_context_from_dict("c1", raw_dict)
        c2 = Context()
        c2.merge_context(c1)

        c2.zips["my_zip"][0] = "mutated_zip_var"
        c2.matrices[0][0] = "mutated_mat_var"

        self.assertEqual(raw_dict["zips"]["my_zip"], ["{var_ref}"])
        self.assertEqual(raw_dict["matrix"], ["{mat_ref}"])
        self.assertEqual(c1.zips["my_zip"], ["{var_ref}"])
        self.assertEqual(c1.matrices, [["{mat_ref}"]])

    def test_override_pins_across_contexts(self):
        import ramble.util.ramble_yaml as ryaml
        from ramble.context import create_context_from_dict

        ws_dict = ryaml.load_config("""\
variables:
  pinned_var:: ws_val
  normal_var: ws_val
variants:
  workflow_manager:: slurm
  package_manager: spack
zips:
  pinned_zip:: [a, b]
  normal_zip: [a, b]
""")
        app_dict = ryaml.load_config("""\
variables:
  pinned_var: app_val
  normal_var: app_val
variants:
  workflow_manager: google-batch
  package_manager: pip
zips:
  pinned_zip: [a, b, c]
  normal_zip: [a, b, c]
""")
        ws_ctx = create_context_from_dict("ws", ws_dict)
        app_ctx = create_context_from_dict("app", app_dict)

        merged = Context()
        merged.merge_context(ws_ctx)
        merged.merge_context(app_ctx)

        self.assertEqual(merged.variables["pinned_var"], "ws_val")
        self.assertEqual(merged.variables["normal_var"], "app_val")
        self.assertEqual(merged.variants["workflow_manager"], "slurm")
        self.assertEqual(merged.variants["package_manager"], "pip")
        self.assertEqual(merged.zips["pinned_zip"], ["a", "b"])
        self.assertEqual(merged.zips["normal_zip"], ["a", "b", "c"])

    def test_narrower_override_and_force_merge(self):
        import ramble.util.ramble_yaml as ryaml
        from ramble.context import create_context_from_dict

        ws_ctx = create_context_from_dict("ws", ryaml.load_config("variables:\n  foo:: ws\n"))
        app_ctx = create_context_from_dict("app", ryaml.load_config("variables:\n  foo:: app\n"))
        exp_ctx = create_context_from_dict("exp", ryaml.load_config("variables:\n  foo: exp\n"))
        req_ctx = create_context_from_dict("req", ryaml.load_config("variables:\n  foo: req\n"))

        merged = Context()
        merged.merge_context(ws_ctx)
        merged.merge_context(app_ctx)
        merged.merge_context(exp_ctx)
        self.assertEqual(merged.variables["foo"], "app")

        merged.merge_context(req_ctx, force=True)
        self.assertEqual(merged.variables["foo"], "req")

    def test_override_respects_scope_rank(self):
        import io

        import ramble.util.ramble_yaml as ryaml
        from ramble.context import create_context_from_dict

        def _load_named(text, name):
            stream = io.StringIO(text)
            stream.name = name
            return ryaml.load_config(stream)

        ranks = {"low": 1, "equal": 1, "high": 2}

        def _rank_fn(key):
            mark = getattr(key, "_start_mark", None)
            return ranks.get(getattr(mark, "name", None))

        ws_ctx = create_context_from_dict(
            "ws",
            _load_named("variables:\n  a:: from_low\n  b:: from_low\n  c:: from_low\n", "low"),
        )
        # Equal rank is blocked by ::; unknown rank (None) stays pinned.
        eq_ctx = create_context_from_dict("eq", _load_named("variables:\n  a: from_eq\n", "equal"))
        unk_ctx = create_context_from_dict(
            "unk", _load_named("variables:\n  c: from_unknown\n", "unranked")
        )
        # Strictly higher rank overwrites :: and clears the pin for subsequent contexts.
        high_ctx = create_context_from_dict(
            "high", _load_named("variables:\n  b: from_high\n", "high")
        )
        later_ctx = create_context_from_dict(
            "later", _load_named("variables:\n  b: from_later\n", "low")
        )

        merged = Context()
        merged.merge_context(ws_ctx, scope_rank_fn=_rank_fn)
        merged.merge_context(eq_ctx, scope_rank_fn=_rank_fn)
        merged.merge_context(unk_ctx, scope_rank_fn=_rank_fn)
        merged.merge_context(high_ctx, scope_rank_fn=_rank_fn)
        self.assertEqual(merged.variables["a"], "from_low")
        self.assertEqual(merged.variables["b"], "from_high")
        self.assertEqual(merged.variables["c"], "from_low")

        # Once a higher-ranked non-override clears b's pin, a later narrower context applies.
        merged.merge_context(later_ctx, scope_rank_fn=_rank_fn)
        self.assertEqual(merged.variables["b"], "from_later")
