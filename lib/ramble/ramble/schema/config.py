# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Schema for config.yaml configuration file.

.. literalinclude:: _ramble_root/lib/ramble/ramble/schema/config.py
   :lines: 15-
"""

from typing import Any, Dict

#: Properties for inclusion in other schemas
properties: Dict[str, Any] = {
    "config": {
        "type": "object",
        "default": {},
        "properties": {
            "misc_cache": {"type": "string"},
            "connect_timeout": {"type": "integer", "minimum": 0, "default": 10},
            "verify_ssl": {"type": "boolean", "default": True},
            "debug": {"type": "boolean", "default": False},
            "checksum": {"type": "boolean", "default": True},
            "locks": {"type": "boolean", "default": True},
            "upload_threads": {"type": "integer", "minimum": 1},
            "url_fetch_method": {
                "type": "string",
                "enum": ["urllib", "curl"],
                "default": "urllib",
            },
            "shell": {
                "type": "string",
                "enum": ["sh", "bash", "csh", "tcsh", "fish"],
                "default": "bash",
            },
            "spack": {
                "type": "object",
                "default": {
                    "install": {"flags": "--fresh"},
                    "concretize": {"flags": "--fresh"},
                },
                "properties": {
                    "flags": {
                        "type": "object",
                        "default": {},
                    },
                    "global": {
                        "type": "object",
                        "default": {"flags": ""},
                        "properties": {"flags": {"type": "string", "default": ""}},
                        "additionalProperties": False,
                    },
                    "install": {
                        "type": "object",
                        "default": {
                            "flags": "--fresh",
                            "prefix": "",
                        },
                        "properties": {
                            "flags": {
                                "type": "string",
                                "default": "--fresh",
                            },
                            "prefix": {"type": "string", "default": ""},
                        },
                        "additionalProperties": False,
                    },
                    "concretize": {
                        "type": "object",
                        "default": {
                            "flags": "--fresh",
                            "prefix": "",
                        },
                        "properties": {
                            "flags": {
                                "type": "string",
                                "default": "--fresh",
                            },
                            "prefix": {"type": "string", "default": ""},
                        },
                        "additionalProperties": False,
                    },
                    "compiler_find": {
                        "type": "object",
                        "default": {
                            "flags": "",
                            "prefix": "",
                        },
                        "properties": {
                            "flags": {
                                "type": "string",
                                "default": "",
                            },
                            "prefix": {"type": "string", "default": ""},
                        },
                    },
                    "buildcache": {
                        "type": "object",
                        "default": {
                            "flags": "",
                            "prefix": "",
                        },
                        "properties": {
                            "flags": {
                                "type": "string",
                                "default": "",
                            },
                            "prefix": {"type": "string", "default": ""},
                        },
                        "additionalProperties": False,
                    },
                    "env_create": {
                        "type": "object",
                        "default": {
                            "flags": "",
                        },
                        "properties": {
                            "flags": {
                                "type": "string",
                                "default": "",
                            },
                        },
                        "additionalProperties": False,
                    },
                    "env_view": {
                        "type": "object",
                        "default": {
                            "link_type": "symlink",
                        },
                        "properties": {
                            "link_type": {
                                "type": "string",
                                "default": "symlink",
                            },
                        },
                        "additionalProperties": False,
                    },
                },
                "additionalProperties": False,
            },
            "pip": {
                "type": "object",
                "default": {"install": {"flags": []}},
                "properties": {
                    "install": {
                        "type": "object",
                        "properties": {
                            "flags": {
                                "type": "array",
                                "default": [],
                                "items": {
                                    "type": "string",
                                },
                            },
                        },
                        "additionalProperties": False,
                    },
                },
                "additionalProperties": False,
            },
            "input_cache": {"type": "string", "default": "$ramble/var/ramble/cache"},
            "workspace_dirs": {
                "type": ["string", "array"],
                "items": {"type": "string"},
                "default": "$ramble/var/ramble/workspaces",
            },
            "report_dirs": {
                "type": "string",
                "default": "~/.ramble/reports",
            },
            "upload": {
                "type": "object",
                "properties": {
                    "uri": {"type": "string", "default": ""},
                    "push_failed": {"type": "boolean", "default": True},
                    "type": {
                        "type": "string",
                        "enum": ["BigQuery", "PrintOnly", "SQLite"],
                        "default": "BigQuery",
                    },
                },
                "additionalProperties": False,
            },
            "user": {"type": "string", "default": ""},
            "disable_passthrough": {"type": "boolean", "default": False},
            "disable_progress_bar": {"type": "boolean", "default": False},
            "disable_logger": {"type": "boolean", "default": False},
            "aggregate_warnings": {"type": "boolean", "default": False},
            "suppress_warnings": {"type": "boolean", "default": False},
            "n_repeats": {"type": ["string", "integer"], "default": "0"},
            "repeat_success_strict": {"type": "boolean", "default": True},
            "enable_workspace_prompt": {"type": "boolean", "default": False},
            "enable_strict_versions": {"type": "boolean", "default": True},
            "overwrite_inventories": {"type": "boolean", "default": False},
            "generate_file_editing_scripts": {"type": "boolean", "default": True},
            "bootstrap_utilities": {"type": "boolean", "default": True},
            "include_phase_dependencies": {"type": "boolean", "default": False},
            "include_workspace_comments": {"type": "boolean", "default": True},
            "resolve_variables_in_subprocesses": {"type": "boolean", "default": False},
            "archive_url": {"type": "string", "default": ""},
            "aliases": {
                "type": "object",
                "default": {},
                "additionalProperties": {"type": "string"},
            },
            "stage_method": {
                "type": "string",
                "enum": ["cp", "rsync", "symbolic_link", "hard_link"],
                "default": "cp",
            },
            "analyze_formats": {
                "type": "array",
                "default": ["text"],
                "minItems": 1,
                "items": {
                    "type": "string",
                    "enum": ["text", "json", "yaml"],
                },
            },
        },
    },
}


#: Full schema with metadata
schema = {
    "$schema": "http://json-schema.org/schema#",
    "title": "Ramble core configuration file schema",
    "type": "object",
    "additionalProperties": False,
    "properties": properties,
}


def update(data: Dict[str, Any]) -> bool:
    """Update the data in place to remove deprecated properties.

    Args:
        data (dict): dictionary to be updated

    Returns:
        True if data was changed, False otherwise
    """
    changed = False

    # There are no currently deprecated properties.
    # This is a stub to allow deprecated properties to be removed later, once
    # they exist.

    # Convert `spack_flags` to `spack:command_flags`

    spack_flags = data.get("spack_flags")
    if isinstance(spack_flags, dict):
        if data.get("spack") is None:
            data["spack"] = {"flags": {}}

        global_args = spack_flags.get("global_args")
        if global_args is not None:
            data["spack"]["global"] = {"flags": global_args}

        install_flags = spack_flags.get("install")
        if install_flags is not None:
            data["spack"]["install"] = {"flags": install_flags}

        concretize_flags = spack_flags.get("concretize")
        if concretize_flags is not None:
            data["spack"]["concretize"] = {"flags": concretize_flags}

        del data["spack_flags"]
        changed = True

    return changed
