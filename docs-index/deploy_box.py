#!/usr/bin/env python3
"""Deploys a docs MCP server (Vulkan or OpenXR corpus) on its host.

    sudo python3 deploy_box.py                    # Vulkan (default; unchanged)
    sudo python3 deploy_box.py --corpus openxr    # OpenXR, side by side

Each corpus gets its own system user, install root, systemd units, internal
and public ports, and nginx site, so the two never touch each other's files
or services. See CORPORA below for the per-corpus values.

Run this ON THE TARGET HOST, as root (e.g. via `sudo python3 deploy_box.py`
over an ssh session to wherever this is hosted).

No bearer-token check: everything this index serves is built from
Vulkan-Site, a public repo, so there's no confidentiality boundary to
enforce. Idempotent: safe to re-run. Firewall/network-level exposure is
deliberately NOT part of this script -- see deploy_firewall.py, meant to
run from an operator's own machine with the relevant cloud-project
permissions, not from the target host's own service account.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

REPO_URL = "https://github.com/gpx1000/mcp-Vulkan.git"

# Per-corpus deployment values. The vulkan entry is exactly what this script
# always deployed, so re-running it for Vulkan changes nothing.
CORPORA = {
    "vulkan": {
        "slug": "vulkan-docs-index",
        "unit_prefix": "vulkan-docs",      # -> vulkan-docs-mcp.service, vulkan-docs-index-fetch.*
        "title": "Vulkan",
        "internal_port": 8002,
        "public_port": 11500,
        "cache_env": "VULKAN_DOCS_INDEX_CACHE_DIR",
    },
    "openxr": {
        "slug": "openxr-docs-index",
        "unit_prefix": "openxr-docs",
        "title": "OpenXR",
        "internal_port": 8003,
        "public_port": 11501,
        "cache_env": "OPENXR_DOCS_INDEX_CACHE_DIR",
    },
}

# Set from --corpus / --branch in main().
CORPUS = "vulkan"
BRANCH = "main"
INSTALL_ROOT = ""
SERVICE_USER = ""
INTERNAL_PORT = 0
PUBLIC_PORT = 0


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    print(f"+ {' '.join(cmd)}", file=sys.stderr)
    return subprocess.run(cmd, check=True, **kwargs)


def user_exists(name: str) -> bool:
    return subprocess.run(["id", "-u", name], capture_output=True).returncode == 0


def write_root_file(path: str, content: str) -> None:
    """Writes a file as root. Assumes this whole script is run as root
    (via sudo), matching how the rest of the deploy touches /etc and /opt.
    """
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"wrote {path}", file=sys.stderr)


def main() -> int:
    global CORPUS, BRANCH, INSTALL_ROOT, SERVICE_USER, INTERNAL_PORT, PUBLIC_PORT
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--corpus", choices=sorted(CORPORA), default="vulkan")
    parser.add_argument(
        "--branch",
        default="main",
        help="mcp-Vulkan branch to deploy (default main). Only needed to deploy before a change has merged.",
    )
    args = parser.parse_args()
    CORPUS, BRANCH = args.corpus, args.branch
    c = CORPORA[CORPUS]
    INSTALL_ROOT = f"/opt/{c['slug']}"
    SERVICE_USER = c["slug"]
    INTERNAL_PORT = c["internal_port"]
    PUBLIC_PORT = c["public_port"]
    unit = c["unit_prefix"]
    title = c["title"]
    cache_env = c["cache_env"]

    if os.geteuid() != 0:
        print("Run this with sudo (it writes /etc/systemd and /etc/nginx units).", file=sys.stderr)
        return 1

    print("== 1) System user ==")
    if not user_exists(SERVICE_USER):
        run(["useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", SERVICE_USER])

    print("== 2) Clone/update repo ==")
    os.makedirs(INSTALL_ROOT, exist_ok=True)
    repo_dir = os.path.join(INSTALL_ROOT, "mcp-Vulkan")
    # This whole script runs as root, but the repo directory ends up
    # owned by the unprivileged service user (see the chown below) --
    # without this, git refuses to touch it on every run after the first
    # ("detected dubious ownership").
    run(["git", "config", "--global", "--add", "safe.directory", repo_dir])
    if not os.path.isdir(os.path.join(repo_dir, ".git")):
        run(["git", "clone", "--depth", "1", "--branch", BRANCH, REPO_URL, repo_dir])
    else:
        run(["git", "-C", repo_dir, "fetch", "origin", BRANCH, "--depth", "1"])
        run(["git", "-C", repo_dir, "reset", "--hard", "FETCH_HEAD"])

    print("== 3) venv ==")
    venv_dir = os.path.join(INSTALL_ROOT, "venv")
    if not os.path.isdir(venv_dir):
        run([sys.executable, "-m", "venv", venv_dir])
    pip = os.path.join(venv_dir, "bin", "pip")
    run([pip, "install", "--upgrade", "pip"], stdout=subprocess.DEVNULL)
    run([pip, "install", "-r", os.path.join(repo_dir, "docs-index", "requirements.txt")])

    cache_dir = os.path.join(INSTALL_ROOT, ".cache")
    os.makedirs(cache_dir, exist_ok=True)
    run(["chown", "-R", f"{SERVICE_USER}:{SERVICE_USER}", INSTALL_ROOT])

    print("== 4) systemd: fetch timer ==")
    write_root_file(
        f"/etc/systemd/system/{unit}-index-fetch.service",
        f"""[Unit]
Description=Fetch the latest {title} docs MCP index

[Service]
Type=oneshot
User={SERVICE_USER}
Group={SERVICE_USER}
Environment="DOCS_CORPUS={CORPUS}"
Environment="{cache_env}={cache_dir}"
ExecStart={venv_dir}/bin/python3 {repo_dir}/docs-index/fetch_release.py KhronosGroup/Vulkan-Site
""",
    )
    write_root_file(
        f"/etc/systemd/system/{unit}-index-fetch.timer",
        f"""[Unit]
Description=Periodically fetch the latest {title} docs MCP index

[Timer]
OnCalendar=*-*-* 06:15
Persistent=true

[Install]
WantedBy=timers.target
""",
    )

    print("== 5) systemd: MCP server ==")
    write_root_file(
        f"/etc/systemd/system/{unit}-mcp.service",
        f"""[Unit]
Description={title} Docs MCP Server
After=network-online.target

[Service]
Type=simple
User={SERVICE_USER}
Group={SERVICE_USER}
Environment="DOCS_CORPUS={CORPUS}"
Environment="MCP_TRANSPORT=streamable-http"
Environment="MCP_HOST=127.0.0.1"
Environment="MCP_PORT={INTERNAL_PORT}"
Environment="{cache_env}={cache_dir}"
ExecStart={venv_dir}/bin/python3 {repo_dir}/docs-index/mcp_server.py
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
""",
    )

    run(["systemctl", "daemon-reload"])
    run(["systemctl", "enable", "--now", f"{unit}-index-fetch.timer"])
    run(["systemctl", "start", f"{unit}-index-fetch.service"])  # first fetch, synchronous
    run(["systemctl", "enable", "--now", f"{unit}-mcp.service"])

    print("== 6) nginx ==")
    # No bearer-token check: everything this index serves comes from
    # Vulkan-Site, a public repo, so there's no confidentiality boundary
    # to enforce here. The endpoint itself (host IP + PUBLIC_PORT) is
    # deliberately not written into any file this repo checks in -- see
    # README.md's "Hosted instance" section for why.
    write_root_file(
        f"/etc/nginx/sites-enabled/{unit}-mcp",
        f"""server {{
  listen 0.0.0.0:{PUBLIC_PORT};
  location / {{
    proxy_pass http://127.0.0.1:{INTERNAL_PORT};
    proxy_set_header Host 127.0.0.1:{INTERNAL_PORT};
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_buffering off; proxy_read_timeout 3600; proxy_send_timeout 3600;
    proxy_http_version 1.1; proxy_set_header Connection "";
  }}
}}
""",
    )
    run(["nginx", "-t"])
    run(["systemctl", "reload", "nginx"])

    print(f"\nDone. Verify from the box: curl http://localhost:{PUBLIC_PORT}/mcp")
    print(f"Firewall rule is separate -- see deploy_firewall.py --corpus {CORPUS}, run from an operator machine.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
