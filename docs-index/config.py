"""Configuration for the docs MCP index: which corpus this process serves,
and cache dir / DB path resolution, all overridable via environment
variables.

One codebase serves two independent corpora, each with its own DB, release
asset and MCP endpoint:

  DOCS_CORPUS=vulkan  (default) every Antora component except OpenXR
  DOCS_CORPUS=openxr  the `openxr*` Antora components only

The Vulkan defaults are unchanged from before the OpenXR corpus existed, so
a running Vulkan deployment is unaffected.
"""

from __future__ import annotations

import os

_CORPORA = {
    "vulkan": {
        "env_prefix": "VULKAN_DOCS_INDEX",
        "cache_dir_name": "vulkan-docs-index",
        "db_name": "vulkan-docs-index.db",
        "release_tag": "vulkan-docs-index-latest",
        "server_name": "vulkan-docs",
        "extension_prefix": "VK_",
    },
    "openxr": {
        "env_prefix": "OPENXR_DOCS_INDEX",
        "cache_dir_name": "openxr-docs-index",
        "db_name": "openxr-docs-index.db",
        "release_tag": "openxr-docs-index-latest",
        "server_name": "openxr-docs",
        "extension_prefix": "XR_",
    },
}

CORPUS = os.environ.get("DOCS_CORPUS", "vulkan").strip().lower()
if CORPUS not in _CORPORA:
    raise SystemExit(f"DOCS_CORPUS must be one of {sorted(_CORPORA)}, got {CORPUS!r}")

_C = _CORPORA[CORPUS]

CACHE_ROOT = os.environ.get(f"{_C['env_prefix']}_CACHE_DIR", os.path.expanduser(f"~/.cache/{_C['cache_dir_name']}"))
DB_PATH = os.environ.get(f"{_C['env_prefix']}_DB_PATH", os.path.join(CACHE_ROOT, _C["db_name"]))

DB_NAME = _C["db_name"]
RELEASE_TAG = _C["release_tag"]
SERVER_NAME = _C["server_name"]
EXTENSION_PREFIX = _C["extension_prefix"]


def corpus_includes_component(component: str | None) -> bool:
    """Whether a page with this Antora component belongs to the active
    corpus. Pages without a component (metadata format drift) stay in the
    Vulkan corpus, as they always have.
    """
    is_openxr = bool(component) and component.startswith("openxr")
    return is_openxr if CORPUS == "openxr" else not is_openxr
