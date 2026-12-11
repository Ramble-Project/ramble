# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import pytest

import ramble.config


# A crude assertion to check there's no conflicting value.
# It supports only list and dict as containers, instead of
# the more general abstract types.
def _assert_no_conflict_recurse(a, b):
    if a is None or b is None:
        return
    if isinstance(a, dict):
        for k, v in a.items():
            _assert_no_conflict_recurse(v, b.get(k))
    elif isinstance(a, list):
        for i, v in enumerate(a):
            _assert_no_conflict_recurse(v, b[i])
    else:
        assert a == b


def test_default_configs_no_conflict(default_config):
    """Ensure the hard-coded config_defaults do not conflict with etc/defaults/config.yaml"""
    defaults_in_mem = ramble.config.config_defaults["config"]
    assert defaults_in_mem
    for k, v in defaults_in_mem.items():
        in_file_def = ramble.config.get(f"config:{k}")
        _assert_no_conflict_recurse(v, in_file_def)


@pytest.mark.parametrize(
    "config,expected_error",
    [
        (":config:wrong_leading", "Illegal leading"),
        ("config::second::override", "Meaningless second override"),
    ],
)
def test_process_config_path_error(config, expected_error):
    with pytest.raises(ramble.config.ConfigError, match=expected_error):
        ramble.config.process_config_path(config)


def test_duplicate_key_warning(capsys):
    yaml_content = """
ramble:
  config:
    upload:
      type: BigQuery
      uri: some.uri
  config:
    n_repeats: 2
"""
    data = ramble.config.load_config(yaml_content)
    captured = capsys.readouterr()
    assert 'Duplicate key "config" detected' in captured.err
    assert data["ramble"]["config"]["n_repeats"] == 2


def test_unhashable_yaml_keys_coverage():
    import io

    from ruamel.yaml.nodes import MappingNode

    import ramble.config

    loader = ramble.config._RambleLineLoader(io.StringIO())

    # Mock construct_object to return custom keys dynamically with caching
    mock_keys = []

    def mock_construct_object(node, deep=False):
        if node not in loader.constructed_objects:
            loader.constructed_objects[node] = mock_keys.pop(0)
        return loader.constructed_objects[node]

    loader.construct_object = mock_construct_object

    class MockMap(dict):
        def _yaml_set_kv_line_col(self, *args, **kwargs):
            pass

        def __setitem__(self, key, value):
            pass

    from ruamel.yaml.nodes import ScalarNode

    # Mock node having a start_mark for constructor warnings
    class MockMark:
        name = "test"
        line = 0
        column = 0

    dummy = ScalarNode(tag="tag:yaml.org,2002:str", value="dummy")
    dummy.start_mark = MockMark()
    node = MappingNode(tag="tag:yaml.org,2002:map", value=[(dummy, dummy)])
    node.start_mark = MockMark()

    # 1. Key is a list containing unhashable dicts
    # (exercising the inner nested try-except TypeError block)
    mock_keys.append([{"a": 1}])
    loader.construct_mapping(node, MockMap())

    # 2. Key is a mapping (exercising the outer else block)
    dummy2 = ScalarNode(tag="tag:yaml.org,2002:str", value="dummy2")
    dummy2.start_mark = MockMark()
    node2 = MappingNode(tag="tag:yaml.org,2002:map", value=[(dummy2, dummy2)])
    node2.start_mark = MockMark()

    mock_keys.append({"a": 1})
    import ruamel.yaml.constructor

    with pytest.raises(ruamel.yaml.constructor.ConstructorError, match="found unhashable key"):
        loader.construct_mapping(node2, MockMap())


def test_syaml_bool_validates_as_json_boolean():
    """Booleans from Ramble YAML must satisfy a schema's ``"type": "boolean"``.

    Ramble's YAML loader represents ``true``/``false`` as ``syaml_bool``, which
    derives from ``int`` rather than ``bool``, so stock jsonschema rejects it.
    ``ramble.schema`` compensates by redefining the "boolean" type check. This
    test pins that behavior down: without the redefinition every boolean in
    every Ramble config file fails validation.
    """
    import io

    import jsonschema

    import ramble.schema
    import ramble.schema.internals

    import spack.util.spack_yaml as syaml

    schema = ramble.schema.internals.schema
    data = syaml.load_config(io.StringIO("""
internals:
  custom_executables:
    test_exec:
      template:
        - 'echo hello'
      use_mpi: true
      force: false
"""))

    value = data["internals"]["custom_executables"]["test_exec"]["use_mpi"]
    assert isinstance(value, syaml.syaml_bool)
    # The reason this test exists: syaml_bool is not a bool.
    assert not isinstance(value, bool)

    # Control: an unpatched validator rejects it, so the check below has teeth.
    assert list(jsonschema.Draft4Validator(schema).iter_errors(data))

    assert not list(ramble.schema.Validator(schema).iter_errors(data))


def test_non_boolean_still_rejected():
    """Accepting syaml_bool must not weaken boolean type checking generally."""
    import io

    import ramble.schema
    import ramble.schema.internals

    import spack.util.spack_yaml as syaml

    data = syaml.load_config(io.StringIO("""
internals:
  custom_executables:
    test_exec:
      use_mpi: definitely_not_a_boolean
"""))

    validator = ramble.schema.Validator(ramble.schema.internals.schema)
    errors = [e.message for e in validator.iter_errors(data)]
    assert any("is not of type 'boolean'" in e for e in errors), errors


@pytest.mark.parametrize(
    "invalid_config",
    [
        {"unknown_section": {}},
        {"config": {"shell": "invalid_shell"}},
        {"config": {"stage_method": "invalid_method"}},
        {"config": {"repeat_success_strict": "not_a_bool"}},
        {"config": {"spack": {"unknown_subkey": True}}},
        {"config": {"pip": {"unknown_subkey": True}}},
        {"config": {"upload": {"push_failed": "not_a_bool"}}},
        {"config": {"upload": {"unknown_subkey": True}}},
        {"config": {"connect_timeout": -1}},
        {"config": {"upload_threads": 0}},
        {"config": {"url_fetch_method": "invalid_method"}},
        {"config": {"debug": "not_a_bool"}},
        {"config": {"verify_ssl": "not_a_bool"}},
        {"config": {"checksum": "not_a_bool"}},
        {"config": {"locks": "not_a_bool"}},
        {"config": {"misc_cache": 123}},
    ],
)
def test_config_schema_rejects_invalid_ramble_options(invalid_config):
    """Ensure Ramble-specific config options are validated against ramble.schema.config."""
    import ramble.schema.config

    with pytest.raises(ramble.config.ConfigFormatError):
        ramble.config.validate(invalid_config, ramble.schema.config.schema)


def test_config_schema_valid_options_and_types():
    """Verify valid Ramble config options pass schema validation and type inference."""
    import ramble.schema.config

    config_schema = ramble.schema.config.properties["config"]
    config_props = config_schema["properties"]

    for expected_key in (
        "shell",
        "misc_cache",
        "connect_timeout",
        "verify_ssl",
        "debug",
        "checksum",
        "locks",
        "upload_threads",
        "url_fetch_method",
    ):
        assert expected_key in config_props

    assert "deprecatedProperties" not in config_schema
    for dropped_spack_key in (
        "shared_linking",
        "install_tree",
        "install_hash_length",
        "install_path_scheme",
        "build_stage",
        "test_stage",
        "extensions",
        "template_dirs",
        "license_dir",
        "source_cache",
        "suppress_gpg_warnings",
        "install_missing_compilers",
        "deprecated",
        "dirty",
        "build_language",
        "build_jobs",
        "ccache",
        "concretizer",
        "db_lock_timeout",
        "package_lock_timeout",
        "allow_sgid",
        "binary_index_root",
        "additional_external_search_paths",
        "module_roots",
    ):
        assert dropped_spack_key not in config_props

    valid_config = {
        "config": {
            "misc_cache": "~/.ramble/cache",
            "connect_timeout": 10,
            "verify_ssl": True,
            "debug": False,
            "checksum": True,
            "locks": True,
            "upload_threads": 4,
            "url_fetch_method": "urllib",
            "shell": "bash",
            "n_repeats": 2,
            "resolve_variables_in_subprocesses": True,
            "include_phase_dependencies": False,
            "stage_method": "symbolic_link",
            "pip": {"install": {"flags": ["--no-deps"]}},
            "spack": {"install": {"flags": "--fresh"}},
            "aliases": {"l": "list"},
        }
    }
    ramble.config.validate(valid_config, ramble.schema.config.schema)

    assert isinstance(ramble.config.get_valid_type("config:pip:install:flags"), list)
    assert isinstance(ramble.config.get_valid_type("config:workspace_dirs"), list)
    assert isinstance(ramble.config.get_valid_type("config:spack:install:flags"), str)
    assert isinstance(ramble.config.get_valid_type("config:repeat_success_strict"), bool)
    assert isinstance(ramble.config.get_valid_type("config:debug"), bool)
    assert isinstance(ramble.config.get_valid_type("config:connect_timeout"), int)


def test_config_get_cache_and_invalidation(mutable_config):
    """Ensure Configuration.get caches lookups in _get_config_cache and invalidates on mutation."""
    assert ramble.config.get("config:disable_passthrough") is False
    assert ("config:disable_passthrough", None) in ramble.config.config._get_config_cache

    # Missing keys should return the caller-provided default even when cached as missing
    assert ramble.config.get("config:non_existent_key", default="fallback1") == "fallback1"
    assert ramble.config.get("config:non_existent_key", default="fallback2") == "fallback2"

    # Mutating via override/set must invalidate _get_config_cache
    with ramble.config.override("config:disable_passthrough", True):
        assert ramble.config.get("config:disable_passthrough") is True

    assert ramble.config.get("config:disable_passthrough") is False


def test_config_get_traversing_non_dict_returns_default(mutable_empty_config):
    """Traversing past lists or scalars in Configuration.get returns default."""
    ramble.config.set("repos", ["repo1"], scope="user")
    ramble.config.add("config:workspace_dirs:test1")
    ramble.config.add("config:debug:true")
    ramble.config.add("config:shell:bash")
    ramble.config.add("config:connect_timeout:10")

    # Direct lookups still return the configured lists and scalars
    assert ramble.config.get("repos") == ["repo1"]
    assert ramble.config.get("config:workspace_dirs") == ["test1"]
    assert bool(ramble.config.get("config:debug")) is True
    assert ramble.config.get("config:shell") == "bash"
    assert ramble.config.get("config:connect_timeout") == 10

    # Traversing into non-dict values returns default rather than raising TypeError
    non_dict_subpaths = [
        "repos:0",
        "repos:repo1",
        "config:workspace_dirs:0",
        "config:workspace_dirs:test1",
        "config:workspace_dirs:missing",
        "config:debug:sub",
        "config:shell:as",
        "config:connect_timeout:sub",
    ]
    for path in non_dict_subpaths:
        assert ramble.config.get(path) is None
        assert ramble.config.get(path, default="fallback") == "fallback"


def test_config_set_traversing_non_dict_raises_config_error(mutable_empty_config):
    """Setting nested keys under a list or scalar raises ConfigError."""
    ramble.config.set("repos", ["repo1"], scope="user")
    ramble.config.add("config:workspace_dirs:test1")
    ramble.config.add("config:debug:true")

    for path in (
        "repos:foo",
        "repos:foo:bar",
        "config:workspace_dirs:test1",
        "config:workspace_dirs:test1:bar",
        "config:debug:foo",
        "config:debug:foo:bar",
    ):
        with pytest.raises(ramble.config.ConfigError, match="cannot index into"):
            ramble.config.set(path, "val", scope="user")

    with pytest.raises(ramble.config.ConfigError, match="cannot index into"):
        ramble.config.add("config:workspace_dirs:test1:bar", scope="user")
