# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

"""Utilities for detecting host platform, OS, and CPU architecture."""

import platform
import re


def host_platform() -> str:
    """Return the normalized host platform name (e.g., 'linux', 'darwin', 'windows')."""
    return platform.system().lower()


def host_os() -> str:
    """Return a normalized string identifying the host operating system."""
    plat = host_platform()

    if plat == "linux":
        try:
            import distro

            dist_id = str(distro.id() or "")
            version = str(distro.version() or "")
        except ImportError:
            dist_id, version = "", ""

        if dist_id:
            dist_id = dist_id.replace("-", "_")
            parts = re.split(r"[^\w-]", version) if version else []
            if "ubuntu" in dist_id:
                ver_str = ".".join(parts[:2])
            else:
                ver_str = parts[0] if parts else ""
            ver_str = ver_str.replace("-", "_")
            return f"{dist_id}{ver_str}"
        return "unknown"

    if plat == "darwin":
        mac_ver = platform.mac_ver()[0]
        if mac_ver:
            return f"macos{mac_ver}".replace("-", "_")
        release = platform.release()
        return f"darwin{release}".replace("-", "_") if release else "macos"

    release = platform.release()
    if plat and release:
        return f"{plat}{release}".replace("-", "_")
    return (plat or release or "unknown").replace("-", "_")


def host_target() -> str:
    """Return the host CPU microarchitecture name.

    Uses ``archspec.cpu.host().name`` when available, falling back to
    ``platform.machine()``.
    """
    try:
        import archspec.cpu

        target = archspec.cpu.host().name
        if target:
            return str(target)
    except Exception:
        pass
    return platform.machine() or "unknown"


def host_architecture() -> str:
    """Return the host architecture triple ``'<platform>-<os>-<target>'``."""
    return f"{host_platform()}-{host_os()}-{host_target()}"
