#!/usr/bin/env python3
"""Run the hash catalog from the existing approved AnimeDB V2 generation."""
import argparse
import os
from pathlib import Path
import re

try:
    from reorganization_autostart import compose, load_boot, run_command
    from reorganization_deployment import _json, _read, ensure_bindings
except ImportError:
    from deploy.nexus.reorganization_autostart import compose, load_boot, run_command
    from deploy.nexus.reorganization_deployment import _json, _read, ensure_bindings

SERVICE = "hash-catalog"
CONTAINER = "animedb-hash-catalog"
CONFIG = Path("/etc/anime-db/reorganization-coordinator.json")
LIMITS = {"--rate-mib", "--budget-seconds", "--max-candidates", "--max-videos"}


def worker_command(deployment, config, arguments=(), *, run=run_command):
    argv = compose(deployment) + ["--profile", SERVICE]
    model = _json(run(argv + ["config", "--format", "json"]))
    services = model.get("services", {})
    app = services.get("app", {})
    worker = services.get(SERVICE, {})
    if not (model.get("name") == "anime-db"
            and worker.get("image") == app.get("image") == config["image"]
            and worker.get("user") == app.get("user") == f"{config['uid']}:{config['gid']}"):
        raise ValueError("Approved hash worker image or UID/GID differs from the web app")

    app_mounts = {mount["target"]: mount for mount in app["volumes"]}
    media, data, state = "/media/anime", "/data", "/state"
    command = worker.get("command", [])
    if (worker.get("volumes") != [app_mounts[target] for target in (media, data, state)]
            or not app_mounts[media].get("read_only") or not worker.get("read_only")
            or worker.get("profiles") != [SERVICE]
            or worker.get("entrypoint") != ["python", "-m", "app.tools.hash_catalog", "--state-dir", "/state"]
            or command[:1] != ["--once"] or len(command) % 2 != 1
            or any(option not in LIMITS for option in command[1::2])
            or worker.get("network_mode") != "none"
            or worker.get("ports")):
        raise ValueError("Approved hash worker mounts or entrypoint differ from the expected contract")
    for key in ("DATABASE_URL", "ANIME_PATH", "REQUIRE_MOUNT"):
        if worker["environment"][key] != app["environment"][key]:
            raise ValueError(f"Hash worker environment differs from the web app: {key}")
    return argv + ["run", "--rm", "--no-deps", "-T", "--pull", "never",
                   "--name", CONTAINER, SERVICE, *arguments]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--migrate-schema", action="store_true")
    mode.add_argument("--rollback-schema", metavar="EXPORT_BASENAME")
    args = parser.parse_args()
    arguments = []
    if args.migrate_schema:
        arguments = ["--migrate-schema"]
    if args.rollback_schema:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*\.jsonl", args.rollback_schema):
            parser.error("Use a new .jsonl basename in /state")
        arguments = ["--rollback-schema", f"/state/{args.rollback_schema}"]
    try:
        deployment, config = load_boot(CONFIG)
        if _json(_read(deployment.files[0].parent / "deployment.json")).get("version") != 2:
            raise ValueError("Hash catalog requires an approved V2 generation")
        ensure_bindings(deployment.bindings)
        argv = worker_command(deployment, config, arguments)
        os.execve(argv[0], argv, {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8"})
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        parser.exit(2, f"STOP: {exc}\n")


if __name__ == "__main__":
    main()
