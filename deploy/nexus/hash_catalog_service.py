#!/usr/bin/env python3
"""Run the hash catalog from the existing approved AnimeDB V2 generation."""
import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import stat
from types import SimpleNamespace

try:
    from reorganization_autostart import compose, load_boot, run_command
    from reorganization_coordinator import MAX_PROPOSAL, check_health, read_json, require_sha, write_json
    from reorganization_deployment import _absolute, _json, _read, _trusted_path, ensure_bindings
except ImportError:
    from deploy.nexus.reorganization_autostart import compose, load_boot, run_command
    from deploy.nexus.reorganization_coordinator import MAX_PROPOSAL, check_health, read_json, require_sha, write_json
    from deploy.nexus.reorganization_deployment import _absolute, _json, _read, _trusted_path, ensure_bindings

SERVICE = "hash-catalog"
CONTAINER = "animedb-hash-catalog"
CONFIG = Path("/etc/anime-db/reorganization-coordinator.json")
TIMER = "animedb-hash-catalog.timer"
SERVICE_UNIT = "animedb-hash-catalog.service"
FINALIZE_UNIT = "animedb-hash-catalog-finalize.service"
SYSTEMCTL = "/usr/bin/systemctl"
DOCKER = "/usr/bin/docker"
OWNED_TIMER_PHASES = {"starting", "scheduled", "finishing"}
LIFECYCLE_PHASES = OWNED_TIMER_PHASES | {"awaiting", "pending", "complete"}
LIMITS = {"--rate-mib", "--budget-seconds", "--max-candidates", "--max-videos"}


def verified_profile(argv, config, *, run):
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
    return app, command


def worker_command(deployment, config, arguments=(), *, run=run_command, scheduled=False):
    argv = compose(deployment) + ["--profile", SERVICE]
    _, configured_command = verified_profile(argv, config, run=run)
    if scheduled:
        arguments = [*configured_command, "--lifecycle-exit", *arguments]
    return argv + ["run", "--rm", "--no-deps", "-T", "--pull", "never",
                   "--name", CONTAINER, SERVICE, *arguments]


def require_approved_v2(deployment):
    manifest = _json(_read(deployment.files[0].parent / "deployment.json"))
    if manifest.get("version") != 2:
        raise ValueError("Hash catalog requires an approved V2 generation")


def lifecycle_config(config):
    # load_boot already authenticated this root-owned configuration and the
    # approved selection. Hashing does not depend on temporary E7 RW evidence.
    paths = {key: _absolute(config[key]) for key in
             ("private_dir", "inbox", "database_dir", "state_dir", "media_ro", "approved_root")}
    _trusted_path(paths["private_dir"], directory=True)
    if stat.S_IMODE(paths["private_dir"].stat().st_mode) != 0o700:
        raise ValueError("Hash lifecycle requires a private host directory")
    return SimpleNamespace(**paths, image=config["image"], nas_source=config["nas_source"],
                           public_origin=config["public_origin"])


def completion_exit(env):
    return (env.get("SERVICE_RESULT"), env.get("EXIT_CODE"), env.get("EXIT_STATUS")) == (
        "success", "exited", "3",
    )


def completed_result(result):
    return (type(result) is dict and result.get("state") == "NORMAL"
            and result.get("started") is True and result.get("error") is None
            and type(result.get("total")) is int and result["total"] >= 0
            and type(result.get("completed")) is int and result["completed"] == result["total"]
            and type(result.get("remaining")) is int and result["remaining"] == 0
            and type(result.get("removed_directories")) is list
            and all(type(path) is str for path in result["removed_directories"]))


class HashLifecycle:
    """The host-only schedule owned by one positively confirmed E7 run."""

    def __init__(self, config, *, run=run_command, healthy=check_health):
        self.config = config
        self.run = run
        self.healthy = healthy
        self.intent = config.private_dir / "hash-catalog-lifecycle.json"

    @contextmanager
    def _locked(self):
        lock = self.config.private_dir / "hash-catalog-lifecycle.lock"
        fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _read_intent(self):
        try:
            record = read_json(self.intent)
        except FileNotFoundError:
            return None
        if (type(record) is not dict
                or set(record) != {"version", "source_sha256", "approved_sha256", "manifest_id", "generation", "phase"}
                or type(record["version"]) is not int or record["version"] != 1
                or record["phase"] not in LIFECYCLE_PHASES
                or not re.fullmatch(r"generation-[a-f0-9]{24}", record["generation"])):
            raise ValueError("Invalid host hash catalog intent")
        for key in ("source_sha256", "approved_sha256", "manifest_id"):
            require_sha(record[key])
        return record

    def _set_phase(self, record, phase):
        write_json(self.intent, {**record, "phase": phase})
        if phase in {"scheduled", "complete"}:
            print(f"SHA catalog lifecycle {phase} for E7 {record['manifest_id']}", flush=True)

    def _deployment(self):
        deployment, config = load_boot(CONFIG)
        require_approved_v2(deployment)
        if (self.config.approved_root != deployment.files[0].parent.parent
                or config["image"] != self.config.image):
            raise ValueError("Coordinator and hash catalog approved inputs differ")
        ensure_bindings(deployment.bindings)
        return deployment, config

    def _generation(self):
        deployment, _ = self._deployment()
        return deployment.files[0].parent.name

    def _result(self, source):
        try:
            return read_json(self.config.inbox / (source + ".result.json"), MAX_PROPOSAL)
        except FileNotFoundError:
            return None

    def _reported_failure(self, record):
        # Recovery of an abruptly interrupted coordinator has no private error
        # receipt. A handled STOP must veto F4 even if a worker wrote a result.
        return os.path.lexists(
            self.config.private_dir / (record["source_sha256"] + ".start-error.json")
        )

    def _coordinator_normal(self, record):
        # Interrupted recovery publishes STOP without an error receipt. Only the
        # create-once NORMAL receipt follows validation of both E7 results.
        source = record["source_sha256"]
        try:
            done = read_json(self.config.private_dir / (source + ".start-done.json"))
        except FileNotFoundError:
            return False
        return done == dict(version=1, request_id=source, kind="start", state="NORMAL")

    def _record(self, source, approval, manifest, *, awaiting):
        for identity in (source, approval, manifest):
            require_sha(identity)
        with self._locked():
            previous = self._read_intent()
            if previous is not None:
                if previous["source_sha256"] == source:
                    if (previous["approved_sha256"], previous["manifest_id"]) != (approval, manifest):
                        raise ValueError("Hash catalog intent does not match the confirmed E7 run")
                    if not awaiting and previous["phase"] == "awaiting":
                        self._set_phase(previous, "pending")
                    return
            if awaiting and self._result(source) is not None:
                raise ValueError("Hash catalog requires a new E7 execution")
            generation = self._generation()
            if (previous is not None and previous["phase"] not in {"awaiting", "complete"}
                    and self._timer_state() != ("disabled", "inactive")):
                raise ValueError("Another E7 still owns the hash catalog lifecycle")
            record = dict(version=1, source_sha256=source, approved_sha256=approval,
                          manifest_id=manifest, generation=generation,
                          phase="awaiting" if awaiting else "pending")
            write_json(self.intent, record)

    def expect_normal(self, source, approval, manifest):
        """Persist the exact preflighted execution before dispatch to E7."""
        self._record(source, approval, manifest, awaiting=True)

    def record_normal(self, source, approval, manifest):
        """Advance only with matching NORMAL results from the E7 transition."""
        self._record(source, approval, manifest, awaiting=False)

    def _timer_state(self):
        status = self.run([SYSTEMCTL, "show", TIMER, "--property=UnitFileState", "--property=ActiveState"])
        values = dict(line.split("=", 1) for line in status.splitlines())
        state = values["UnitFileState"], values["ActiveState"]
        if state not in {("disabled", "inactive"), ("disabled", "active"),
                         ("enabled", "inactive"), ("enabled", "active")}:
            raise ValueError("Unexpected hash timer configuration or active state")
        return state

    def _verified_coverage(self, record, *, idle):
        deployment, config = self._deployment()
        if record["generation"] != deployment.files[0].parent.name:
            raise ValueError("Approved hash catalog generation changed")
        argv = compose(deployment) + ["--profile", SERVICE]
        app, _ = verified_profile(argv, config, run=self.run)
        if (app["environment"]["DATABASE_URL"] != "sqlite:///file:///data/anime.db?mode=rw&uri=true"
                or app["environment"]["ANIME_PATH"] != "/media/anime"
                or app["environment"]["REQUIRE_MOUNT"] != "true"):
            raise ValueError("Approved hash catalog data paths differ")

        host_sources = {row["target"]: row["source"] for row in deployment.bindings}
        wanted = {"/data": self.config.database_dir, "/state": self.config.state_dir,
                  "/media/anime": self.config.media_ro}
        approved = {row["target"]: row["source"] for row in app["volumes"] if row["target"] in wanted}
        if approved.keys() != wanted.keys() or any(
                host_sources.get(source, source) != str(wanted[target]) for target, source in approved.items()):
            raise ValueError("Hash catalog approved bind sources differ from the E7 installation")
        mount = self.run(["/usr/bin/findmnt", "--kernel", "--raw", "--noheadings",
                          "--mountpoint", str(self.config.media_ro), "--types", "cifs",
                          "--output", "SOURCE,VFS-OPTIONS"])
        if len(mount.splitlines()) != 1:
            raise ValueError("Expected one read-only NAS mount")
        nas, options = mount.split()
        if nas != self.config.nas_source or "ro" not in options.split(","):
            raise ValueError("Expected the configured read-only NAS mount")
        if not self.healthy(self.config.public_origin + "/_service/app-health"):
            raise ValueError("AnimeDB health is unconfirmed")

        active = self.run([DOCKER, "ps", "--format", "{{.Names}}"]).splitlines()
        if any(name.startswith("anime-db-v6-") or name == CONTAINER for name in active):
            raise ValueError("Hash catalog or E7 worker still running")
        if idle and self.run([SYSTEMCTL, "show", SERVICE_UNIT, "--property=ActiveState", "--value"]).strip() not in {
                "inactive", "failed"}:
            raise ValueError("Hash worker service is not idle")

        container = self.run(argv + ["ps", "--status", "running", "--quiet", "app"]).strip()
        if not re.fullmatch(r"[a-f0-9]{12,64}", container):
            raise ValueError("Running approved app container is unconfirmed")
        image_id = self.run([DOCKER, "image", "inspect", "--format", "{{.Id}}", config["image"]]).strip()
        live = _json(self.run([DOCKER, "inspect", "--format",
            '{"image":{{json .Image}},"user":{{json .Config.User}},'
            '"env":{{json .Config.Env}},"mounts":{{json .Mounts}}}', container]))
        live_env = dict(item.split("=", 1) for item in live["env"])
        live_mounts = {row["Destination"]: row for row in live["mounts"]}
        if (not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id)
                or live["image"] != image_id or live["user"] != app["user"]
                or any(live_env.get(key) != app["environment"][key]
                       for key in ("DATABASE_URL", "ANIME_PATH", "REQUIRE_MOUNT"))
                or any(live_mounts.get(target, {}).get("Type") != "bind"
                       or live_mounts[target]["Source"] != source
                       or live_mounts[target]["RW"] is not (target != "/media/anime")
                       for target, source in approved.items())):
            raise ValueError("Running app image or NAS/SQLite bind identity differs")
        result = _json(self.run([DOCKER, "exec", container, "python", "-B", "-m",
                                 "app.tools.hash_catalog", "--lifecycle-check", record["manifest_id"]],
                                timeout=60))
        if type(result) is not dict or set(result) != {"complete"} or type(result["complete"]) is not bool:
            raise ValueError("Hash catalog coverage is unconfirmed")
        return result["complete"]

    def _finish(self, record):
        self._set_phase(record, "finishing")
        disabled = ("disabled", "inactive")
        if self._timer_state() != disabled:
            self.run([SYSTEMCTL, "disable", "--now", TIMER], timeout=20)
            if self._timer_state() != disabled:
                raise ValueError("Hash timer disable is unconfirmed")
        self._set_phase(record, "complete")

    def resume(self):
        """Retry only a persisted F4 transition. Boot cannot originate one."""
        with self._locked():
            record = self._read_intent()
            if record is None or record["phase"] in {"scheduled", "complete"}:
                return
            if self._reported_failure(record) or not self._coordinator_normal(record):
                return
            phase = record["phase"]
            if phase == "awaiting":
                result = self._result(record["source_sha256"])
                if not completed_result(result) or any(
                        result.get(key) != record[key] for key in ("source_sha256", "approved_sha256", "manifest_id")):
                    return
            timer = self._timer_state()
            if phase in {"awaiting", "pending"} and timer != ("disabled", "inactive"):
                raise ValueError("Hash timer is already in use")
            complete = self._verified_coverage(record, idle=True)
            if complete:
                self._finish(record)
                return
            if phase == "finishing":
                raise ValueError("Hash catalog changed during finalization")
            self._set_phase(record, "starting")
            if timer != ("enabled", "active"):
                self.run([SYSTEMCTL, "enable", "--now", TIMER])
                if self._timer_state() != ("enabled", "active"):
                    raise ValueError("Hash timer enable is unconfirmed")
            self._set_phase(record, "scheduled")

    def finish_after_batch(self):
        with self._locked():
            record = self._read_intent()
            if (record is None or record["phase"] not in OWNED_TIMER_PHASES
                    or self._reported_failure(record)):
                return
            if self._verified_coverage(record, idle=False):
                self._finish(record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--migrate-schema", action="store_true")
    mode.add_argument("--rollback-schema", metavar="EXPORT_BASENAME")
    mode.add_argument("--scheduled-batch", action="store_true")
    mode.add_argument("--resume", action="store_true")
    mode.add_argument("--queue-finalize", action="store_true")
    mode.add_argument("--finalize", action="store_true")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("host root service required")
    arguments = []
    if args.migrate_schema:
        arguments = ["--migrate-schema"]
    if args.rollback_schema:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*\.jsonl", args.rollback_schema):
            parser.error("Use a new .jsonl basename in /state")
        arguments = ["--rollback-schema", f"/state/{args.rollback_schema}"]
    try:
        if args.queue_finalize:
            if completion_exit(os.environ):
                # The batch unit must finish stopping before the timer can stop.
                run_command([SYSTEMCTL, "--no-block", "start", FINALIZE_UNIT], timeout=10)
            return
        if args.resume or args.finalize:
            _, config = load_boot(CONFIG, verify_live=False)
            lifecycle = HashLifecycle(lifecycle_config(config))
            if args.resume:
                lifecycle.resume()
            else:
                lifecycle.finish_after_batch()
            return
        deployment, config = load_boot(CONFIG)
        require_approved_v2(deployment)
        if args.scheduled_batch:
            lifecycle = HashLifecycle(lifecycle_config(config))
            record = lifecycle._read_intent()
            if record is not None and record["phase"] in OWNED_TIMER_PHASES:
                if (record["generation"] != deployment.files[0].parent.name
                        or lifecycle._reported_failure(record)):
                    raise ValueError("Owned hash timer evidence changed; stop and revalidate the schedule")
                arguments = ["--lifecycle-manifest", record["manifest_id"]]
        ensure_bindings(deployment.bindings)
        argv = worker_command(deployment, config, arguments, scheduled=args.scheduled_batch)
        os.execve(argv[0], argv, {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8"})
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        parser.exit(2, f"STOP: {exc}\n")


if __name__ == "__main__":
    main()
