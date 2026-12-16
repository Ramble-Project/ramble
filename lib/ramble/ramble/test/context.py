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
