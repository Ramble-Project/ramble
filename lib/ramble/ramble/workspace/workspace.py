# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import contextlib
import copy
import datetime
import fnmatch
import os
import re
import shutil
from collections import defaultdict
from typing import Any, List, Optional, Set

import ruamel.yaml as yaml

import llnl.util.filesystem as fs

import ramble.config
import ramble.context
import ramble.error
import ramble.experiment_set
import ramble.keywords
import ramble.repository
import ramble.results_table
import ramble.schema.merged
import ramble.schema.workspace
import ramble.software_environments
import ramble.spec
import ramble.success_criteria
import ramble.util.hashing
import ramble.util.install_cache
import ramble.util.lock as lk
import ramble.util.path
import ramble.util.ramble_yaml as ryaml
import ramble.util.version
import ramble.util.web as web_util
from ramble.experiment_result import ResultKeys
from ramble.keywords import keywords
from ramble.mirror import MirrorStats
from ramble.namespace import namespace
from ramble.util import json_util
from ramble.util.conversions import dict_str_to_dict, list_str_to_list, strip_quotes
from ramble.util.logger import logger
from ramble.util.naming import NS_SEPARATOR
from ramble.util.path import substitute_path_variables

import spack.util.url as url_util

# Workspace-related constants

#: Environment variable used to indicate the active workspace
RAMBLE_WORKSPACE_VAR = "RAMBLE_WORKSPACE"

#: Subdirectory where workspace configs are stored
WORKSPACE_CONFIG_PATH = "configs"

#: Name of subdirectory within workspace where tables are stored
WORKSPACE_TABLES_PATH = "tables"

#: Name of subdirectory within workspace where results are stored
WORKSPACE_RESULTS_PATH = "results"

#: Name of subdirectory within workspaces where logs are stored
WORKSPACE_LOG_PATH = "logs"

#: Name of subdirectory within workspaces where experiments are stored
WORKSPACE_EXPERIMENT_PATH = "experiments"

#: Name of subdirectory within workspaces where input files are stored
WORKSPACE_INPUT_PATH = "inputs"

#: Name of subdirectory within workspaces where software environment
#: are stored
WORKSPACE_SOFTWARE_PATH = "software"

#: Name of the subdirectory where workspace archives are stored
WORKSPACE_ARCHIVE_PATH = "archive"

#: Name of the subdirectory where shared files are stored
WORKSPACE_SHARED_PATH = "shared"

#: Name of the subdirectory where shared license files are stored
WORKSPACE_SHARED_LICENSE_PATH = "licenses"

#: Name of the subdirectory where deployments are stored
WORKSPACE_DEPLOYMENTS_PATH = "deployments"

#: regex for validating workspace names
VALID_WORKSPACE_NAME_RE = re.compile(r"^\w[\w-]*$")
_DEF_REGEX = re.compile(r"\s*=\s*")

# File that includes licensing information for sourcing
LICENSE_INC_NAME = "license.inc"

#: Extension for template files
# Only files that end with this extension are considered valid templates by Ramble
TEMPLATE_EXTENSION = ".tpl"

#: Directory name for auxiliary software files
AUXILIARY_SOFTWARE_DIR_NAME = "auxiliary_software_files"

CONFIG_SECTION = namespace.workspace
CONFIG_FILE_NAME = "ramble.yaml"
LICENSES_FILE_NAME = "licenses.yaml"

METADATA_FILE_NAME = "workspace_metadata.yaml"
INVENTORY_FILE_NAME = "ramble_inventory.json"
STATUS_FILE_NAME = "ramble_status.json"
INPUT_CACHE_FILE_NAME = "ramble_input_cache.json"

WORKSPACE_ALL_EXPERIMENTS_FILE = "all_experiments"

WORKSPACE_EXECUTION_SCRIPT = "execute_experiment"
WORKSPACE_EXECUTION_TEMPLATE = WORKSPACE_EXECUTION_SCRIPT + TEMPLATE_EXTENSION

#: Config file information for workspaces.
#: Keys are filenames, values are dictionaries describing the config files.
config_schema = ramble.schema.workspace.schema

#: Currently activated workspace
_active_workspace = None


def valid_workspace_name(name):
    return VALID_WORKSPACE_NAME_RE.match(name)


def validate_workspace_name(name):
    if not valid_workspace_name(name):
        logger.debug(f"Validation failed for {name}")
        raise ValueError(
            (
                "'%s': names must start with a letter, and only contain "
                "letters, numbers, _, and -."
            )
            % name
        )
    return name


def activate(ws):
    """Activate a workspace.

    To activate a workspace, we add its configuration scope to the
    existing Ramble configuration, and we set active to the current
    workspace.

    Arguments:
        ws (Workspace): the workspace to activate
    """
    global _active_workspace

    # Fail early to avoid ending in an invalid state
    if not isinstance(ws, Workspace):
        raise TypeError(f"`ws` should be of type {Workspace.__name__}")

    # Check if we need to reinitialize the store due to pushing the configuration
    # below.
    prepare_config_scope(ws)

    logger.debug(f"Using workspace '{ws.root}'")

    # Do this last, because setting up the config must succeed first.
    _active_workspace = ws


def deactivate():
    """Undo any configuration settings modified by ``activate()``."""
    global _active_workspace

    if not _active_workspace:
        return

    logger.debug(f"Deactivated workspace '{_active_workspace.root}'")

    try:
        deactivate_config_scope(_active_workspace)
    finally:
        _active_workspace = None


def prepare_config_scope(workspace):
    """Add workspace's scope to the global configuration search path."""
    for scope in workspace.config_scopes():
        ramble.config.config.push_scope(scope)


def deactivate_config_scope(workspace):
    """Remove any scopes from workspace from the global config path."""
    for scope in workspace.config_scopes():
        ramble.config.config.remove_scope(scope.name)


def all_workspace_names(parent_dir=None):
    """List the names of workspaces that currently exist."""
    if parent_dir:
        wspaths = get_workspace_path()
        canonical_parent = ramble.util.path.canonicalize_path(parent_dir)
        if canonical_parent not in wspaths:
            raise RambleWorkspaceError(
                f"Directory '{parent_dir}' is not in configured workspace_dirs"
            )
        wspaths = [canonical_parent]
    else:
        wspaths = get_workspace_path()

    names = set()
    for wspath in wspaths:
        if not os.path.exists(wspath):
            continue

        candidates = os.listdir(wspath)
        for candidate in candidates:
            cand_root = os.path.join(wspath, candidate)
            if valid_workspace_name(candidate) and is_workspace_dir(cand_root):
                names.add(candidate)
    return sorted(names)


def active_workspace():
    """Returns the active workspace when there is any"""
    return _active_workspace


def get_workspace_path():
    """Returns current directory of ramble-managed workspaces"""
    path_in_config = ramble.config.get("config:workspace_dirs")
    if not path_in_config:
        # command above should have worked, so if it doesn't, error out:
        logger.die("No config:workspace_dirs setting found in configuration!")

    if isinstance(path_in_config, str):
        paths = [path_in_config]
    else:
        paths = path_in_config

    return [ramble.util.path.canonicalize_path(str(p)) for p in paths]


def _root(name, parent_dir=None):
    """Non-validating version of root(), to be used internally."""
    if parent_dir:
        wspaths = get_workspace_path()
        canonical_parent = ramble.util.path.canonicalize_path(parent_dir)
        if canonical_parent not in wspaths:
            raise RambleWorkspaceError(
                f"Directory '{parent_dir}' is not in configured workspace_dirs"
            )
        wspaths = [canonical_parent]
    else:
        wspaths = get_workspace_path()

    for wspath in wspaths:
        cand_root = os.path.join(wspath, name)
        if is_workspace_dir(cand_root):
            return cand_root
    return os.path.join(wspaths[0], name)


def root(name, parent_dir=None):
    """Get the root directory for a workspace by name."""
    validate_workspace_name(name)
    return _root(name, parent_dir=parent_dir)


def exists(name, parent_dir=None):
    """Whether a workspace with this name exists or not."""
    if not valid_workspace_name(name):
        return False
    return os.path.isdir(root(name, parent_dir=parent_dir))


def active(name):
    """True if the named workspace is active."""
    return _active_workspace and name == _active_workspace.name


def get_filepath(path, file_name):
    if is_workspace_dir(path):
        return os.path.join(path, WORKSPACE_CONFIG_PATH, file_name)
    return None


def config_file(path):
    """Returns the path to a workspace's ramble.yaml"""
    return get_filepath(path, CONFIG_FILE_NAME)


def licenses_file(path):
    """Returns the path to a workspace's licenses.yaml"""
    return get_filepath(path, LICENSES_FILE_NAME)


def all_config_files(path):
    """Returns path to all yaml files in workspace config directory"""

    config_path = os.path.join(path, WORKSPACE_CONFIG_PATH)
    config_files = [
        os.path.join(config_path, f) for f in os.listdir(config_path) if f.endswith(".yaml")
    ]

    return config_files


def template_path(ws_path, requested_template_name):
    """Returns the path to a workspace's template file"""
    config_path = os.path.join(ws_path, WORKSPACE_CONFIG_PATH)
    template_file = requested_template_name + TEMPLATE_EXTENSION
    template_path = os.path.join(config_path, template_file)
    return template_path


def all_template_paths(path):
    """Returns (abs) path to available template files in the workspace"""
    templates = []

    config_path = os.path.join(path, WORKSPACE_CONFIG_PATH)
    for root, _, files in os.walk(config_path):
        templates.extend(os.path.join(root, f) for f in files if f.endswith(TEMPLATE_EXTENSION))

    return templates


def latest_result_files(path):
    """Returns paths to latest result files in workspace"""
    results_path = os.path.join(path, WORKSPACE_RESULTS_PATH)
    if os.path.isdir(results_path):
        files = sorted(
            os.path.join(results_path, f)
            for f in os.listdir(results_path)
            if f.startswith("results.latest.") and os.path.isfile(os.path.join(results_path, f))
        )
        if files:
            return files

    if os.path.isdir(path):
        return sorted(
            os.path.join(path, f)
            for f in os.listdir(path)
            if f.startswith("results.latest.") and os.path.isfile(os.path.join(path, f))
        )
    return []


def latest_table_files(path):
    """Returns paths to latest table files in workspace"""
    tables_path = os.path.join(path, WORKSPACE_TABLES_PATH)
    if not os.path.isdir(tables_path):
        return []

    return sorted(
        os.path.join(tables_path, f)
        for f in os.listdir(tables_path)
        if ".latest." in f and os.path.isfile(os.path.join(tables_path, f))
    )


def latest_log_files(path, pipelines=None):
    """Returns paths to latest pipeline log files in workspace"""
    log_path = os.path.join(path, WORKSPACE_LOG_PATH)
    if not os.path.isdir(log_path):
        return []

    if pipelines:
        target_pipelines = []
        seen = set()
        for p in pipelines:
            if p not in seen:
                seen.add(p)
                target_pipelines.append(p)
    else:
        discovered = set()
        for entry in os.listdir(log_path):
            entry_path = os.path.join(log_path, entry)
            if entry.endswith(".latest.out") and os.path.isfile(entry_path):
                discovered.add(entry[: -len(".latest.out")])
            elif entry.endswith(".latest") and os.path.isdir(entry_path):
                discovered.add(entry[: -len(".latest")])
        target_pipelines = sorted(discovered)

    log_files = []
    for pipeline in target_pipelines:
        out_file = os.path.join(log_path, f"{pipeline}.latest.out")
        if os.path.isfile(out_file):
            log_files.append(out_file)

        latest_dir = os.path.join(log_path, f"{pipeline}.latest")
        if os.path.isdir(latest_dir):
            log_files.extend(
                sorted(
                    os.path.join(latest_dir, f)
                    for f in os.listdir(latest_dir)
                    if os.path.isfile(os.path.join(latest_dir, f)) and not f.startswith(".")
                )
            )

    return log_files


def all_auxiliary_software_files(path):
    """Returns paths to all auxiliary software files in workspace config directory"""
    aux_path = os.path.join(path, WORKSPACE_CONFIG_PATH, AUXILIARY_SOFTWARE_DIR_NAME)
    if not os.path.isdir(aux_path):
        return []

    return sorted(
        os.path.join(aux_path, f)
        for f in os.listdir(aux_path)
        if os.path.isfile(os.path.join(aux_path, f)) and not f.startswith(".")
    )


def included_config_files(path):
    """Returns paths to all included configuration files in workspace"""
    cfg_file = config_file(path)
    if not cfg_file or not os.path.isfile(cfg_file):
        return []

    try:
        with open(cfg_file, encoding="utf-8") as f:
            yaml_data = ryaml.load_config(f)
        includes = config_dict(yaml_data).get(namespace.include, []) or []
    except Exception:
        return []

    local_replacements = Workspace.get_workspace_paths(path)
    expander = ramble.expander.Expander(local_replacements, None)
    included_files = []

    for full_config_path in includes:
        config_path = full_config_path.rstrip("/")
        config_path = substitute_path_variables(config_path, local_replacements=local_replacements)
        config_path = expander.expand_var(config_path)

        if not os.path.isabs(config_path):
            config_path = os.path.normpath(os.path.realpath(os.path.join(path, config_path)))

        if os.path.isdir(config_path):
            included_files.extend(
                sorted(
                    os.path.join(config_path, f)
                    for f in os.listdir(config_path)
                    if f.endswith(".yaml") and os.path.isfile(os.path.join(config_path, f))
                )
            )
        elif os.path.isfile(config_path):
            included_files.append(config_path)

    return included_files


def all_experiments_file(path):
    """Returns path to the root all_experiments file in workspace if it exists"""
    exp_file = os.path.join(path, WORKSPACE_ALL_EXPERIMENTS_FILE)
    if os.path.isfile(exp_file):
        return [exp_file]
    return []


def is_workspace_dir(path):
    """Whether a directory contains a ramble workspace."""
    ret_val = os.path.isdir(path)
    if ret_val:
        ret_val = ret_val and os.path.exists(
            os.path.join(path, WORKSPACE_CONFIG_PATH, CONFIG_FILE_NAME)
        )
    return ret_val


def create(name, read_default_template=True, parent_dir=None, include_comments=None):
    """Create a named workspace in Ramble"""
    validate_workspace_name(name)
    if exists(name, parent_dir=parent_dir):
        raise RambleWorkspaceError(f"'{name}': workspace already exists")

    ws_root = root(name, parent_dir=parent_dir)

    return Workspace(
        ws_root, read_default_template=read_default_template, include_comments=include_comments
    )


def config_dict(yaml_data):
    """Get the configuration scope section out of a ramble.yaml"""
    try:
        key = ramble.config.first_existing(yaml_data, ramble.schema.workspace.keys)
        return yaml_data[key]
    except KeyError:
        raise RambleActiveWorkspaceError(
            "ramble.yaml needs to contain at least one of the "
            f"required keys {ramble.schema.workspace.keys}"
        ) from None


def get_workspace(args, cmd_name, required=False):
    """Used by commands to get the active workspace.

    This first checks for a ``workspace`` argument, then looks at the
    ``active`` workspace.  We check args first because Ramble's
    subcommand arguments are parsed *after* the ``-s`` and ``-D``
    arguments to ``ramble``.  So there may be a ``workspace``
    argument that is *not* the active workspace, and we give it
    precedence.

    This is used by a number of commands for determining whether there is
    an active workspace.

    If a workspace is not found *and* is required, print an error
    message that says the calling command *needs* an active
    workspace.

    Arguments:
        args (ramble.namespace): argparse namespace with command arguments
        cmd_name (str): name of calling command
        required (bool): if ``True``, raise an exception when no workspace
                         is found; if ``False``, just return ``None``

    Returns:
        ramble.workspace.Workspace | None: Workspace instance if there is an arg or active
        workspace, ``None`` if no workspace is found and ``required`` is ``False``
    """

    logger.debug("In get_workspace()")

    workspace = getattr(args, namespace.workspace, None)
    if workspace:
        if exists(workspace):
            return read(workspace)
        elif is_workspace_dir(workspace):
            return Workspace(workspace)
        else:
            raise RambleWorkspaceError(f"no workspace in {workspace}")

    # try the active workspace. This is set by find_workspace (above)
    if _active_workspace:
        return _active_workspace
    # elif not required:
    else:
        logger.die(
            f"`ramble {cmd_name}` requires a workspace",
            "activate a workspace first:",
            "    ramble workspace activate WRKSPC",
            "or use:",
            f"    ramble -w WRKSPC {cmd_name} ...",
        )


class Workspace:
    """Class representing a working directory for workload
    experiments

    Each workspace must have a config directory, that contains 2
    files by default.

    - ramble.yaml
    - execute_experiment.tpl

    The ramble.yaml file is the overall configuration file for
    this workspace. It defines all experiments, variables, and
    the entire software stack.

    The execute_experiment.tpl file is a template script that
    constants the blueprints for running each experiment.
    There are several ramble language features that can be used
    within the script, to help it render properly for all
    experiments.

    Each file with the suffix of .tpl will be expanded into the
    experiment directory, with the .tpl suffix removed.

    Directories will be created for each experiment, when the
    relevant phase of the application is executed. The workspace
    provides a self contained execution environment where experiments
    can be performed.
    """

    inventory_file_name = INVENTORY_FILE_NAME
    hash_file_name = "workspace_hash.sha256"

    def __init__(self, root, dry_run=False, read_default_template=True, include_comments=None):
        logger.debug(f"In workspace init. Root = {root}")
        self.root = ramble.util.path.canonicalize_path(root)
        self.txlock = lk.Lock(self._transaction_lock_path)
        self.dry_run = dry_run
        self.repeat_success_strict = True

        self.read_default_template = read_default_template
        self.include_comments = include_comments
        self.configs = ramble.config.ConfigScope(namespace.workspace, self.config_dir)
        self._templates = {}
        self._auxiliary_software_files = {}
        self.software_mirror_path = None
        self.input_mirror_path = None
        self.mirror_existed = None
        self.software_mirror_stats = None
        self.input_mirror_stats = None
        self.input_mirror_cache = None
        self.software_environments = None
        self.metadata = ryaml.ryaml_dict()
        self.hash_inventory = {namespace.experiment: [], "versions": []}
        version = ramble.util.version.get_version()
        self.hash_inventory["versions"].append(
            {
                "name": namespace.ramble,
                "version": version,
                "digest": ramble.util.hashing.hash_string(version),
            }
        )

        self.workspace_hash = None

        self.results_tables = ramble.results_table.ResultsTables()

        self.config_sections = {}

        self.install_cache = ramble.util.install_cache.SetCache()

        self._input_cache = None

        # A per-package_manager, per-env_path dict mapping package spec to its
        # install prefix: {pkg_man: {env_path: {pkg_spec: path_info}}}.
        # This can be re-used by all experiments of the workspace.
        self.pkg_path_cache = defaultdict(dict)

        # A simple dict mapping a file's src_path to its content.
        # This is currently used as a cache for reading per-object template contents.
        self._inmem_file_cache = {}

        # A workspace-level cache that's used by objects to cache command returns.
        self.object_command_cache = {}

        self.results = self.default_results()

        # A cache structured as {pkg_man: {env_name: pkg_list}}.
        # It's used to cache package provenance info from different package managers.
        self.pkg_prov_cache = defaultdict(dict)

        self.experiments_script = []

        self._read()

        self.deployment_name = self.name

        # Used by profiling phases
        self.profile_config = None
        self._latest_archive = None

    def _re_read(self):
        """Reinitialize the workspace object if it has been written (this
        may not be true if the workspace was just created in this running
        instance of ramble)."""
        for section in self.config_sections.values():
            if not os.path.exists(section["filename"]):
                return

        was_active = _active_workspace == self
        if was_active:
            deactivate_config_scope(self)

        self.clear()
        self._read()

        if was_active:
            prepare_config_scope(self)

    def _read(self):
        # Create the workspace config section
        with lk.ReadTransaction(self.txlock):
            self.config_sections[namespace.workspace] = {
                "filename": self.config_file_path,
                "path": self.config_file_path,
                "schema": config_schema,
                "section_filename": self.config_file_path,
                "raw_yaml": None,
                "yaml": None,
            }

            keywords = ramble.keywords.keywords

            read_default = not os.path.exists(self.config_file_path)
            if read_default:
                self.read_config(
                    CONFIG_SECTION,
                    self._default_config_yaml(include_comments=self.include_comments),
                )
            else:
                with open(self.config_file_path, encoding="utf-8") as f:
                    self.read_config(CONFIG_SECTION, f)

            read_default_script = self.read_default_template
            ext_len = len(TEMPLATE_EXTENSION)
            if os.path.exists(self.config_dir):
                for root, _, files in os.walk(self.config_dir):
                    rel_root = os.path.relpath(root, self.config_dir)
                    processed_root = "" if rel_root == "." else rel_root + os.sep
                    for filename in files:
                        if filename.endswith(TEMPLATE_EXTENSION):
                            read_default_script = False
                            template_name = processed_root + filename[0:-ext_len]
                            template_path = os.path.join(root, filename)
                            if keywords.is_reserved(template_name):
                                raise RambleInvalidTemplateNameError(
                                    f"Template file {filename} results in a "
                                    f"template name of {template_name}"
                                    + " which is reserved by ramble."
                                )

                            with open(template_path, encoding="utf-8") as f:
                                self.read_template(template_name, f.read())

                if os.path.exists(self.auxiliary_software_dir):
                    for filename in os.listdir(self.auxiliary_software_dir):
                        aux_file_path = os.path.join(self.auxiliary_software_dir, filename)
                        with open(aux_file_path, encoding="utf-8") as f:
                            self._read_auxiliary_software_file(filename, f.read())

            if read_default_script:
                template_name = WORKSPACE_EXECUTION_TEMPLATE[0:-ext_len]
                self.read_template(template_name, self._template_execute_script())

            self._read_metadata()
            if hasattr(self, "results") and self.results:
                self.results["metadata"] = self.metadata

    @classmethod
    def _template_execute_script(cls):
        shell = ramble.config.get("config:shell")
        shell_path = os.path.join("/bin/", shell)
        script = f"#!{shell_path}\n" + """\
# This is a template execution script for
# running the execute pipeline.
#
# Variables surrounded by curly braces will be expanded
# when generating a specific execution script.
# Some example variables are:
#   - experiment_run_dir (Will be replaced with the experiment directory)
#   - command (Will be replaced with the command to run the experiment)
#   - log_dir (Will be replaced with the logs directory)
#   - experiment_name (Will be replaced with the name of the experiment)
#   - workload_run_dir (Will be replaced with the directory of the workload
#   - application_name (Will be replaced with the name of the application)
#   - n_nodes (Will be replaced with the required number of nodes)
#   Any experiment parameters will be available as variables as well.

{workflow_banner}

cd "{experiment_run_dir}"

{command}
"""

        return script

    @classmethod
    def _default_config_yaml(cls, include_comments=None):
        if include_comments is None:
            include_comments = ramble.config.get("config:include_workspace_comments", True)

        # Construct string for default variants
        variant_string = ""

        # Set default system to the user-managed one,
        # which provides defaults for required variables such as
        # batch_submit and mpi_command.
        all_variants = {"system": "user-managed"}
        for scope in ramble.config.scopes():
            if namespace.workspace not in scope:
                variant_dict = ramble.config.get(namespace.variants, scope=scope)
                if variant_dict:
                    all_variants.update(variant_dict)

        variant_defs = []
        for var, val in all_variants.items():
            variant_defs.append(f"    {var}: {val}")

        if variant_defs:
            merged_string = "\n".join(variant_defs)
            variant_string = f"""  {namespace.variants}:
{merged_string}"""

        comments = ""
        if include_comments:
            comments = """\
# This is a ramble workspace config file.
#
# It describes the experiments, the software stack
# and all variables required for ramble to configure
# experiments.
# As an example, experiments can be defined as follows.
# applications:
#   hostname: # Application name, as seen in `ramble list`
#     variables:
#       iterations: '5'
#     workloads:
#       serial: # Workload name, as seen in `ramble info <app>`
#         variables:
#           type: 'test'
#         experiments:
#           single_node: # Arbitrary experiment name
#             variables:
#               n_ranks: '{processes_per_node}'

"""

        return f"""\
{comments}ramble:
  env_vars:
    set:
      OMP_NUM_THREADS: '{{n_threads}}'
{variant_string}
  {namespace.variables}:
    processes_per_node: 1
  {namespace.application}: {{}}
  {namespace.software}:
    {namespace.packages}: {{}}
    {namespace.environments}: {{}}
"""

    def read_config(self, section, f, raw_yaml=None):
        """Read configuration file"""
        config = self.config_sections[section]
        self._read_yaml(config, f, raw_yaml)

    def _read_metadata(self):
        """Read workspace metadata file

        If a metadata file exists in the workspace root, read it in, and
        populate this workspace's metadata object with its contents.
        """
        metadata_file_path = os.path.join(self.root, METADATA_FILE_NAME)

        if os.path.exists(metadata_file_path):
            with open(metadata_file_path, encoding="utf-8") as f:
                self.metadata = ryaml.load(f)
        else:
            self.metadata = ryaml.ryaml_dict()
            self.metadata[namespace.metadata] = ryaml.ryaml_dict()

    def write_metadata(self):
        """Write out workspace metadata file

        Create, and populate the metadata file in the root of the workspace.
        This file can be used to house cross-pipeline information.
        """
        metadata_file_path = os.path.join(self.root, METADATA_FILE_NAME)

        with open(metadata_file_path, "w+", encoding="utf-8") as f:
            ryaml.dump(self.metadata, stream=f)

    def _read_yaml(self, config, f, raw_yaml=None):
        if raw_yaml:
            _, config["yaml"] = _read_yaml(f, config["schema"])
            config["raw_yaml"], _ = _read_yaml(raw_yaml, config["schema"])
        else:
            config["raw_yaml"], config["yaml"] = _read_yaml(f, config["schema"])

    def read_template(self, name, f):
        """Read a template file"""
        self._templates[name] = {
            "contents": f,
            "digest": ramble.util.hashing.hash_string(f),
        }

    def _read_auxiliary_software_file(self, name, f):
        """Read an auxiliary software file for generated software directories"""
        self._auxiliary_software_files[name] = f

    def write(self, software_dir=None, inputs_dir=None):
        """Write an in-memory workspace to its location on disk."""

        with lk.WriteTransaction(self.txlock, acquire=self._re_read):
            # Ensure required directory structure exists
            fs.mkdirp(self.path)
            fs.mkdirp(self.config_dir)
            fs.mkdirp(self.auxiliary_software_dir)
            fs.mkdirp(self.shared_dir)
            fs.mkdirp(self.shared_utilities_dir)
            fs.mkdirp(self.log_dir)
            fs.mkdirp(self.experiment_dir)

            if inputs_dir:
                os.symlink(os.path.abspath(inputs_dir), self.input_dir, target_is_directory=True)
            elif not os.path.exists(self.input_dir):
                fs.mkdirp(self.input_dir)

            if software_dir:
                os.symlink(
                    os.path.abspath(software_dir), self.software_dir, target_is_directory=True
                )
            elif not os.path.exists(self.software_dir):
                fs.mkdirp(self.software_dir)

            fs.mkdirp(self.shared_license_dir)

            self.write_config(CONFIG_SECTION)

            self.write_templates()

            self.write_utilities()

            self.write_auxiliary_software_files()

            self.write_metadata()

    def write_config(self, section, force=False):
        """Update YAML config file for this workspace, based on
        changes and write it"""
        config = self.config_sections[section]

        changed = not yaml_equivalent(config["raw_yaml"], config["yaml"])
        written = os.path.exists(config["path"])
        if changed or not written or force:
            config["raw_yaml"] = copy.deepcopy(config["yaml"])
            with fs.write_tmp_and_move(config["path"]) as f:
                _write_yaml(config["yaml"], f, config["schema"])

    def write_templates(self):
        """Write all templates out to workspace"""

        for name, conf in self._templates.items():
            template_path = self.template_path(name)
            with open(template_path, "w+", encoding="utf-8") as f:
                f.write(conf["contents"])

    def write_utilities(self):
        """Write workspace utilities out to the shared directory"""
        import ramble.util.cleaner
        import ramble.util.file_editor

        if ramble.config.get("config:generate_file_editing_scripts", True):
            fs.mkdirp(self.shared_utilities_dir)

            # Copy file editor helper script to workspace shared utilities
            base_script_path = os.path.join(
                self.shared_utilities_dir, ramble.util.file_editor.HELPER_SCRIPT_NAME
            )
            shutil.copyfile(
                ramble.util.file_editor.get_file_editor_source_path(), base_script_path
            )

            # Copy cleaner helper script to workspace shared utilities
            cleaner_script_path = os.path.join(
                self.shared_utilities_dir, ramble.util.cleaner.HELPER_SCRIPT_NAME
            )
            shutil.copyfile(ramble.util.cleaner.get_cleaner_source_path(), cleaner_script_path)

    def write_auxiliary_software_files(self):
        """Write all auxiliary software files out to workspace"""

        for name, contents in self._auxiliary_software_files.items():
            aux_path = os.path.join(self.auxiliary_software_dir, name)
            with open(aux_path, "w+", encoding="utf-8") as f:
                f.write(contents)

    def update_metadata(self, key, value):
        """Set the metadata key value
        Args:
            key (str): Key of metadata to set
            value (Any): Value to set in the metadata object
        """
        self.metadata[namespace.metadata][key] = value

    def clear(self):
        self.config_sections = {}
        self._previous_active = None  # previously active environment

    @property
    def all_experiments_path(self):
        return os.path.join(self.root, WORKSPACE_ALL_EXPERIMENTS_FILE)

    def build_experiment_set(self, die_on_validate_error=True, check_environments=True):
        """Create an experiment set representing this workspace"""

        if self.software_environments is None:
            self.software_environments = ramble.software_environments.SoftwareEnvironments(self)

        experiment_set = ramble.experiment_set.ExperimentSet(self)

        experiment_set.set_base_var("experiments_file", self.all_experiments_path)

        for workloads, application_context in self.all_applications():
            experiment_set.set_application_context(application_context)

            for experiments, workload_context in self.all_workloads(workloads):
                experiment_set.set_workload_context(workload_context)

                for _, experiment_context in self.all_experiments(experiments):
                    experiment_set.set_experiment_context(
                        experiment_context, die_on_validate_error=die_on_validate_error
                    )

        experiment_set.build_experiment_chains()

        if check_environments and self.software_environments is not None:
            self.software_environments.check_all_environments()

        return experiment_set

    def all_applications(self):
        """Iterator over applications

        Returns application, context
        where context contains the platform level variables that
        should be applied.
        """

        ws_dict = self._get_workspace_dict()
        logger.debug(f" With ws dict: {ws_dict}")

        # Iterate over applications in ramble.yaml first
        app_dict = copy.deepcopy(ramble.config.get(namespace.application))

        for application, contents in app_dict.items():
            app_name, _, maybe_version = application.partition("@")
            if maybe_version:
                contents[namespace.version] = maybe_version

            app_spec = ramble.spec.Spec(app_name)
            app_name = app_spec.fullname

            application_context = ramble.context.create_context_from_dict(app_name, contents)

            yield contents, application_context

    def all_workloads(self, application):
        """Iterator over workloads in an application dict

        Returns workload, context
        where context contains the application level variables that
        should be applied.
        """

        if namespace.workload not in application:
            logger.msg("No workloads in application")
            return

        workloads = application[namespace.workload]

        for workload, contents in workloads.items():
            workload_context = ramble.context.create_context_from_dict(workload, contents)

            yield contents, workload_context

    def all_experiments(self, workload):
        """Iterator over experiments in a workload dict

        Returns experiment, context
        Where context contains the workload level variables that
        should be applied.
        """

        if namespace.experiment not in workload:
            logger.msg("No experiments in workload")
            return

        experiments = workload[namespace.experiment]
        for experiment, contents in experiments.items():
            experiment_context = ramble.context.create_context_from_dict(experiment, contents)

            yield contents, experiment_context

    def print_config(self):
        workspace_dict = self._get_workspace_dict()
        print(f"\n{ryaml.dump(workspace_dict)}")

    def manage_environments(
        self,
        env_name,
        env_packages="",
        external_path=None,
        remove=False,
        overwrite=False,
    ):
        """Manipulate software environments

        Create, change, remove, and augment software environment definitions.

        Args:
            env_name (str): Name of environment to manipulate
            env_packages (str): (Optional) Comma delimited list of packages to add into
                                this environment
            external_path (str): (Optional) Path to external environment definition
            remove (bool): Whether the named environment should be removed from the workspace
            overwrite (bool): Whether new definition should overwrite existing definitions
        """

        package_list = []
        if env_packages:
            package_list = env_packages.split(",")

        if package_list and external_path is not None:
            logger.die("Can only manage environments with one of package_list or external_path")

        software_dict = copy.deepcopy(ramble.config.get(namespace.software))

        if namespace.environments in software_dict:
            environments = software_dict[namespace.environments]
        else:
            environments = None

        # Ensure package dict is an ryaml_dict, for formatting
        if not environments:
            software_dict[namespace.environments] = ryaml.ryaml_dict()
            environments = software_dict[namespace.environments]

        if remove:
            if env_name in environments:
                del environments[env_name]
        else:
            if env_name in environments:
                conflicting_type = (
                    namespace.external_env in environments[env_name]
                    and package_list
                    or namespace.packages in environments[env_name]
                    and external_path
                )

                if overwrite:
                    del environments[env_name]
                elif conflicting_type:
                    logger.die(
                        "Cannot convert between internal and "
                        "external environments without --overwrite"
                    )

            if env_name not in environments:
                environments[env_name] = ryaml.ryaml_dict()

            if package_list:
                environments[env_name][namespace.packages] = package_list.copy()

            elif external_path:
                environments[env_name][namespace.external_env] = external_path

        if not self.dry_run:
            ramble.config.config.update_config(
                namespace.software, software_dict, scope=self.ws_file_config_scope_name()
            )
        else:
            workspace_dict = self._get_workspace_dict()
            ws_software = workspace_dict[namespace.ramble].setdefault(
                namespace.software, ryaml.ryaml_dict()
            )
            ws_software[namespace.environments] = environments

    def manage_packages(
        self,
        pkg_name,
        pkg_spec="",
        compiler_pkg=None,
        compiler_spec=None,
        package_manager_prefix=None,
        remove=False,
        overwrite=False,
    ):
        """Manage workspace package definitions

        Create, remove, update, or augment package definitions.

        Args:
            pkg_name (str): Name of package to manipulate
            pkg_spec (str): Package spec for the package manager
            compiler_pkg (str): Name of the package to use as a compiler for this package
            compiler_spec (str): When this package is used as a compiler for
                                 another, the string to refer to this package.
            package_manager_prefix (str): A package manager specific prefix to
                                          apply to package attribute definitions
            remove (bool): Whether the named package should be removed from the workspace
            overwrite (bool): Whether colliding definitions should be overwritten
        """

        software_dict = copy.deepcopy(ramble.config.get(namespace.software))

        if namespace.packages in software_dict:
            packages = software_dict[namespace.packages]
        else:
            packages = None

        # Ensure package dict is an ryaml_dict, for formatting
        if not packages:
            software_dict[namespace.packages] = ryaml.ryaml_dict()
            packages = software_dict[namespace.packages]

        if remove:
            if pkg_name in packages:
                del packages[pkg_name]
        else:
            if not pkg_spec:
                logger.die("Cannot define a package without a --pkg-spec attribute")

            pkg_def = ryaml.ryaml_dict()
            prefix = ""
            if package_manager_prefix:
                prefix = f"{package_manager_prefix}_"

            pkg_def[f"{prefix}{namespace.pkg_spec}"] = pkg_spec
            if compiler_pkg:
                pkg_def[f"{prefix}{namespace.compiler}"] = compiler_pkg

            if compiler_spec:
                pkg_def[f"{prefix}{namespace.compiler_spec}"] = compiler_spec

            if pkg_name in packages:
                for attr, val in packages[pkg_name].items():
                    if attr in pkg_def and pkg_def[attr] != val and not overwrite:
                        logger.warn(
                            f"Cannot overwrite existing value of {attr} without --overwrite"
                        )
                        del pkg_def[attr]
            else:
                packages[pkg_name] = ryaml.ryaml_dict()

            for attr, val in pkg_def.items():
                packages[pkg_name][attr] = val

        if not self.dry_run:
            ramble.config.config.update_config(
                namespace.software, software_dict, scope=self.ws_file_config_scope_name()
            )
        else:
            workspace_dict = self._get_workspace_dict()
            ws_software = workspace_dict[namespace.ramble].setdefault(
                namespace.software, ryaml.ryaml_dict()
            )
            ws_software[namespace.packages] = packages

    def squash_and_print_config(self, included_section=None, excluded_section=None):
        workspace_dict = self._get_workspace_dict()

        # Remove includes if they were defined before.
        if namespace.include in workspace_dict[namespace.ramble]:
            del workspace_dict[namespace.ramble][namespace.include]

        for section in ramble.config.section_schemas:
            keep = True

            if included_section:
                keep = False
                for pattern in included_section:
                    if fnmatch.fnmatch(section, pattern):
                        keep = True

            if excluded_section:
                for pattern in excluded_section:
                    if fnmatch.fnmatch(section, pattern):
                        keep = False

            if keep:
                section_dict = ramble.config.get(section)
                if section_dict:
                    workspace_dict[namespace.ramble][section] = section_dict

        print(f"\n{ryaml.dump(workspace_dict, Dumper=ryaml.OrderedLineDumper)}")

    def add_experiments(
        self,
        application,
        workload_name_variable,
        workload_filters,
        include_default_variables,
        default_variable_value,
        variable_filters,
        variable_definitions,
        variant_definitions,
        experiment_name,
        zips=None,
        matrix=None,
        overwrite=False,
    ):
        """Add new experiments to this workspace

        Iterate over the workloads of the input application and define new
        experiments for each workload that matches any filter provided in
        workload_filters.

        Args:
            application (str): Name of application to define experiments for
            workload_name_variable (str): Name of variable to contain workload names,
                                          if the workload names should be collapsed
            workload_filters (list(str)): List of filters to downselect workloads with
            include_default_variables (bool): Whether to include default variables in the
                                              resulting config or not
            default_variable_value (str): Default value to set undefined variables to
            variable_filters (list(str)): List of filters to downselect variables with
            variable_definitions (list(str)): List of variable definitions to use
                                              within generated experiments
            variant_definitions (list(str)): List of variant definitions to use
                                             within generated experiments
            experiment_name (str): The name of the experiments to add
            zips (list(str) | None): List of strings representing zips to define, in the
                              format zipname=[var1,var2,var3]
            matrix (str): String representing a matrix to define within the
                          experiment in the format of var1,var2,var3.
            overwrite (bool): Whether to overwrite existing definitions that
                              collide with new definitions or not.
        """

        if zips is None:
            zips = []

        def yaml_add_comment_before_key(
            base, key, comment, column=None, clear=False, start_char="#"
        ):
            """
            Insert a comment before the provided key within the base commented
            object.

            Args:
                base: Typically a CommentedMap, but the object comments should
                      be added to
                key: Key in base object to inject the comment before.
                column (int): Column to start the comment at. If not specified,
                              will use previously defined comments to determine
                              indentation.
                clear (bool): Whether to clear previous comments or not
                start_char (str): Character to begin the comment with
            """
            key_comment = base.ca.items.setdefault(key, [None, [], None, None])

            if clear:
                key_comment[1] = []
            comment_list = key_comment[1]

            if comment:
                comment_start = f"{start_char} "
                if comment[-1] == "\n":
                    comment = comment[:-1]  # strip final newline if there
            else:
                comment_start = f"{start_char}"

            if column is None:
                if comment_list:
                    # if there already are other comments get the column from them
                    column = comment_list[-1].start_mark.column
                else:
                    column = 0

            start_mark = yaml.error.CommentMark(column)

            comment_list.append(
                yaml.tokens.CommentToken(comment_start + comment + "\n", start_mark, None)
            )

            return base

        def process_definitions(definitions, def_type="variable"):
            def_dict = {}
            for definition in definitions:
                m = _DEF_REGEX.search(definition)

                if m:
                    key = definition[0 : m.start()]
                    value = list_str_to_list(definition[m.end() :])
                    if isinstance(value, str):
                        value = strip_quotes(value)
                    def_dict[key] = value
                else:
                    logger.die(
                        f"Invalid {def_type} definition provided: {definition}. "
                        + "Accepted form is 'key=value'"
                    )
            return def_dict

        edited = False

        workspace_vars = ramble.config.get(namespace.variables)
        apps_dict = copy.deepcopy(ramble.config.get(namespace.application))

        app_inst = ramble.repository.get(application)

        exp_context = ramble.context.Context()
        exp_context.context_name = experiment_name

        app_inst.variables = {}
        app_inst.expander = ramble.expander.Expander({}, None)

        exp_context.variables = process_definitions(variable_definitions, def_type="variable")
        exp_context.variants = process_definitions(variant_definitions, def_type="variant")

        if application not in apps_dict:
            apps_dict[application] = ryaml.ryaml_dict()
            apps_dict[application][namespace.workload] = ryaml.ryaml_dict()

        workloads_dict = apps_dict[application][namespace.workload]

        exp_context.zips = process_definitions(zips, def_type="zip")

        if matrix:
            exp_context.matrices.append(list(matrix.split(",")))

        # Unpack all workload names from `when` sets
        all_workload_names = set()
        for workloads in app_inst.workloads.values():
            for workload in workloads:
                all_workload_names.add(workload)

        workload_names = []
        matched_filter = False
        for workload in all_workload_names:
            add_workload = False
            for wl_filter in workload_filters:
                if fnmatch.fnmatch(workload, wl_filter):
                    add_workload = True
                    matched_filter = True
                    break

            # Don't add this experiment if it already exists in the workspace
            if add_workload:
                if application in apps_dict:
                    subdict = apps_dict[application]
                    if namespace.workload in subdict:
                        subdict = subdict[namespace.workload]
                        if workload in subdict:
                            subdict = subdict[workload]
                            if namespace.experiment in subdict:
                                subdict = subdict[namespace.experiment]
                                if experiment_name in subdict:
                                    exp_name = f"{application}.{workload}.{experiment_name}"
                                    if not overwrite:
                                        logger.warn(
                                            f"Experiment {exp_name} is defined already. "
                                            + "To overwrite, use '--overwrite'"
                                        )
                                    add_workload = overwrite

            if add_workload:
                workload_names.append(workload)

        if not matched_filter:
            if len(workload_filters) == 1:
                filter_msg = f"filter '{workload_filters[0]}'"
            else:
                filters_str = ", ".join(f"'{f}'" for f in workload_filters)
                filter_msg = f"filters {filters_str}"
            logger.die(f"No workloads match {filter_msg} in application {application}")

        if not workload_names:
            logger.die(
                f"All matching experiments are already defined in application {application}. "
                "To overwrite, use '--overwrite'"
            )

        if workload_name_variable:
            exp_context.variables[workload_name_variable] = workload_names.copy()
            workload_names = [ramble.expander.Expander.expansion_str(workload_name_variable)]

        self.software_environments = ramble.software_environments.SoftwareEnvironments(self)
        is_dry_run = self.dry_run
        self.dry_run = True
        for workload_name in workload_names:
            edited = True
            missing_vars = set()
            default_vars = {}
            default_env_vars = {}
            exp_set = ramble.experiment_set.ExperimentSet(self)
            exp_list = exp_set.render_experiment_set(
                app_inst.name,
                workload_name,
                exp_context,
                warn_validation=False,
                die_on_validate_error=False,
            )

            for exp_inst in exp_list:
                missing_exp_vars = {
                    var
                    for var in exp_inst.keywords.all_required_keys()
                    if var not in exp_inst.variables
                }
                missing_exp_vars = missing_exp_vars | exp_inst.missing_mpi_variables
                missing_vars = missing_vars | missing_exp_vars
                if include_default_variables:
                    default_vars.update(exp_inst.selected_variables)
                    default_env_vars.update(exp_inst.selected_environment_variables)

            if workload_name not in workloads_dict:
                workloads_dict[workload_name] = {namespace.experiment: {}}

            exps_dict = workloads_dict[workload_name][namespace.experiment]
            exps_dict[experiment_name] = ryaml.ryaml_dict()
            exp_dict = exps_dict[experiment_name]

            if exp_context.variants:
                exp_dict[namespace.variants] = ryaml.ryaml_dict()
                variants_dict = exp_dict[namespace.variants]
                for name, val in exp_context.variants.items():
                    variants_dict[name] = val

            if namespace.variables not in exp_dict:
                exp_dict[namespace.variables] = yaml.comments.CommentedMap()

            vars_dict = exp_dict[namespace.variables]

            # Ensure required variables are defined
            for key in sorted(missing_vars):
                if key not in workspace_vars and key not in exp_context.variables:
                    vars_dict[key] = default_variable_value

            # Only extract variable defaults if requested.
            # This is mutually exclusive with workload_name_variable
            if include_default_variables:
                if default_vars:
                    first_var = len(vars_dict) == 0
                    for var in default_vars.values():
                        keep_var = False
                        for var_filter in variable_filters:
                            if fnmatch.fnmatch(var.name, var_filter):
                                keep_var = True
                                break

                        if keep_var:
                            vars_dict[var.name] = var.default

                            # Add blank line before all variables except
                            # the first
                            if first_var:
                                first_var = False
                            else:
                                yaml_add_comment_before_key(
                                    vars_dict, var.name, "", column=0, start_char=""
                                )
                            if var.description:
                                yaml_add_comment_before_key(
                                    vars_dict, var.name, var.description, column=16
                                )
                            if var.values and (len(var.values) > 1 or var.values[0] is not None):
                                yaml_add_comment_before_key(
                                    vars_dict,
                                    var.name,
                                    f"Suggested values: {var.values}",
                                    column=16,
                                )

                if default_env_vars:
                    exp_dict[namespace.env_var] = ryaml.ryaml_dict()
                    env_vars_dict = exp_dict[namespace.env_var]

                    for env_var in default_env_vars.values():
                        action = env_var.method
                        if action == "append":
                            if "append" not in env_vars_dict:
                                env_vars_dict["append"] = []

                            append_list = env_vars_dict["append"]
                            target_vars = None
                            for group in append_list:
                                if (
                                    "var-separator" in group
                                    and group["var-separator"] == env_var.separator
                                ):
                                    target_vars = group["vars"]
                                    break

                            if target_vars is None:
                                append_group = ryaml.ryaml_dict()
                                append_group["var-separator"] = env_var.separator
                                append_group["vars"] = ryaml.ryaml_dict()
                                append_list.append(append_group)
                                target_vars = append_group["vars"]

                            target_vars[env_var.name] = env_var.value
                        elif action == "prepend":
                            if "prepend" not in env_vars_dict:
                                prepend_group = ryaml.ryaml_dict()
                                prepend_group["paths"] = ryaml.ryaml_dict()
                                env_vars_dict["prepend"] = [prepend_group]

                            env_vars_dict["prepend"][0]["paths"][env_var.name] = env_var.value
                        else:
                            if "set" not in env_vars_dict:
                                env_vars_dict["set"] = ryaml.ryaml_dict()

                            env_vars_dict["set"][env_var.name] = env_var.value

            # Add any variables that are defined to the variables dict
            if exp_context.variables:
                vars_dict.update(exp_context.variables)

            if exp_context.zips:
                if namespace.zips not in exp_dict:
                    exp_dict[namespace.zips] = exp_context.zips.copy()

            if exp_context.matrices:
                if namespace.matrix not in exp_dict:
                    exp_dict[namespace.matrix] = exp_context.matrices.copy()[0]

        self.dry_run = is_dry_run
        if edited and not self.dry_run:
            ramble.config.config.update_config(
                namespace.application, apps_dict, scope=self.ws_file_config_scope_name()
            )
        elif edited:
            workspace_dict = self._get_workspace_dict()
            workspace_dict[namespace.ramble][namespace.application] = apps_dict

    def concretize(self, force=False, quiet=False, include_injected=False):
        """Concretize software definitions for defined experiments

        Extract suggested software for experiments defined in a workspace, and
        ensure the software environments are defined properly.

        Args:
            force (bool): Whether to overwrite conflicting definitions of named packages or not
            quiet (bool): Whether to silently ignore conflicts or not
            include_injected (bool): Whether to include inject_if_missing packages/compilers
                in configuration

        """
        full_software_dict = copy.deepcopy(ramble.config.get(namespace.software))

        if (
            namespace.packages not in full_software_dict
            or not full_software_dict[namespace.packages]
        ):
            full_software_dict[namespace.packages] = ryaml.ryaml_dict()
        if (
            namespace.environments not in full_software_dict
            or not full_software_dict[namespace.environments]
        ):
            full_software_dict[namespace.environments] = ryaml.ryaml_dict()

        packages_dict = full_software_dict[namespace.packages]
        environments_dict = full_software_dict[namespace.environments]
        newly_created_packages = set()

        self.software_environments = ramble.software_environments.SoftwareEnvironments(self)

        experiment_set = self.build_experiment_set(
            die_on_validate_error=False, check_environments=False
        )

        force_prefix = False
        pkgman_prefixes = set()
        for _, app_inst, _ in experiment_set.all_experiments():
            app_inst.build_modifier_instances()
            app_inst.define_variables_for_template_path()
            if app_inst.package_manager is not None:
                pkgman_prefixes.add(app_inst.package_manager.spec_prefix)
                force_prefix = force_prefix or not app_inst.package_manager.allow_unprefixed_specs

        force_prefix = force_prefix or len(pkgman_prefixes) > 1

        for _, app_inst, _ in experiment_set.all_experiments():
            env_name = app_inst.expander.expand_var_name(ramble.keywords.keywords.env_name)

            if app_inst.package_manager is None:
                continue

            compiler_packages = app_inst.package_manager.get_experiment_compilers(
                app_inst=app_inst, prefixed=force_prefix
            )
            for comp, definitions in compiler_packages.items():
                for info in definitions:
                    # Avoid writing inject_if_missing compilers to workspace config
                    # by default (include_injected=False) as they are resolved at runtime.
                    if info.inject_if_missing and not include_injected:
                        continue

                    if (
                        not quiet
                        and comp in packages_dict
                        and info.conflict_dict(packages_dict[comp])
                    ):
                        logger.debug(f"  Spec 1: {str(info)}")
                        logger.debug(f"  Spec 2: {str(packages_dict[comp])}")
                        raise RambleConflictingDefinitionError(
                            f"Compiler {comp} would be defined " "in multiple conflicting ways"
                        )

                    if comp not in packages_dict or (force and comp not in newly_created_packages):
                        newly_created_packages.add(comp)
                        packages_dict[comp] = ryaml.ryaml_dict()

                    compiler_packages[comp] = False
                    packages_dict[comp].update(info.to_dict(apply_prefix=force_prefix))

            logger.debug(f"Trying to define packages for {env_name}")
            app_packages = []
            if env_name in environments_dict:
                if namespace.packages in environments_dict[env_name]:
                    app_packages = environments_dict[env_name][namespace.packages].copy()

            defined_pm_packages = set()
            for pkg in app_packages:
                if pkg in packages_dict and isinstance(packages_dict[pkg], dict):
                    pkg_spec = None
                    for key, val in packages_dict[pkg].items():
                        if key == "pkg_spec" or key.endswith("_pkg_spec"):
                            pkg_spec = val
                            break
                    if pkg_spec:
                        pm_package_name = app_inst.package_manager.package_name_from_spec(pkg_spec)
                        if pm_package_name:
                            defined_pm_packages.add(pm_package_name)

            software_packages = app_inst.package_manager.get_experiment_specs(
                app_inst=app_inst, prefixed=force_prefix
            )
            specs_to_process = [
                (spec_name, info)
                for spec_name, definitions in software_packages.items()
                for info in definitions
            ]

            # Sort specs: inject_if_missing=False first
            specs_to_process.sort(key=lambda x: x[1].inject_if_missing)

            for spec_name, info in specs_to_process:
                logger.debug(f"    Found spec: {spec_name}")
                pm_package_name = None
                if info.pkg_spec:
                    pm_package_name = app_inst.package_manager.package_name_from_spec(
                        info.pkg_spec
                    )

                # If an inject_if_missing spec is already defined by the application or
                # workspace, it will not be injected and should be skipped before marking
                # its compiler as used.
                if (
                    info.inject_if_missing
                    and pm_package_name
                    and pm_package_name in defined_pm_packages
                ):
                    logger.debug(
                        f"    Skipping inject_if_missing spec {spec_name} "
                        f"because package {pm_package_name} is already defined."
                    )
                    continue

                # Check for usage of compilers
                expanded_compiler = app_inst.expander.expand_var(info.compiler)
                if expanded_compiler in compiler_packages:
                    compiler_packages[expanded_compiler] = True

                # Avoid writing inject_if_missing packages to workspace config
                # by default (include_injected=False) as they are resolved at runtime.
                if info.inject_if_missing and not include_injected:
                    continue

                if (
                    not quiet
                    and spec_name in packages_dict
                    and info.conflict_dict(packages_dict[spec_name])
                ):
                    logger.debug(f"  Spec 1: {str(info)}")
                    logger.debug(f"  Spec 2: {str(packages_dict[spec_name])}")
                    raise RambleConflictingDefinitionError(
                        f"Package {spec_name} would be defined in multiple " "conflicting ways"
                    )

                if spec_name not in packages_dict or (
                    force and spec_name not in newly_created_packages
                ):
                    packages_dict[spec_name] = ryaml.ryaml_dict()

                packages_dict[spec_name].update(info.to_dict(apply_prefix=force_prefix))

                if spec_name not in app_packages:
                    app_packages.append(spec_name)

                if pm_package_name:
                    defined_pm_packages.add(pm_package_name)

            if app_packages:
                if env_name not in environments_dict:
                    environments_dict[env_name] = ryaml.ryaml_dict()

                environments_dict[env_name][namespace.packages] = app_packages.copy()

            # Ensure all compilers in this experiment are used.
            comp_list = []
            for name, used in compiler_packages.items():
                if not used and (name in packages_dict or include_injected):
                    comp_list.append(name)
            if comp_list:
                logger.warn(
                    "Unused compiler(s) found in experiment: "
                    + app_inst.expander.experiment_namespace
                )
                logger.warn(f"   {comp_list}")

        ramble.config.config.update_config(
            namespace.software, full_software_dict, scope=self.ws_file_config_scope_name()
        )

        self.software_environments = None

        return

    def default_results(self):
        res = {}

        if self.workspace_hash:
            res["workspace_hash"] = self.workspace_hash
        else:
            try:
                with open(os.path.join(self.root, self.hash_file_name), encoding="utf-8") as f:
                    res["workspace_hash"] = f.readline().rstrip()
            except OSError:
                res["workspace_hash"] = "Unknown.."

        res["workspace_name"] = self.name
        res["metadata"] = self.metadata
        res["ramble_version"] = ramble.util.version.get_version()
        res[namespace.experiment] = []

        return res

    def append_result(self, result):
        if not self.results:
            self.results = self.default_results()

        self.results[namespace.experiment].append(result)

    def insert_result(self, result, insert_before_exp):
        """Insert a result before a specified experiment"""

        def search_exp_index(results_list, exp_to_search):
            for i, exp in enumerate(results_list):
                if exp["name"] == exp_to_search:
                    return i
            return None

        if not self.results:
            self.results = self.default_results()

        insert_index = search_exp_index(self.results[namespace.experiment], insert_before_exp)

        logger.debug(f"Attempting to insert result before experiment {insert_before_exp}")
        if insert_index is not None:
            self.results[namespace.experiment].insert(insert_index, result)
        else:
            logger.debug(f"Could not find {insert_before_exp}, appending result to end instead.")
            self.results[namespace.experiment].append(result)

    def symlink_result(self, out_file, latest_file):
        """
        Create symlink of result file so that results.latest.txt always points
        to the most recent analysis. This clobbers the existing link
        """

        from ramble.util.file_util import create_symlink

        create_symlink(out_file, latest_file)

    def write_software_info(self, f, exp):
        f.write("  Software definitions:\n")
        for package_manager, packages in exp[ResultKeys.SOFTWARE].items():
            f.write(f"    {package_manager} packages:\n")
            if not packages:
                f.write("      None\n")
            else:
                # Dedupe entries that have the same version texts.
                # This can happen for instance if a package is built against different compilers.
                pkg_info_set = set()
                for pkg_info in packages:
                    text = pkg_info.to_version_text()
                    if text not in pkg_info_set:
                        f.write(f"      {text}\n")
                        pkg_info_set.add(text)

    def dump_tables(self, experiment_set, filters):
        tables_config = ramble.config.get("tables", [])

        if tables_config:
            for table_conf in tables_config:
                self.results_tables.add_table_template(table_conf)

        if self.results_tables.num_tables > 0:
            self.results_tables.build_tables(experiment_set, filters)

            fs.mkdirp(self.tables_dir)
            self.results_tables.output_tables(self.tables_dir, self.date_string())

    def _create_result_symlinks(self, out_file, latest_base, file_extension, symlinks_updated):
        latest_file = os.path.join(self.results_dir, latest_base + file_extension)
        symlinks_updated.append(latest_file)
        self.symlink_result(out_file, latest_file)

        # Allow one simlink to the latest result in the top level for backwards compat
        latest_file_parent = os.path.join(self.root, latest_base + file_extension)
        self.symlink_result(out_file, latest_file_parent)

    def dump_results(
        self, output_formats=None, print_results=False, summary_only=False, fom_origin_types=None
    ):
        """
        Write out result file in desired format

        This attempts to avoid the loss of previous results data by appending
        the datetime to the filename, but is willing to clobber the file
        results.latest.<extension>

        """

        if output_formats is None:
            output_formats = ramble.config.get("config:analyze_formats") or ["text"]

        if not self.results:
            self.results = {}

        results = _filter_results(
            self.results, summary_only=summary_only, fom_origin_types=fom_origin_types
        )
        fs.mkdirp(self.results_dir)

        results_written = []
        symlinks_updated = []

        dt = self.date_string()
        inner_delim = "."
        filename_base = "results" + inner_delim + dt
        latest_base = "results" + inner_delim + "latest"

        software_key = ramble.experiment_result._OUTPUT_MAPPING[namespace.software]

        if "text" in output_formats:

            file_extension = ".txt"
            out_file = os.path.join(self.results_dir, filename_base + file_extension)

            results_written.append(out_file)

            with open(out_file, "w+", encoding="utf-8") as f:
                f.write(f"From Workspace: {self.name} (hash: {results['workspace_hash']})\n")
                if namespace.experiment in results:
                    for exp in results[namespace.experiment]:
                        f.write(f"Experiment {exp[ResultKeys.NAME]} figures of merit:\n")
                        f.write(f"  Status = {exp[keywords.RAMBLE_STATUS]}\n")
                        if ResultKeys.TAGS in exp:
                            f.write(f"  Tags = {exp[ResultKeys.TAGS]}\n")

                        if (
                            exp[ResultKeys.N_REPEATS] > 0
                        ):  # this is a base exp with summary of repeats
                            for context in exp[ResultKeys.CONTEXTS]:
                                f.write(f'  {context["display_name"]} figures of merit:\n')

                                fom_summary = {}
                                for fom in context["foms"]:
                                    name = fom["name"]
                                    if name not in fom_summary:
                                        fom_summary[name] = []
                                    stat_name = fom["origin_type"]
                                    if not stat_name.startswith(f"summary{NS_SEPARATOR}"):
                                        display_name = "value"
                                    else:
                                        display_name = stat_name
                                    value = fom["value"]
                                    units = fom["units"]
                                    output = f"{display_name} = {value} {units}\n"
                                    fom_summary[name].append(output)

                                for fom_name, fom_val_list in fom_summary.items():
                                    f.write(f"    {fom_name}:\n")
                                    for fom_val in fom_val_list:
                                        f.write(f"      {fom_val.strip()}\n")

                            if exp.get(software_key):
                                self.write_software_info(f, exp)

                        else:
                            for context in exp[ResultKeys.CONTEXTS]:
                                f.write(f'  {context["display_name"]} figures of merit:\n')
                                for fom in context["foms"]:
                                    name = fom["name"]
                                    if fom["origin_type"] == "modifier":
                                        delim = NS_SEPARATOR
                                        mod = fom["origin"]
                                        name = f"{fom['origin_type']}{delim}{mod}{delim}{name}"

                                    output = f"{name} = {fom['value']} {fom['units']}"
                                    f.write(f"    {output.strip()}\n")

                            if exp.get(software_key):
                                self.write_software_info(f, exp)

                        if exp[ResultKeys.VARIANTS]:
                            f.write("  Experiment variants:\n")
                            for variant in exp[ResultKeys.VARIANTS]:
                                f.write(f"  - {variant}\n")

                        if exp[ResultKeys.SUCCESS_CRITERIA]:
                            f.write("  Success criteria summary:\n")
                            for name, result in exp[ResultKeys.SUCCESS_CRITERIA].items():
                                f.write(f"    {name} = {result}\n")
                else:
                    logger.msg("No results to write")

            self._create_result_symlinks(out_file, latest_base, file_extension, symlinks_updated)

        serialized_results = (
            _serialize_results_software(results)
            if "json" in output_formats or "yaml" in output_formats
            else None
        )

        if "json" in output_formats:
            file_extension = ".json"
            out_file = os.path.join(self.results_dir, filename_base + file_extension)
            results_written.append(out_file)
            with open(out_file, "w+", encoding="utf-8") as f:
                json_util.dump(serialized_results, f)
            self._create_result_symlinks(out_file, latest_base, file_extension, symlinks_updated)

        if "yaml" in output_formats:
            file_extension = ".yaml"
            out_file = os.path.join(self.results_dir, filename_base + file_extension)
            results_written.append(out_file)

            with open(out_file, "w+", encoding="utf-8") as f:
                ryaml.dump(serialized_results, stream=f)

            self._create_result_symlinks(out_file, latest_base, file_extension, symlinks_updated)

        if not results_written:
            logger.die("Results were not written.")

        logger.all_msg("Results are written to:")
        for out_file in results_written:
            logger.all_msg(f"  {out_file}")
        logger.all_msg("Symlinks updated:")
        for symlink_path in symlinks_updated:
            logger.all_msg(f"  {symlink_path}")

        if print_results:
            with open(results_written[0], encoding="utf-8") as f:
                # Print directly to screen to avoid cluttering the analyze log
                logger.screen_msg(f"Results from the analysis pipeline:\n{f.read()}")

        return filename_base

    def create_mirror(self, mirror_root):
        parsed_url = url_util.parse(mirror_root)
        self.mirror_path = url_util.local_file_path(parsed_url)
        self.mirror_existed = web_util.url_exists(self.mirror_path)
        self.input_mirror_path = os.path.join(self.mirror_path, WORKSPACE_INPUT_PATH)
        self.software_mirror_path = os.path.join(self.mirror_path, WORKSPACE_SOFTWARE_PATH)
        mirror_dirs = [self.mirror_path, self.input_mirror_path, self.software_mirror_path]
        for subdir in mirror_dirs:
            if not os.path.isdir(subdir):
                try:
                    fs.mkdirp(subdir)
                except OSError as e:
                    raise ramble.mirror.MirrorError(f"Cannot create directory '{subdir}':") from e

        self.software_mirror_stats = MirrorStats()
        self.input_mirror_stats = MirrorStats()
        self.input_mirror_cache = ramble.caches.MirrorCache(self.input_mirror_path)

    def simplify_variables(self):
        """Simplify variable sections in workspace configuration file"""

        def _remove_scoped_variables(scope_name: str, used_variables: Set) -> bool:
            """Remove unused variables from a specific workspace scope.

            Args:
                scope_name (str): Name of scope to remove definitions from.
                used_variables (set): Set of used definitions that should be kept.
            """

            changed = False

            # Delete unused variables from requested scope.
            to_remove = set()
            scope_section = self._get_scope_section(scope_name)

            if scope_section is None:
                return changed

            if namespace.variables in scope_section:
                for var in scope_section[namespace.variables]:
                    if var not in used_variables:
                        to_remove.add(var)
                for var in to_remove:
                    del scope_section[namespace.variables][var]
                    changed = True

                if not scope_section[namespace.variables]:
                    del scope_section[namespace.variables]

            return changed

        # Build software environments to determine which variables are used
        self.software_environments = ramble.software_environments.SoftwareEnvironments(self)
        experiment_set = self.build_experiment_set()

        workspace_used_variables = set()

        prev_app = None
        prev_wl = None
        prev_exp = None

        app_used_vars = set()
        wl_used_vars = set()
        exp_used_vars = set()
        changed = False

        for _, app_inst, _ in experiment_set.all_experiments():
            app_inst.build_used_variables()

            if app_inst.repeats.is_repeat_base or app_inst.repeats.repeat_index is None:
                # Either there are no repeats, or this is the base
                if prev_exp is not None:
                    if _remove_scoped_variables(f"{prev_app}:{prev_wl}:{prev_exp}", exp_used_vars):
                        changed = True

                prev_exp = app_inst.variables[app_inst.keywords.experiment_template_name]
                exp_used_vars = set()

            if prev_wl != app_inst.variables[app_inst.keywords.workload_template_name]:
                if prev_wl is not None:
                    if _remove_scoped_variables(f"{prev_app}:{prev_wl}", wl_used_vars):
                        changed = True

                prev_wl = app_inst.variables[app_inst.keywords.workload_template_name]
                wl_used_vars = set()

            if prev_app != app_inst.variables[app_inst.keywords.application_name]:
                if prev_app is not None:
                    if _remove_scoped_variables(prev_app, app_used_vars):
                        changed = True

                prev_app = app_inst.variables[app_inst.keywords.application_name]
                app_used_vars = set()

            workspace_used_variables = workspace_used_variables.union(
                app_inst.expander._used_variables
            )
            app_used_vars = app_used_vars.union(app_inst.expander._used_variables)
            wl_used_vars = wl_used_vars.union(app_inst.expander._used_variables)
            exp_used_vars = exp_used_vars.union(app_inst.expander._used_variables)

        if prev_exp is not None:
            if _remove_scoped_variables(f"{prev_app}:{prev_wl}:{prev_exp}", exp_used_vars):
                changed = True

        if prev_wl is not None:
            if _remove_scoped_variables(f"{prev_app}:{prev_wl}", wl_used_vars):
                changed = True

        if prev_app is not None:
            if _remove_scoped_variables(prev_app, app_used_vars):
                changed = True

        if _remove_scoped_variables("workspace", workspace_used_variables):
            changed = True

        if changed:
            self.write_config(CONFIG_SECTION)
        else:
            logger.all_msg("No variables were changed.")

    def simplify_software(self):
        # First drop unused experiment templates from app dict so environments aren't rendered
        app_dict = copy.deepcopy(
            ramble.config.get(namespace.application, scope=self.ws_file_config_scope_name())
        )

        # Build experiment sets to determine which templates never get used
        self.software_environments = ramble.software_environments.SoftwareEnvironments(self)
        experiment_set = self.build_experiment_set()
        logger.debug("Software environments:")
        logger.debug(str(self.software_environments))

        for _, app_inst in experiment_set.template_experiments():
            if app_inst.is_template and not app_inst.has_generated_experiments:
                app = app_inst.expander.application_name
                wl = app_inst.expander.workload_name
                exp = app_inst.expander.experiment_name

                try:
                    app_dict[app][namespace.workload][wl][namespace.experiment].pop(exp)
                    if not app_dict[app][namespace.workload][wl][namespace.experiment]:
                        app_dict[app][namespace.workload][wl].pop(namespace.experiment)
                    if not app_dict[app][namespace.workload][wl]:
                        app_dict[app][namespace.workload].pop(wl)
                    if not app_dict[app][namespace.workload]:
                        app_dict[app].pop(namespace.workload)
                    if not app_dict[app]:
                        app_dict.pop(app)
                except KeyError:
                    continue

        ramble.config.config.update_config(
            namespace.application, app_dict, scope=self.ws_file_config_scope_name()
        )

        # Regenerate environments without the unused templates to see which env never get rendered
        self.software_environments = ramble.software_environments.SoftwareEnvironments(self)
        software_environments = self.software_environments
        experiment_set = self.build_experiment_set()

        changed = False

        software_dict = None
        package_dict = None
        environments_dict = None

        software_dict = copy.deepcopy(
            ramble.config.get(namespace.software, scope=self.ws_file_config_scope_name())
        )

        if namespace.packages in software_dict:
            package_dict = software_dict[namespace.packages]
        if namespace.environments in software_dict:
            environments_dict = software_dict[namespace.environments]

        logger.debug("Removing configurations that do not spark joy.")
        if package_dict:
            for pkg in software_environments.unused_packages():
                if pkg.name in package_dict:
                    logger.debug(f"Removing {pkg.name} from software packages")
                    package_dict.pop(pkg.name)
                    changed = True
        if environments_dict:
            for env in software_environments.unused_environments():
                if env.name in environments_dict:
                    logger.debug(f"Removing {env.name} from software environments")
                    environments_dict.pop(env.name)
                    changed = True

        if changed:
            ramble.config.config.update_config(
                namespace.software, software_dict, scope=self.ws_file_config_scope_name()
            )
        else:
            logger.all_msg("No changes were made to software configuration sections.")

    @property
    def latest_archive_path(self):
        return os.path.join(self.archive_dir, self.latest_archive)

    @property
    def latest_archive(self):
        if hasattr(self, "_latest_archive") and self._latest_archive:
            return self._latest_archive

        if os.path.exists(self.archive_dir):
            latest_link = os.path.join(self.archive_dir, "archive.latest")
            if os.path.islink(latest_link) and os.path.exists(latest_link):
                return os.path.basename(os.path.realpath(latest_link))

            archive_dirs = []

            for subdir in os.listdir(self.archive_dir):
                archive_path = os.path.join(self.archive_dir, subdir)
                if os.path.isdir(archive_path) and not os.path.islink(archive_path):
                    archive_dirs.append(archive_path)

            if archive_dirs:
                latest_path = max(archive_dirs, key=os.path.getmtime)
                return os.path.basename(latest_path)

        return None

    def date_string(self):
        now = datetime.datetime.now()
        return now.strftime("%Y-%m-%d_%H.%M.%S")

    def read_file_content(self, file_path):
        """Read and cache the file content

        This should only be used on files that are not modified during the lifetime of the
        workspace command execution.
        """
        if file_path in self._inmem_file_cache:
            return self._inmem_file_cache[file_path]
        with open(file_path, encoding="utf-8") as f:
            content = f.read()
        self._inmem_file_cache[file_path] = content
        return content

    @property
    def name(self):
        """Human-readable representation of the workspace.

        The name of the workspace is the basename of its path
        """
        return os.path.basename(self.path)

    @property
    def path(self):
        """Location of the workspace"""
        return self.root

    @property
    def active(self):
        """True if this workspace is currently active."""
        return _active_workspace and self.path == _active_workspace.path

    @property
    def internal_subdir(self):
        """Subdirectory for housing ramble internals"""
        return os.path.join(self.root, ".ramble-workspace")

    @property
    def _transaction_lock_path(self):
        """The location of the lock file used to synchronize multiple
        processes updating the same workspace.
        """
        return os.path.join(self.internal_subdir, "transaction_lock")

    @property
    def experiment_dir(self):
        """Path to the experiment directory"""
        return os.path.join(self.root, WORKSPACE_EXPERIMENT_PATH)

    @property
    def input_dir(self):
        """Path to the input directory"""
        return os.path.join(self.root, WORKSPACE_INPUT_PATH)

    @property
    def input_cache_path(self):
        """Path to the input cache file"""
        return os.path.join(self.input_dir, INPUT_CACHE_FILE_NAME)

    @property
    def software_dir(self):
        """Path to the software directory"""
        return os.path.join(self.root, WORKSPACE_SOFTWARE_PATH)

    @property
    def tables_dir(self):
        """Directory where workspace tables are stored"""
        return os.path.join(self.root, WORKSPACE_TABLES_PATH)

    @property
    def results_dir(self):
        """Directory where workspace results are stored"""
        return os.path.join(self.root, WORKSPACE_RESULTS_PATH)

    @property
    def log_dir(self):
        """Path to the logs directory"""
        return os.path.join(self.root, WORKSPACE_LOG_PATH)

    @property
    def config_dir(self):
        """Path to the configuration file directory"""
        return os.path.join(self.root, WORKSPACE_CONFIG_PATH)

    @property
    def auxiliary_software_dir(self):
        """Path to the auxiliary software files directory"""
        return os.path.join(self.config_dir, AUXILIARY_SOFTWARE_DIR_NAME)

    @property
    def shared_utilities_dir(self):
        """Path to the Ramble shared utilities directory"""
        return os.path.join(self.shared_dir, "utilities")

    @property
    def config_file_path(self):
        """Path to the configuration file directory"""
        return os.path.join(self.config_dir, CONFIG_FILE_NAME)

    @property
    def archive_dir(self):
        """Path to the archive directory"""
        return os.path.join(self.root, WORKSPACE_ARCHIVE_PATH)

    @property
    def shared_dir(self):
        """Path to the shared directory"""
        return os.path.join(self.root, WORKSPACE_SHARED_PATH)

    @property
    def deployments_dir(self):
        """Path to the deployments directory"""
        return os.path.join(self.root, WORKSPACE_DEPLOYMENTS_PATH)

    @property
    def named_deployment(self):
        """Path to the specific deployment directory"""
        return os.path.join(self.deployments_dir, self.deployment_name)

    @property
    def deployment_repos_dir(self):
        """Path to the specific deployment directory that contains all the repos"""
        return os.path.join(self.named_deployment, "object_repos")

    @property
    def shared_license_dir(self):
        """Path to the shared license directory"""
        return os.path.join(self.shared_dir, WORKSPACE_SHARED_LICENSE_PATH)

    def template_path(self, name):
        if name in self._templates:
            return os.path.join(self.config_dir, name + TEMPLATE_EXTENSION)
        return None

    def all_templates(self):
        """Iterator over each template in the workspace"""
        yield from sorted(self._templates.items())

    def all_auxiliary_software_files(self):
        """Iterator over each auxiliary software file"""
        yield from self._auxiliary_software_files.items()

    @classmethod
    def get_workspace_paths(cls, root):
        """Construct dictionary of path replacements for workspace"""
        workspace_path_replacements = {
            keywords.workspace_root: root,
            namespace.workspace: root,
            keywords.workspace_configs: os.path.join(root, WORKSPACE_CONFIG_PATH),
            keywords.workspace_software: os.path.join(root, WORKSPACE_SOFTWARE_PATH),
            "workspace_tables": os.path.join(root, WORKSPACE_TABLES_PATH),
            "workspace_results": os.path.join(root, WORKSPACE_RESULTS_PATH),
            keywords.workspace_logs: os.path.join(root, WORKSPACE_LOG_PATH),
            keywords.workspace_inputs: os.path.join(root, WORKSPACE_INPUT_PATH),
            keywords.workspace_experiments: os.path.join(root, WORKSPACE_EXPERIMENT_PATH),
            keywords.workspace_shared: os.path.join(root, WORKSPACE_SHARED_PATH),
            keywords.workspace_archives: os.path.join(root, WORKSPACE_ARCHIVE_PATH),
            keywords.workspace_deployments: os.path.join(root, WORKSPACE_DEPLOYMENTS_PATH),
        }

        return workspace_path_replacements

    def workspace_paths(self):
        """Dictionary of path replacements for workspace"""
        if not hasattr(self, "_workspace_path_replacements"):
            self._workspace_path_replacements = self.get_workspace_paths(self.root)

        return self._workspace_path_replacements

    def _get_scope_section(self, scope):
        base_section = None
        if scope == "workspace":
            base_section = self.config_sections["workspace"]["yaml"][namespace.ramble]

        else:
            scope_parts = scope.split(":")

            if (
                namespace.application
                not in self.config_sections["workspace"]["yaml"][namespace.ramble]
            ):
                return None

            base_section = self.config_sections["workspace"]["yaml"][namespace.ramble][
                namespace.application
            ]

            if len(scope_parts) >= 1:  # Extract application section
                if scope_parts[0] not in base_section:
                    logger.die(f"No application matches requested scope {scope_parts[0]}")
                base_section = base_section[scope_parts[0]]

            if len(scope_parts) >= 2:  # Extract workload section
                if scope_parts[1] not in base_section[namespace.workload]:
                    logger.die(
                        f"No workload matches requested scope {scope_parts[1]} "
                        f"in application {scope_parts[0]}"
                    )
                base_section = base_section[namespace.workload][scope_parts[1]]

            if len(scope_parts) >= 3:  # Extract experiment section
                joined_scope_part = ":".join(scope_parts[2:])
                if joined_scope_part not in base_section[namespace.experiment]:
                    logger.die(
                        f"No experiment matches requested scope {joined_scope_part} "
                        f"in application {scope_parts[0]} and workload {scope_parts[1]}"
                    )

                base_section = base_section[namespace.experiment][joined_scope_part]
        if base_section is None:
            logger.die(f"No scope matches requested scope of {scope}")
        return base_section

    def index_variables(self):
        """Construct a list of all variables in this workspace, and their associated scope.

        Returns:
            list[tuple]: List of tuples, of the form (scope, name, value)
        """
        base_section = self._get_scope_section("workspace")
        ws_vars = base_section.get(namespace.variables) or {}
        var_list = [("workspace", name, value) for name, value in ws_vars.items()]

        for workloads, application_context in self.all_applications():
            app_scope = application_context.context_name
            app_vars = application_context.variables or {}
            var_list.extend((app_scope, name, value) for name, value in app_vars.items())

            for experiments, workload_context in self.all_workloads(workloads):
                wl_scope = f"{app_scope}:{workload_context.context_name}"
                wl_vars = workload_context.variables or {}
                var_list.extend((wl_scope, name, value) for name, value in wl_vars.items())

                for _, experiment_context in self.all_experiments(experiments):
                    exp_scope = f"{wl_scope}:{experiment_context.context_name}"
                    exp_vars = experiment_context.variables or {}
                    var_list.extend((exp_scope, name, value) for name, value in exp_vars.items())
        return var_list

    def print_variables(self):
        """Print an indexed list of all variables in this workspace"""
        var_list = self.index_variables()

        logger.all_msg(f"Workspace contains {len(var_list)} variables.")
        logger.all_msg(
            "Additional variables may come from other config scopes or object definitions.\n\n"
        )

        prev_scope = None
        for idx, (scope, name, value) in enumerate(var_list):
            if scope != prev_scope:
                if prev_scope is not None:
                    logger.all_msg("")
                logger.all_msg(f"Variable scope: {scope}")
                prev_scope = scope
            logger.all_msg(f"{idx}: {name} = {value}")

    def add_variables(
        self,
        definitions: List[str],
        scope: Optional[str] = None,
        overwrite: bool = False,
        dry_run: bool = False,
    ):
        """Add variables to this workspace within a single scope

        Args:
            definitions: Variable definitions to add, each of the form 'name=value'.
                         A value of the form '[a, b, c]' is stored as a list.
                         A value of the form '{k1:v1, k2:v2}' is stored as a dict.
            scope: Scope to add variables within. Defaults to the workspace scope.
            overwrite: Whether to overwrite variables that already exist in the scope.
            dry_run: Whether to print the config instead of editing it, or to edit it directly.

        Returns:
            int: Number of variables added to workspace
        """
        if not definitions:
            raise RambleWorkspaceError(
                "Cannot add variables without any definitions. "
                "Definitions should be of the form 'name=value'."
            )

        if scope is None:
            scope = "workspace"

        # Parse and validate every definition before touching the config, so a
        # failed add leaves the workspace configuration untouched.
        new_vars = {}
        for definition in definitions:
            m = _DEF_REGEX.search(definition)
            name = definition[: m.start()].strip() if m else ""
            if m is None or not name:
                raise RambleWorkspaceError(
                    f"Invalid variable definition provided: {definition!r}. "
                    "Accepted form is 'name=value'."
                )

            if keywords.is_reserved(name):
                raise RambleWorkspaceError(
                    f"Cannot add variable '{name}'. This name is reserved by ramble."
                )

            # Parse value as a dict, list, or plain string in order
            raw_val = definition[m.end() :]
            try:
                value: Any = dict_str_to_dict(raw_val)
            except ValueError as err:
                raise RambleWorkspaceError(
                    f"Invalid dict variable definition {definition!r}: {err}"
                ) from err
            if isinstance(value, str):
                value = list_str_to_list(value)
                if isinstance(value, str):
                    value = strip_quotes(value)
            new_vars[name] = value

        base_section = self._get_scope_section(scope)

        if base_section is None:
            raise RambleWorkspaceError(
                f"No scope matches requested scope of {scope}. "
                "This workspace does not define any applications."
            )

        existing_vars = base_section.get(namespace.variables) or {}
        existing_names = [name for name in new_vars if name in existing_vars]
        if existing_names and not overwrite:
            raise RambleWorkspaceError(
                f"Variables {existing_names} already exist in scope '{scope}'. "
                "To overwrite, use '--overwrite'."
            )

        if not base_section.get(namespace.variables):
            base_section[namespace.variables] = ryaml.ryaml_dict()
        base_section[namespace.variables].update(new_vars)

        if not dry_run:
            self.write_config(CONFIG_SECTION)
        return len(new_vars)

    def remove_variables(
        self,
        remove_index: Optional[int] = None,
        scope_pattern: Optional[str] = None,
        name_patterns: Optional[List[str]] = None,
        dry_run: bool = False,
    ):
        """Remove an arbitrary number of variables from this workspace based
        on some input arguments.

        Variables are selected either by index or by pattern, never both.

        Args:
            remove_index: Index of variable to remove. Indices match ordering
                          from the output of print_variables. Cannot be
                          combined with the pattern arguments.
            scope_pattern: Pattern to select which scopes to remove variables from.
            name_patterns: List of patterns to select which variable names should
                           be removed. Defaults to ['*'] when scope_pattern is given.
            dry_run: Whether to print the config instead of editing it, or to
                     edit it directly.

        Returns:
            int: Number of variables removed
        """
        given_patterns = [
            arg_name
            for arg_name, pattern in (
                ("scope_pattern", scope_pattern),
                ("name_patterns", name_patterns),
            )
            if pattern is not None
        ]

        if remove_index is not None and given_patterns:
            raise RambleWorkspaceError(
                "Variables can be removed by index or by pattern, but not both. "
                f"Given index {remove_index!r} along with {', '.join(given_patterns)}."
            )

        var_list = self.index_variables()
        to_remove = []

        if remove_index is not None:
            if isinstance(remove_index, bool) or not isinstance(remove_index, int):
                raise RambleWorkspaceError(
                    "Cannot remove a variable without an integer index. "
                    f"Given index was {remove_index!r}"
                )

            if not var_list:
                raise RambleWorkspaceError(
                    f"Cannot remove variable index {remove_index}. "
                    "This workspace contains no variables."
                )

            if remove_index < 0 or remove_index >= len(var_list):
                valid_str = (
                    "Valid index is 0."
                    if len(var_list) == 1
                    else f"Valid indices are 0-{len(var_list) - 1}."
                )
                raise RambleWorkspaceError(
                    f"Variable index {remove_index} is outside of the range of variables. "
                    f"{valid_str} "
                    "Use `ramble workspace manage variables --list` to see indices."
                )

            scope, name, _ = var_list[remove_index]
            to_remove.append((scope, name))

        if scope_pattern is not None:
            patterns = name_patterns if name_patterns is not None else ["*"]

            for scope, name, _ in var_list:
                if fnmatch.fnmatch(scope, scope_pattern) and any(
                    fnmatch.fnmatch(name, p) for p in patterns
                ):
                    to_remove.append((scope, name))

        removed = 0

        for scope, name in to_remove:
            base_section = self._get_scope_section(scope)

            if base_section is not None and namespace.variables in base_section:
                base_vars = base_section[namespace.variables]
                if name in base_vars:
                    removed += 1
                    del base_vars[name]

                if not base_section[namespace.variables]:
                    del base_section[namespace.variables]

        if removed > 0 and not dry_run:
            self.write_config(CONFIG_SECTION)

        return removed

    def index_modifiers(self):
        """Construct a list of all modifiers in this workspace, and their associated scope.

        Returns:
            list[tuple]: List of tuples, of the form (scope, modifier_definition)
        """
        base_section = self._get_scope_section("workspace")
        ws_mods = base_section.get(namespace.modifiers, [])

        # Add workspace modifiers
        mod_list = [("workspace", mod) for mod in ws_mods]

        # Define scoped modifiers
        for workloads, application_context in self.all_applications():
            app_context = f"{application_context.context_name}"
            mod_list.extend((f"{app_context}", mod) for mod in application_context.modifiers)

            for experiments, workload_context in self.all_workloads(workloads):
                wl_context = f"{app_context}:{workload_context.context_name}"
                mod_list.extend((f"{wl_context}", mod) for mod in workload_context.modifiers)

                for _, experiment_context in self.all_experiments(experiments):
                    exp_context = f"{wl_context}:{experiment_context.context_name}"
                    mod_list.extend(
                        (f"{exp_context}", mod) for mod in experiment_context.modifiers
                    )

        return mod_list

    def print_modifiers(self):
        """Print an indexed list of all modifiers in this workspace"""
        mod_list = self.index_modifiers()

        logger.all_msg(f"Workspace contains {len(mod_list)} modifiers.")
        logger.all_msg("Additional modifiers may come from scopes outside of workspace")
        logger.all_msg("To see a complete list of these, use:")
        logger.all_msg("   ramble config get modifiers\n\n")

        prev_scope = None
        for idx, conf in enumerate(mod_list):
            scope = conf[0]
            entry = conf[1]
            if scope != prev_scope:
                if prev_scope is not None:
                    logger.all_msg("")
                logger.all_msg(f"Modifier scope: {scope}")
                prev_scope = scope
            name = entry["name"]
            mode_str = ""
            if "mode" in entry and entry["mode"] is not None:
                mode_str = f" -- Mode: {entry['mode']}"

            out_str = f"Name: {name}{mode_str}"

            logger.all_msg(f"{idx}: {out_str}")

    def remove_modifier(
        self,
        remove_index: Optional[int] = None,
        scope_pattern: Optional[str] = None,
        name_pattern: Optional[str] = None,
        mode_pattern: Optional[str] = None,
        dry_run: bool = False,
    ):
        """Remove an arbitrary number of modifiers from this workspace based
        on some input arguments.

        Modifiers are selected either by index or by pattern, never both.

        Args:
            remove_index: Index of modifier to remove. Indices match ordering
                          from the output of print_modifiers. Cannot be
                          combined with the pattern arguments.
            scope_pattern: Pattern to select which scopes to remove modifiers from.
                           If the pattern matches multiple scopes, each will
                           have matching modifiers removed from them.
            name_pattern: Pattern to select which modifier names should be removed.
                          Modifiers with matching names that are in included
                          scopes will be removed. If the scope doesn't match,
                          but the name does, the modifier will not be removed.
            mode_pattern: Pattern to select which modes should be removed. Only
                          Modifiers which match the scope and name patterns will be
                          considered for removal, but this can be used to downselect further.
            dry_run: Whether to print the config instead of editing it, or to edit it directly.

        Returns:
            int: Number of modifiers removed
        """
        given_patterns = [
            arg_name
            for arg_name, pattern in (
                ("scope_pattern", scope_pattern),
                ("name_pattern", name_pattern),
                ("mode_pattern", mode_pattern),
            )
            if pattern is not None
        ]

        if remove_index is not None and given_patterns:
            raise RambleWorkspaceError(
                "Modifiers can be removed by index or by pattern, but not both. "
                f"Given index {remove_index!r} along with {', '.join(given_patterns)}."
            )

        mod_list = self.index_modifiers()
        to_remove = []

        if remove_index is not None:
            # Note: bool is a subclass of int, but indexing with it is
            # certainly not intended, so reject it explicitly.
            if isinstance(remove_index, bool) or not isinstance(remove_index, int):
                raise RambleWorkspaceError(
                    "Cannot remove a modifier without an integer index. "
                    f"Given index was {remove_index!r}"
                )

            if not mod_list:
                raise RambleWorkspaceError(
                    f"Cannot remove modifier index {remove_index}. "
                    "This workspace contains no modifiers."
                )

            if remove_index < 0 or remove_index >= len(mod_list):
                valid_str = (
                    "Valid index is 0."
                    if len(mod_list) == 1
                    else f"Valid indices are 0-{len(mod_list) - 1}."
                )
                raise RambleWorkspaceError(
                    f"Modifier index {remove_index} is outside of the range of modifiers. "
                    f"{valid_str} "
                    "Use `ramble workspace manage modifiers --list` to see indices."
                )

            to_remove.append(mod_list[remove_index])

        if scope_pattern is not None:
            if name_pattern is None:
                name_pattern = "*"
            if mode_pattern is None:
                mode_pattern = "*"

            for mod_tup in mod_list:
                scope = mod_tup[0]
                mod_conf = mod_tup[1]
                if fnmatch.fnmatch(scope, scope_pattern):
                    if fnmatch.fnmatch(mod_conf["name"], name_pattern):
                        mod_mode = mod_conf.get("mode")
                        if mode_pattern == "*" or (
                            mod_mode is not None and fnmatch.fnmatch(mod_mode, mode_pattern)
                        ):
                            to_remove.append(mod_tup)

        removed = 0

        for mod_tup in to_remove:
            base_section = self._get_scope_section(mod_tup[0])

            if base_section is not None:
                base_mods = base_section[namespace.modifiers]
                remove_index = -1
                for idx, ws_mod in enumerate(base_mods):
                    if ws_mod == mod_tup[1]:
                        remove_index = idx
                        break
                if remove_index != -1:
                    removed += 1
                    del base_mods[remove_index]

                if not base_section[namespace.modifiers]:
                    del base_section[namespace.modifiers]

                if not dry_run:
                    self.write_config(CONFIG_SECTION)

        return removed

    def add_modifier(
        self,
        name_pattern: str,
        scope: Optional[str] = None,
        mode: Optional[str] = None,
        on_executable: Optional[str] = None,
        dry_run: bool = False,
    ):
        """Add an arbitrary number of modifiers to this workspace within a single scope

        Args:
            scope: Scope to add modifiers within. Defaults to the workspace scope.
            name_pattern: Pattern to determine which modifiers should be added.
                          If multiple modifiers match, all will be added with
                          the additional arguments.
            mode: Mode to set within the new modifier definitions
            on_executable: A list string to set for the on_executable
                           attribute of the new modifier definitions.
            dry_run: Whether to print the config instead of editing it, or to edit it directly.

        Returns:
            int: Number of modifiers added to workspace
        """
        if not isinstance(name_pattern, str) or not name_pattern:
            raise RambleWorkspaceError(
                "Cannot add a modifier without a name pattern. "
                f"Given name pattern was {name_pattern!r}. "
                "Use `ramble list --type modifiers` to see available modifiers."
            )

        if scope is None:
            scope = "workspace"

        # Resolve which modifiers to add before touching the config, so a
        # failed add leaves the workspace configuration untouched.
        spec_parts = name_pattern.partition("@")

        mod_type = ramble.repository.ObjectTypes.modifiers
        mod_objects = ramble.repository.all_object_names(object_type=mod_type)
        mod_names = [
            name
            for name in mod_objects
            if fnmatch.fnmatchcase(name.lower(), spec_parts[0].lower())
        ]

        if not mod_names:
            raise RambleWorkspaceError(
                f"No modifiers found matching name pattern of {name_pattern}. "
                "Use `ramble list --type modifiers` to see available modifiers."
            )

        on_exec_list = None
        if on_executable is not None:
            on_exec_list = ryaml.ryaml_list()
            on_exec_list.extend(on_executable[1:-1].split(","))

        base_section = self._get_scope_section(scope)

        if base_section is None:
            raise RambleWorkspaceError(
                f"No scope matches requested scope of {scope}. "
                "This workspace does not define any applications."
            )

        if namespace.modifiers not in base_section:
            base_section[namespace.modifiers] = ryaml.ryaml_list()

        added = 0
        for mod_name in mod_names:
            mod_def = ryaml.ryaml_dict()
            mod_def["name"] = mod_name
            if spec_parts[2]:
                mod_def["name"] += f"@{spec_parts[2]}"
            if mode is not None:
                mod_def["mode"] = mode
            if on_exec_list is not None:
                mod_def["on_executable"] = on_exec_list
            base_section[namespace.modifiers].append(mod_def)
            added += 1

        if not dry_run:
            self.write_config(CONFIG_SECTION)
        return added

    def index_success_criteria(self):
        """Construct a list of all success criteria in this workspace, and their associated scope.

        Returns:
            list[tuple]: List of tuples, of the form (scope, criteria_definition)
        """
        base_section = self._get_scope_section("workspace")
        ws_criteria = base_section.get(namespace.success, [])

        # Add workspace success criteria
        criteria_list = [("workspace", sc) for sc in ws_criteria]

        # Define scoped success criteria
        for workloads, application_context in self.all_applications():
            app_context = (
                f"{application_context.context_name}@{application_context.version}"
                if application_context.version
                else application_context.context_name
            )
            criteria_list.extend((app_context, sc) for sc in application_context.success_criteria)

            for experiments, workload_context in self.all_workloads(workloads):
                wl_context = f"{app_context}:{workload_context.context_name}"
                criteria_list.extend(
                    (f"{wl_context}", sc) for sc in workload_context.success_criteria
                )

                for _, experiment_context in self.all_experiments(experiments):
                    exp_context = f"{wl_context}:{experiment_context.context_name}"
                    criteria_list.extend(
                        (f"{exp_context}", sc) for sc in experiment_context.success_criteria
                    )

        return criteria_list

    def _object_success_criteria_by_scope(self):
        """Map each workspace config scope to object-level success criteria it covers."""
        scope_map = defaultdict(lambda: defaultdict(list))
        app_func_name = ramble.success_criteria.APPLICATION_FUNCTION_CRITERIA_NAME
        prev_sw_envs = self.software_environments
        try:
            experiment_set = self.build_experiment_set(
                die_on_validate_error=False, check_environments=False
            )
        except (Exception, SystemExit):
            return scope_map
        finally:
            self.software_environments = prev_sw_envs
        all_insts = list(experiment_set.experiments.values()) + list(
            experiment_set.chained_experiments.values()
        )
        for app_inst in all_insts:
            app_scope = app_inst.variables[app_inst.keywords.application_spec]
            wl_name = app_inst.variables[app_inst.keywords.workload_template_name]
            exp_name = app_inst.variables[app_inst.keywords.experiment_template_name]
            wl_scope = f"{app_scope}:{wl_name}"
            exp_scope = f"{wl_scope}:{exp_name}"
            resolved = {}
            for _, obj_inst in app_inst.objects():
                for when_set, crit_dict in getattr(obj_inst, "success_criteria", {}).items():
                    if app_inst.expander.satisfies(
                        when_set, variant_set=obj_inst.experiment_variants()
                    ):
                        for crit_name in crit_dict:
                            resolved.setdefault(crit_name, obj_inst.scoped_name)
            resolved.setdefault(app_func_name, app_inst.scoped_name)
            for crit_name, owner_name in resolved.items():
                for s in ("workspace", app_scope, wl_scope, exp_scope):
                    if owner_name not in scope_map[s][crit_name]:
                        scope_map[s][crit_name].append(owner_name)
        return scope_map

    def print_success_criteria(self):
        """Print an indexed list of all success criteria in this workspace"""
        criteria_list = self.index_success_criteria()
        overridden_map = self._object_success_criteria_by_scope() if criteria_list else {}

        logger.all_msg(f"Workspace contains {len(criteria_list)} success criteria.")
        logger.all_msg("Additional success criteria may come from scopes outside of workspace")
        logger.all_msg("To see a complete list of these, use:")
        logger.all_msg("   ramble config get success_criteria\n\n")

        prev_scope = None
        for idx, conf in enumerate(criteria_list):
            scope = conf[0]
            entry = conf[1]
            if scope != prev_scope:
                if prev_scope is not None:
                    logger.all_msg("")
                logger.all_msg(f"Success criteria scope: {scope}")
                prev_scope = scope
            name = entry.get("name", "")
            mode_str = ""
            if "mode" in entry and entry["mode"] is not None:
                mode_str = f" -- Mode: {entry['mode']}"

            override_str = ""
            overridden_owners = overridden_map.get(scope, {}).get(name, [])
            if overridden_owners:
                override_str = f" -- Overrides: {', '.join(overridden_owners)}"

            out_str = f"Name: {name}{mode_str}{override_str}"

            logger.all_msg(f"{idx}: {out_str}")

    def remove_success_criteria(
        self,
        remove_index: Optional[int] = None,
        scope_pattern: Optional[str] = None,
        name_pattern: Optional[str] = None,
        mode_pattern: Optional[str] = None,
        dry_run: bool = False,
    ):
        """Remove an arbitrary number of success criteria from this workspace
        based on some input arguments.

        Success criteria are selected either by index or by pattern, never both.

        Args:
            remove_index: Index of success criteria to remove. Indices match
                          ordering from the output of print_success_criteria.
                          Cannot be combined with the pattern arguments.
            scope_pattern: Pattern to select which scopes to remove success
                           criteria from.
            name_pattern: Pattern to select which success criteria names should
                          be removed.
            mode_pattern: Pattern to select which modes should be removed.
            dry_run: Whether to print the config instead of editing it, or to
                     edit it directly.

        Returns:
            int: Number of success criteria removed
        """
        given_patterns = [
            arg_name
            for arg_name, pattern in (
                ("scope_pattern", scope_pattern),
                ("name_pattern", name_pattern),
                ("mode_pattern", mode_pattern),
            )
            if pattern is not None
        ]

        if remove_index is not None and given_patterns:
            raise RambleWorkspaceError(
                "Success criteria can be removed by index or by pattern, but not both. "
                f"Given index {remove_index!r} along with {', '.join(given_patterns)}."
            )

        criteria_list = self.index_success_criteria()
        to_remove = []

        if remove_index is not None:
            if isinstance(remove_index, bool) or not isinstance(remove_index, int):
                raise RambleWorkspaceError(
                    "Cannot remove a success criteria without an integer index. "
                    f"Given index was {remove_index!r}"
                )

            if not criteria_list:
                raise RambleWorkspaceError(
                    f"Cannot remove success criteria index {remove_index}. "
                    "This workspace contains no success criteria."
                )

            if remove_index < 0 or remove_index >= len(criteria_list):
                valid_str = (
                    "Valid index is 0."
                    if len(criteria_list) == 1
                    else f"Valid indices are 0-{len(criteria_list) - 1}."
                )
                raise RambleWorkspaceError(
                    f"Success criteria index {remove_index} is outside of the range "
                    f"of success criteria. {valid_str} "
                    "Use `ramble workspace manage success-criteria --list` to see indices."
                )

            to_remove.append(criteria_list[remove_index])

        if given_patterns:
            if scope_pattern is None:
                scope_pattern = "*"
            if name_pattern is None:
                name_pattern = "*"
            if mode_pattern is None:
                mode_pattern = "*"

            for sc_tup in criteria_list:
                scope = sc_tup[0]
                sc_conf = sc_tup[1]
                if fnmatch.fnmatch(scope, scope_pattern):
                    if fnmatch.fnmatch(sc_conf.get("name", ""), name_pattern):
                        sc_mode = sc_conf.get("mode")
                        if mode_pattern == "*" or (
                            sc_mode is not None and fnmatch.fnmatch(sc_mode, mode_pattern)
                        ):
                            to_remove.append(sc_tup)

        removed = 0

        for sc_tup in to_remove:
            base_section = self._get_scope_section(sc_tup[0])

            if base_section is not None:
                base_criteria = base_section[namespace.success]
                remove_index = -1
                for idx, ws_sc in enumerate(base_criteria):
                    if ws_sc == sc_tup[1]:
                        remove_index = idx
                        break
                if remove_index != -1:
                    removed += 1
                    del base_criteria[remove_index]

                if not base_section[namespace.success]:
                    del base_section[namespace.success]

        if removed > 0 and not dry_run:
            self.write_config(CONFIG_SECTION)

        return removed

    def add_success_criteria(
        self,
        name: str,
        mode: str,
        scope: Optional[str] = None,
        match: Optional[str] = None,
        anti_match: Optional[str] = None,
        file: Optional[str] = None,
        fom_name: Optional[str] = None,
        fom_context: Optional[str] = None,
        formula: Optional[str] = None,
        overwrite: bool = False,
        dry_run: bool = False,
    ):
        """Add a success criteria to this workspace within a single scope

        Args:
            name: Name of the success criteria to add.
            mode: Mode of the success criteria ('string' or 'fom_comparison').
            scope: Scope to add the success criteria within. Defaults to 'workspace'.
            match: Regex pattern to match for mode='string'.
            anti_match: Regex pattern that must not match for mode='string'.
            file: Target file path for mode='string'.
            fom_name: FOM name pattern for mode='fom_comparison'.
            fom_context: FOM context pattern for mode='fom_comparison'.
            formula: Comparison formula for mode='fom_comparison'.
            overwrite: Whether to overwrite an existing criterion with the same name
                       in the target scope.
            dry_run: Whether to print the config instead of editing it, or to edit it directly.

        Returns:
            int: Number of success criteria added to workspace
        """
        if not isinstance(name, str) or not name:
            raise RambleWorkspaceError(
                f"Cannot add a success criteria without a name. Given name was {name!r}."
            )

        valid_modes = [
            ramble.success_criteria.SuccessCriteriaMode.STRING,
            ramble.success_criteria.SuccessCriteriaMode.FOM_COMPARISON,
        ]
        if not isinstance(mode, str) or mode not in valid_modes:
            raise RambleWorkspaceError(
                f"Mode {mode!r} is not valid. Valid values are {valid_modes}."
            )

        if mode == "string":
            if any(opt is not None for opt in (fom_name, fom_context, formula)):
                raise RambleWorkspaceError(
                    "fom_name, fom_context, and formula are only valid for mode='fom_comparison'."
                )
            if (match is None and anti_match is None) or (
                match is not None and anti_match is not None
            ):
                raise RambleWorkspaceError(
                    "Success criteria with mode='string' requires exactly one of "
                    "'match' or 'anti_match'."
                )
        elif mode == "fom_comparison":
            if any(opt is not None for opt in (match, anti_match, file)):
                raise RambleWorkspaceError(
                    "match, anti_match, and file are only valid for mode='string'."
                )
            if fom_name is None or formula is None:
                raise RambleWorkspaceError(
                    "Success criteria with mode='fom_comparison' requires both "
                    "'fom_name' and 'formula'."
                )

        if scope is None:
            scope = "workspace"

        base_section = self._get_scope_section(scope)

        if base_section is None:
            raise RambleWorkspaceError(
                f"No scope matches requested scope of {scope}. "
                "This workspace does not define any applications."
            )

        # Check for an existing criterion with the same name in the target scope
        existing_list = base_section.get(namespace.success, [])
        existing_idx: Optional[int] = None
        for idx, entry in enumerate(existing_list):
            if entry.get("name") == name:
                existing_idx = idx
                break

        if existing_idx is not None and not overwrite:
            raise RambleWorkspaceError(
                f"Success criteria '{name}' already exists in scope '{scope}'. "
                "To overwrite, use '--overwrite'."
            )

        # Reject duplicate names in overlapping ancestor/descendant scopes
        for existing_scope, entry in self.index_success_criteria():
            if existing_scope != scope and entry.get("name") == name:
                if (
                    scope == "workspace"
                    or existing_scope == "workspace"
                    or scope.startswith(f"{existing_scope}:")
                    or existing_scope.startswith(f"{scope}:")
                ):
                    raise RambleWorkspaceError(
                        f"Success criteria '{name}' already exists in overlapping scope "
                        f"'{existing_scope}'. Remove it first or choose a different name."
                    )

        sc_def = ryaml.ryaml_dict()
        sc_def["name"] = name
        sc_def["mode"] = mode
        for key, val in (
            ("match", match),
            ("anti_match", anti_match),
            ("file", file),
            ("fom_name", fom_name),
            ("fom_context", fom_context),
            ("formula", formula),
        ):
            if val is not None:
                sc_def[key] = val

        if existing_idx is not None:
            base_section[namespace.success][existing_idx] = sc_def
        else:
            if namespace.success not in base_section:
                base_section[namespace.success] = ryaml.ryaml_list()
            base_section[namespace.success].append(sc_def)

        if not dry_run:
            self.write_config(CONFIG_SECTION)
        return 1

    def add_include(self, new_include):
        """Add a new include to this workspace"""

        if (
            namespace.include
            not in self.config_sections[namespace.workspace]["yaml"][namespace.ramble]
        ):
            self.config_sections[namespace.workspace]["yaml"][namespace.ramble][
                namespace.include
            ] = []
        includes = self.config_sections[namespace.workspace]["yaml"][namespace.ramble][
            namespace.include
        ]
        includes.append(new_include)
        self.write_config(CONFIG_SECTION)

    def remove_include(self, index=None, pattern=None):
        """Remove one or more includes from this workspace.

        Args:
            index (int): (Optional) Numerical position of include to remove
            pattern (str): (Optional) String or pattern of include to remove.
                                Removes all matching includes.
        """

        if (
            namespace.include
            not in self.config_sections[namespace.workspace]["yaml"][namespace.ramble]
        ):
            return

        includes = self.config_sections[namespace.workspace]["yaml"][namespace.ramble][
            namespace.include
        ]
        changed = False

        if index is not None:
            if index < 0 or index >= len(includes):
                logger.die(
                    f"Requested index {index} " "is outside of the range of existing includes."
                )
            includes.pop(index)
            changed = True

        if pattern is not None:
            remove_indices = []
            for idx, include in enumerate(includes):
                if fnmatch.fnmatch(include, pattern):
                    remove_indices.append(idx)

            for remove_idx in reversed(remove_indices):
                if remove_idx >= 0 and remove_idx < len(includes):
                    includes.pop(remove_idx)
                    changed = True

        if changed:
            self.write_config(CONFIG_SECTION)

    def included_config_scopes(self):
        """List of included configuration scopes from the environment.

        Scopes are listed in the YAML file in order from highest to
        lowest precedence, so configuration from earlier scope will take
        precedence over later ones.

        This routine returns them in the order they should be pushed onto
        the internal scope stack (so, in reverse, from lowest to highest).
        """
        scopes = []

        # load config scopes added via 'include:', in reverse so that
        # highest-precedence scopes are last.
        includes = config_dict(self.config_sections[namespace.workspace]["yaml"]).get(
            namespace.include, []
        )
        missing = []
        for full_config_path in reversed(includes):
            # Remove trailing slash
            config_path = full_config_path
            if full_config_path.endswith("/"):
                config_path = full_config_path[:-1]

            # allow paths to contain ramble config/environment variables, etc.
            config_path = substitute_path_variables(
                config_path, local_replacements=self.workspace_paths()
            )

            # treat relative paths as relative to the environment
            if not os.path.isabs(config_path):
                config_path = os.path.join(self.path, config_path)
                config_path = os.path.normpath(os.path.realpath(config_path))

            if os.path.isdir(config_path):
                # directories are treated as regular ConfigScopes
                config_name = f"workspace:{self.name}:{os.path.basename(config_path)}"
                scope = ramble.config.ConfigScope(config_name, config_path)
            elif os.path.exists(config_path):
                # files are assumed to be SingleFileScopes
                config_name = f"workspace:{self.name}:{config_path}"
                scope = ramble.config.SingleFileScope(
                    config_name, config_path, ramble.schema.merged.schema
                )
            else:
                missing.append(config_path)
                continue

            scopes.append(scope)

        if missing:
            msg = f"Detected {len(missing)} missing include path(s):"
            msg += "\n   {}".format("\n   ".join(missing))

            msg = f"{msg}\nPlease correct."

            logger.warn(msg)
            raise RambleActiveWorkspaceError(msg)

        return scopes

    def ws_file_config_scope_name(self):
        """Name of the config scope of this workspace's config file."""
        return f"{namespace.workspace}:{self.name}:{self.config_dir}"
        # return 'ws:%s' % self.name

    def ws_file_config_scope(self):
        """Get the configuration scope for the workspace's config file."""
        section = self.config_sections[namespace.workspace]
        config_name = self.ws_file_config_scope_name()
        return ramble.config.SingleFileScope(
            config_name,
            section["path"],
            ramble.schema.workspace.schema,
            [ramble.config.first_existing(section["raw_yaml"], ramble.schema.workspace.keys)],
        )

    def config_scopes(self):
        """A list of all configuration scopes for this workspace."""
        return self.included_config_scopes() + [self.ws_file_config_scope()] + [self.configs]

    def destroy(self):
        """Remove this workspace from Ramble entirely."""
        shutil.rmtree(self.path)

    def _get_workspace_dict(self):
        return (
            self.config_sections[namespace.workspace]["yaml"]
            if namespace.workspace in self.config_sections
            else None
        )

    def read_transaction(self):
        """Get a read lock context manager for use in a `with` block."""
        return lk.ReadTransaction(self.txlock, acquire=self._re_read)

    def write_transaction(self):
        """Get a write lock context manager for use in a `with` block."""
        return lk.WriteTransaction(self.txlock, acquire=self._re_read)

    def __enter__(self):
        self._previous_active = _active_workspace
        activate(self)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        deactivate()
        if self._previous_active:
            activate(self._previous_active)

    def check_cache(self, tupl):
        return self.install_cache.contains(tupl)

    def add_to_cache(self, tupl):
        self.install_cache.add(tupl)

    def _get_input_cache(self):
        """Load and return the input cache dictionary."""
        if self._input_cache is None:
            self._input_cache = {}
            if os.path.isfile(self.input_cache_path):
                try:
                    with open(self.input_cache_path, encoding="utf-8") as f:
                        data = json_util.load(f)
                    if isinstance(data, dict):
                        self._input_cache = data
                except (OSError, ValueError):
                    self._input_cache = {}
        return self._input_cache

    @staticmethod
    def _staged_input_state(target_path):
        """Return lightweight filesystem state for target_path, or None if missing."""
        if not target_path or not os.path.exists(target_path):
            return None
        if os.path.isdir(target_path):
            dir_state = []
            for root, dirs, files in os.walk(target_path):
                for d in dirs:
                    rel_path = os.path.relpath(os.path.join(root, d), target_path)
                    dir_state.append((rel_path, "dir", 0, 0))
                for f in files:
                    f_path = os.path.join(root, f)
                    try:
                        st = os.lstat(f_path)
                    except OSError:
                        return None
                    rel_path = os.path.relpath(f_path, target_path)
                    dir_state.append((rel_path, "file", st.st_size, st.st_mtime_ns))
            if not dir_state:
                return None
            dir_state.sort()
            return {
                "type": "dir",
                "state_hash": ramble.util.hashing.hash_json(dir_state),
            }
        if os.path.isfile(target_path):
            try:
                st = os.stat(target_path)
            except OSError:
                return None
            return {
                "type": "file",
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
            }
        return None

    def check_input_cache(self, input_path, url, digest, expand, extension):
        """Return True if input_path is already staged and matches cached metadata."""
        entry = self._get_input_cache().get(input_path)
        if not isinstance(entry, dict):
            return False
        if (
            entry.get("url") != url
            or entry.get("digest") != digest
            or entry.get("expand") != bool(expand)
            or entry.get("extension") != extension
        ):
            return False
        state = self._staged_input_state(entry.get("target_path"))
        return state is not None and state == entry.get("state")

    def update_input_cache(self, input_path, target_path, url, digest, expand, extension):
        """Record metadata for a staged input and persist it to disk."""
        if self.dry_run:
            return
        state = self._staged_input_state(target_path)
        if state is None:
            return
        fs.mkdirp(os.path.dirname(self.input_cache_path))
        lock = lk.Lock(self.input_cache_path + ".lock")
        with lk.WriteTransaction(lock):
            self._input_cache = None
            cache = self._get_input_cache()
            cache[input_path] = {
                "url": url,
                "digest": digest,
                "expand": bool(expand),
                "extension": extension,
                "target_path": target_path,
                "state": state,
            }
            with fs.write_tmp_and_move(self.input_cache_path) as f:
                json_util.dump(cache, f)


def read(name):
    """Get a workspace with the supplied name."""
    validate_workspace_name(name)
    if not exists(name):
        raise RambleWorkspaceError(f"no such workspace '{name}'")
    return Workspace(root(name))


def yaml_equivalent(first, second):
    """Returns whether two ramble yaml items are equivalent, including overrides"""
    if isinstance(first, dict):
        return isinstance(second, dict) and _equiv_dict(first, second)
    elif isinstance(first, list):
        return isinstance(second, list) and _equiv_list(first, second)
    elif isinstance(first, (bool, ryaml.ryaml_bool)):
        return isinstance(second, (bool, ryaml.ryaml_bool)) and bool(first) == bool(second)
    elif isinstance(second, (bool, ryaml.ryaml_bool)):
        return False
    elif isinstance(first, str):
        return isinstance(second, str) and first == second
    elif isinstance(first, int):
        return isinstance(second, int) and first == second
    elif isinstance(first, float):
        return isinstance(second, float) and first == second
    else:
        return type(first) is type(second) and first == second


def _equiv_list(first, second):
    """Returns whether two ramble yaml lists are equivalent, including overrides"""
    if len(first) != len(second):
        return False
    return all(yaml_equivalent(f, s) for f, s in zip(first, second))


def _equiv_dict(first, second):
    """Returns whether two ramble yaml dicts are equivalent, including overrides"""
    if len(first) != len(second):
        return False
    same_values = all(yaml_equivalent(fv, sv) for fv, sv in zip(first.values(), second.values()))
    same_keys_with_same_overrides = all(
        fk == sk and getattr(fk, "override", False) == getattr(sk, "override", False)
        for fk, sk in zip(first.keys(), second.keys())
    )
    return same_values and same_keys_with_same_overrides


def _read_yaml(str_or_file, schema):
    """Read YAML from a file for round-trip parsing."""
    data = ramble.config.load_config(str_or_file)
    filename = getattr(str_or_file, "name", None)
    default_data = ramble.config.validate(data, schema, filename)
    return (data, default_data)


def _write_yaml(data, str_or_file, schema):
    """Write YAML to a file preserving comments and dict order."""
    filename = getattr(str_or_file, "name", None)
    ramble.config.validate(data, schema, filename)
    ryaml.dump_config(data, str_or_file, default_flow_style=False)


@contextlib.contextmanager
def no_active_workspace():
    """Deactivate the active workspace for the duration of the context. Has no
    effect when there is no active workspace."""
    ws = active_workspace()
    env_var = os.environ.pop(RAMBLE_WORKSPACE_VAR, None)

    try:
        deactivate()
        yield
    finally:
        if env_var is not None:
            os.environ[RAMBLE_WORKSPACE_VAR] = env_var
        if ws:
            activate(ws)


def _serialize_results_software(results):
    """Return a shallow structural copy of results with SoftwareInfo objects as dicts."""
    if namespace.experiment not in results:
        return results
    software_key = ramble.experiment_result._OUTPUT_MAPPING[namespace.software]
    serialized_experiments = []
    for exp in results[namespace.experiment]:
        software_info = exp.get(software_key)
        if software_info:
            exp_copy = exp.copy()
            exp_copy[software_key] = {
                key: [pkg.to_dict() if hasattr(pkg, "to_dict") else pkg for pkg in pkg_list]
                for key, pkg_list in software_info.items()
            }
            serialized_experiments.append(exp_copy)
        else:
            serialized_experiments.append(exp)
    serialized = results.copy()
    serialized[namespace.experiment] = serialized_experiments
    return serialized


def _filter_results(results, summary_only, fom_origin_types=None):
    if (not summary_only and not fom_origin_types) or namespace.experiment not in results:
        return results
    results = copy.deepcopy(results)

    filtered_experiments = []
    for r in results[namespace.experiment]:
        if summary_only and r[ResultKeys.N_REPEATS] == 0:
            continue

        if fom_origin_types:
            filtered_contexts = []
            for context in r.get(ResultKeys.CONTEXTS, []):
                filtered_foms = [
                    fom
                    for fom in context.get("foms", [])
                    if fom.get("origin_type") in fom_origin_types
                ]
                if filtered_foms:
                    context["foms"] = filtered_foms
                    filtered_contexts.append(context)
            r[ResultKeys.CONTEXTS] = filtered_contexts

        filtered_experiments.append(r)

    results[namespace.experiment] = filtered_experiments
    return results


class RambleWorkspaceError(ramble.error.RambleError):
    """Superclass for all errors to do with Ramble Workspaces"""


class RambleInvalidTemplateNameError(ramble.error.RambleError):
    """Error when an invalid template name is provided"""


class RambleConflictingDefinitionError(RambleWorkspaceError):
    """Error when conflicting software definitions are found"""


class RambleActiveWorkspaceError(RambleWorkspaceError):
    """Error when an invalid workspace is activated"""
